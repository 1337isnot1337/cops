"""Cops-owned SSH profile, bounded transport, and in-memory inspection worker."""
import base64
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import shlex
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time

from cops import CopsError, emit, overwrites_input

RECORD_LIMIT = 64 * 1024 * 1024
READY = 'cops-ssh-ready'
SHARED_WAIT = 5  # seconds


def private_dir(path):
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    info = path.lstat()
    if os.name == 'nt':
        # Windows uses inherited ACLs. Never redirect logs through a junction.
        if not stat.S_ISDIR(info.st_mode) or info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise CopsError(f'expected a local directory: {path}')
        return path
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
        raise CopsError(f'not a private directory owned by this user: {path}')
    path.chmod(0o700)
    return path


def ssh_argv(host, connect_timeout=8, reuse=True):
    if not host or host.startswith('-') or any(c.isspace() or ord(c) < 32 for c in host):
        raise CopsError('SSH host must be one alias/address without whitespace or a leading dash')
    argv = ['ssh', '-T', '-o', 'BatchMode=yes', '-o', f'ConnectTimeout={max(1, math.ceil(connect_timeout))}',
            '-o', 'ServerAliveInterval=15', '-o', 'ServerAliveCountMax=2']
    reuse = reuse and os.name != 'nt'
    if reuse:
        runtime = Path(os.environ.get('XDG_RUNTIME_DIR') or tempfile.gettempdir())
        directory = runtime / f'cops-ssh-{os.getuid()}'
        control = str(directory / 'cm-%C')
        # A long per-user runtime path can exceed the Unix socket limit
        # once SSH expands %C. Sharing is optional, so skip it in that case.
        if len(os.fsencode(control)) + 40 > 104:
            reuse = False
    if reuse:
        private_dir(directory)
        argv += ['-o', 'ControlMaster=auto', '-o', 'ControlPersist=60', '-o', f'ControlPath={control}']
    else:
        argv += ['-o', 'ControlMaster=no', '-o', 'ControlPersist=no', '-o', 'ControlPath=none']
    return [*argv, '--', host, 'bash -s'], reuse


def terminate(proc, *, whole_group=False):
    if os.name == 'nt':
        if proc.poll() is None:
            proc.kill()
        proc.wait()
        return
    if proc.poll() is not None and not whole_group:
        return
    try:
        os.killpg(proc.pid, signal.SIGTERM)
        proc.wait(timeout=.3)
    except ProcessLookupError:
        pass
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.wait()
    if whole_group:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def transport(host, script, *, timeout=60, connect_timeout=8, reuse=True, chars=4000, on_line=None):
    argv, reuse = ssh_argv(host, min(connect_timeout, timeout), reuse)
    # A shared connection can outlive its network path, and ssh then waits for
    # the keepalives to expire. Hold the script until the remote shell answers,
    # so a silent session can be replaced without running anything twice.
    # Only the holder of `sending` may deliver it or give up on this session.
    ready, sending = threading.Event(), threading.Lock()
    if reuse and any(Path(argv[-4].removeprefix('ControlPath=')).parent.glob('cm-*')):
        argv[-1] = f'echo {READY}; exec bash -s'
    else:
        ready.set()
    state = Path(os.environ.get('XDG_STATE_HOME', str(Path.home() / '.local/state'))) / 'cops/ssh'
    private_dir(state)
    directory = Path(tempfile.mkdtemp(prefix=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ-'), dir=state))
    paths = [directory / 'stdout.log', directory / 'stderr.log']
    counts, previews, errors = [0, 0], [bytearray(), bytearray()], []
    start = time.monotonic()
    proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            start_new_session=os.name == 'posix')
    def drain(stream, target, index):
        try:
            with target.open('wb') as output:
                target.chmod(0o600)
                while True:
                    waiting = index == 0 and not ready.is_set()
                    chunk = (stream.readline(RECORD_LIMIT + 1) if waiting or (index == 0 and on_line)
                             else stream.read(65536))
                    if not chunk:
                        break
                    if waiting and chunk.endswith(READY.encode() + b'\n'):
                        ready.set()
                        chunk = chunk[:-len(READY) - 1]
                        if not chunk:
                            continue
                    output.write(chunk)
                    counts[index] += len(chunk)
                    previews[index].extend(chunk[:max(0, chars - len(previews[index]))])
                    if index == 0 and on_line:
                        if len(chunk) > RECORD_LIMIT:
                            raise CopsError('remote result exceeded the 64 MiB protocol record limit')
                        on_line(chunk)
        except Exception as exc:
            errors.append(exc)
        finally:
            if index == 0:
                ready.set()
            stream.close()
    def feed():
        try:
            ready.wait()
            if sending.acquire(blocking=False):
                proc.stdin.write(script)
                proc.stdin.flush()
        except BrokenPipeError:
            pass
        except Exception as exc:
            errors.append(exc)
        finally:
            try:
                proc.stdin.close()
            except BrokenPipeError:
                pass
            except OSError as exc:
                errors.append(exc)
    threads = [threading.Thread(target=drain, args=(proc.stdout, paths[0], 0), daemon=True),
               threading.Thread(target=drain, args=(proc.stderr, paths[1], 1), daemon=True),
               threading.Thread(target=feed, daemon=True)]
    for thread in threads:
        thread.start()
    if not ready.wait(min(timeout, SHARED_WAIT)):
        # Fails when this host has no shared connection and is only slow to
        # connect. Otherwise the next command opens a new one, and sessions
        # already running on the old one keep it.
        try:
            shared = not subprocess.run([*argv[:-3], '-O', 'stop', *argv[-3:-1]],
                                        capture_output=True, timeout=1).returncode
        except subprocess.TimeoutExpired:
            shared = True
    if not ready.is_set() and shared and sending.acquire(blocking=False):
        # If the old session answers late, its output must not reach the caller.
        callback, on_line = on_line, None
        ready.set()
        terminate(proc)
        result = transport(host, script, timeout=max(.1, timeout - (time.monotonic() - start)),
                           connect_timeout=connect_timeout, reuse=False, chars=chars, on_line=callback)
        result['elapsed_seconds'] = round(time.monotonic() - start, 3)
        return result
    timed_out = False
    try:
        while proc.poll() is None or any(thread.is_alive() for thread in threads):
            remaining = timeout - (time.monotonic() - start)
            if errors or remaining <= 0:
                timed_out = remaining <= 0
                terminate(proc, whole_group=True)
                break
            if proc.poll() is None:
                try:
                    proc.wait(timeout=min(.05, remaining))
                except subprocess.TimeoutExpired:
                    pass
            else:
                active = next((thread for thread in threads if thread.is_alive()), None)
                if active:
                    active.join(timeout=min(.05, remaining))
    finally:
        terminate(proc, whole_group=any(thread.is_alive() for thread in threads))
        for thread in threads:
            thread.join(timeout=1)
    if any(thread.is_alive() for thread in threads):
        raise CopsError(f'SSH IO did not finish during cleanup; logs: {directory}')
    if errors:
        if isinstance(errors[0], CopsError):
            raise CopsError(f'{errors[0]}; logs: {directory}') from errors[0]
        raise errors[0]
    code = 124 if timed_out else proc.returncode
    if code < 0:
        code = 128 - code
    return {'host': host, 'exit_code': code, 'timed_out': timed_out,
            'remote_completion_unknown': timed_out or code == 255,
            'elapsed_seconds': round(time.monotonic() - start, 3), 'connection_reuse': reuse,
            'stdout': bytes(previews[0]).decode('utf-8', 'replace'),
            'stderr': bytes(previews[1]).decode('utf-8', 'replace'),
            'stdout_truncated': counts[0] > chars, 'stderr_truncated': counts[1] > chars,
            'stdout_bytes': counts[0], 'stderr_bytes': counts[1],
            'stdout_log': str(paths[0]), 'stderr_log': str(paths[1])}


def ssh_run(args):
    if args.script and args.ssh_argv:
        raise CopsError('choose --script or a command after --')
    if not args.script and not args.ssh_argv:
        raise CopsError('provide --script FILE (or - for stdin), or -- COMMAND ARG...')
    if args.script:
        if args.script != '-' and getattr(args, 'save', None):
            if overwrites_input(Path(args.save).expanduser().resolve(), [Path(args.script).expanduser()]):
                raise CopsError('--save must not overwrite the input script')
        if args.script == '-':
            body = sys.stdin.buffer.read(32 * 1024 * 1024 + 1)
        else:
            with Path(args.script).expanduser().open('rb') as f:
                body = f.read(32 * 1024 * 1024 + 1)
        if len(body) > 32 * 1024 * 1024:
            raise CopsError('script exceeds 32 MiB')
    else:
        body = ('command -- ' + shlex.join(args.ssh_argv) + '\n').encode('utf-8', 'surrogateescape')
    prefix = b''
    if args.cwd:
        if args.cwd == '~':
            cwd = '"$HOME"'
        elif args.cwd.startswith('~/'):
            cwd = '"$HOME"/' + shlex.quote(args.cwd[2:])
        else:
            cwd = shlex.quote(args.cwd)
        prefix = (f'cd -- {cwd} || exit $?\n').encode('utf-8', 'surrogateescape')
    result = transport(args.host, prefix + body, timeout=args.timeout, connect_timeout=args.connect_timeout,
                       reuse=not args.no_reuse, chars=args.chars)
    lines = [f"SSH {args.host}: exit {result['exit_code']} ({result['elapsed_seconds']}s)"]
    if result['remote_completion_unknown']:
        lines.append('Remote completion is unknown; no remote command was retried or cancelled.')
    lines += [f"Full stdout: {result['stdout_log']}", f"Full stderr: {result['stderr_log']}"]
    if result['stdout']:
        lines.append(result['stdout'])
    if result['stderr']:
        lines.append('stderr:\n' + result['stderr'])
    emit(args, result, lines)
    return result['exit_code']


def worker_digest(source, spans):
    import hashlib
    return hashlib.sha256(source.encode() + json.dumps(spans).encode()).hexdigest()


def module_path(directory, name):
    return directory / 'src' / ('cops_core.py' if name == 'cops' else f'{name}.py')


def worker_sources(directory, module, handler):
    sources = {name: module_path(directory, name).read_text(encoding='utf-8')
               for name in dict.fromkeys(('cops', module))}
    # A source-only installation or any local edits must still work. Never
    # mix a freshly edited handler with a subset of its old dependencies.
    try:
        plans = json.loads((directory / 'build/worker-index.json').read_bytes())[f'{module}.{handler}']
        reduced = {}
        for name, source in sources.items():
            digest, spans = plans[name]
            if worker_digest(source, spans) != digest:
                return sources
            lines = source.split('\n')
            reduced[name] = '\n'.join(line for start, end in spans for line in lines[start:end]) + '\n'
        return reduced
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return sources


def worker_script(args):
    import zlib
    directory = Path(__file__).resolve().parents[1]
    module = args.handler.__module__.replace('__main__', 'cops')
    sources = worker_sources(directory, module, args.handler.__name__)
    values = {k: v for k, v in vars(args).items() if k not in ['handler', 'save', 'save_gz']}
    values['host'] = None
    payload = {'sources': sources, 'args': values, 'module': module,
               'handler': args.handler.__name__, 'full': bool(getattr(args, 'save', None))}
    program = rb'''import json,sys,types,os,socket,getpass,platform
p=json.loads(data)
for name in p['sources']:
    module=types.ModuleType(name); module.__file__='<cops-worker/'+name+'.py>';sys.modules[name]=module
for name,source in p['sources'].items():
    exec(compile(source,sys.modules[name].__file__,'exec'),sys.modules[name].__dict__)
cops=sys.modules['cops']
identity={'hostname':socket.gethostname(),'user':getpass.getuser(),'home':os.path.expanduser('~'),'system':platform.system(),'release':platform.release()}
def send(result,lines,raw):
    result['remote']=identity
    packet={'cops_packet':1,'result':result,'lines':[] if p['args'].get('json') else lines}
    if p['handler']=='service_log' and packet['lines'] and packet['lines']==[v for v in (result['text'],result['warning']) if v]:
        packet['lines']='journal'
    if p['full'] and raw is not None:
        packet['raw']={**raw,'remote':identity}
    text=json.dumps(packet,ensure_ascii=False,allow_nan=False,separators=(',',':'))
    data=text.encode('utf-8','backslashreplace')
    if len(data)>=768:
        blob=zlib.compress(data,1)
        if 4*((len(blob)+2)//3)+16<len(data):
            data=b'{"cops_zlib":"'+base64.b64encode(blob)+b'"}'
    sys.stdout.buffer.write(data+b'\n')
    sys.stdout.buffer.flush()
cops.REMOTE_CHANNEL=send
args=types.SimpleNamespace(**p['args'])
args._full_output=p['full']
args.handler=getattr(sys.modules[p['module']],p['handler'])
sys.exit(cops.execute(args))
'''
    # Keep data separate from the executable source. The here-document also
    # avoids the OS limit on a single argument for large requests.
    encoded = base64.b64encode(zlib.compress(program + b'\0' + json.dumps(payload).encode(), 6))
    return (b"exec python3 -I -S - <<'COPS_WORKER'\nimport base64,zlib\n"
            b"src,data=zlib.decompress(base64.b64decode(b'" + encoded + b"')).split(b'\\0',1)\n"
            b"exec(src)\nCOPS_WORKER\n")


def worker_packet(line):
    import zlib
    try:
        packet = json.loads(line)
        if isinstance(packet, dict) and 'cops_zlib' in packet:
            if len(packet) != 1 or not isinstance(packet['cops_zlib'], str):
                raise ValueError
            decoder = zlib.decompressobj()
            data = decoder.decompress(base64.b64decode(packet['cops_zlib'], validate=True), RECORD_LIMIT)
            # Apply the same bound to decoded JSON, including its newline.
            if len(data) >= RECORD_LIMIT:
                raise CopsError('remote result exceeded the 64 MiB protocol record limit')
            if not decoder.eof or decoder.unused_data:
                raise ValueError
            packet = json.loads(data)
    except (ValueError, RecursionError, zlib.error) as exc:
        raise CopsError('invalid remote inspection response') from exc
    # The journal's rendered lines can be recovered verbatim from the result.
    if isinstance(packet, dict) and packet.get('lines') == 'journal':
        result = packet.get('result')
        if isinstance(result, dict) and all(isinstance(result.get(k), str) for k in ('text', 'warning')):
            packet['lines'] = [v for v in (result['text'], result['warning']) if v]
    if (not isinstance(packet, dict) or packet.get('cops_packet') != 1
            or not isinstance(packet.get('result'), dict) or not isinstance(packet.get('lines'), list)
            or any(not isinstance(value, str) for value in packet['lines'])
            or ('raw' in packet and not isinstance(packet['raw'], dict))
            or (packet['result'].get('remote') is not None and not isinstance(packet['result']['remote'], dict))):
        raise CopsError('unexpected remote inspection response')
    return packet


def remote_dispatch(args):
    last = [None]
    def receive(line):
        packet = worker_packet(line)
        last[0] = packet
        emit(args, packet['result'], packet['lines'], raw=packet.get('raw'))
    result = transport(args.host, worker_script(args), timeout=args.timeout,
                       connect_timeout=args.connect_timeout, reuse=not args.no_reuse, on_line=receive)
    expected_codes = {0, 1, 3, 124, 130}
    if args.command in ('disk', 'service') and last[0] and last[0]['result'].get('complete') is False:
        expected_codes.add(2)  # A partial inspection is already a complete response packet.
    if args.command == 'service' and getattr(args, 'read', None) in ('active', 'enabled'):
        expected_codes.add(4)  # systemd can report a missing unit with a valid textual state.
    if result['timed_out'] and args.command == 'job' and args.handler.__name__ == 'job_watch':
        snapshot = last[0]['result'] if last[0] else {'file': args.path, 'summary': {}, 'terminal': False, 'failed': False, 'process': None}
        snapshot['event'] = 'timeout'
        snapshot['transport'] = result
        raw = last[0].get('raw') if last[0] else None
        raw = {**(raw or {'result': None}), 'snapshot': snapshot}
        emit(args, snapshot, [f'Remote watch timed out; stdout: {result["stdout_log"]}'],
             raw=raw)
    elif not last[0] or result['timed_out'] or result['exit_code'] not in expected_codes or (result['exit_code'] and result['stderr']):
        error = {'error': result['stderr'] or 'remote inspection did not complete', 'transport': result}
        if last[0]:
            error['last_result'] = last[0]['result']
        emit(args, error,
             [result['stderr'] or 'Remote inspection did not complete', f"SSH logs: {result['stderr_log']}"])
        if not result['exit_code']:
            return 2
    return result['exit_code']
