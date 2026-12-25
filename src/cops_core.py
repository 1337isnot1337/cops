#!/usr/bin/env python3
"""Token-efficient shell operations for coding agents."""
import os
import sys

# SSH workers get their modules in memory and have no checkout to search.
if os.path.isabs(__file__):
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), 'src'))

if __name__ == '__main__':
    if os.name == 'nt':
        # Preserve UTF-8 and physical CRLF bytes in redirected agent output.
        sys.stdout.reconfigure(encoding='utf-8', newline='\n')
        sys.stderr.reconfigure(encoding='utf-8', errors='backslashreplace')
    name = os.path.basename(os.environ.get('_COPS_NATIVE_ARGV0', sys.argv[0]))
    words = [name, *sys.argv[1:]] if name[:1].isdigit() else sys.argv[1:]
    source_command = words and words[0] in ('27', '28', '29', '527', '528', '529', 'symbol', 'outline', 'focus')
    if source_command:
        from cops_symbol import plain_read
        if not sys.flags.safe_path:
            code = plain_read(words[0], words[1:])
            if code is not None:
                sys.exit(code)

from contextlib import contextmanager
from itertools import islice
import time

if __name__ == '__main__':
    sys.modules['cops'] = sys.modules[__name__]

REMOTE_CHANNEL = None
CAPTURED_VIEW = None
OP_DEADLINE = None
HUMAN_OUTPUT_CHARS = 6000
ALLOW_ARTIFACTS = True

MAX_JSON_BYTES = 32 * 1024 * 1024
SUCCESS = {'complete', 'completed', 'done', 'success', 'succeeded', 'finished'}
FAILED = {'error', 'failed', 'cancelled', 'canceled', 'aborted'}
JOB_FIELDS = ('job_id', 'status', 'state', 'stage', 'phase', 'progress', 'decision',
              'coverage.search_complete', 'message', 'error')
JOB_FILES = ('result.json', 'status.json', 'progress.json')


class CopsError(Exception):
    pass


def stderr_file():
    """Drain child errors separately while streaming stdout without filling a second pipe."""
    try:
        return os.fdopen(os.memfd_create('cops-stderr'), 'w+b')
    except (AttributeError, OSError):
        import tempfile
        return tempfile.TemporaryFile()


def command_timeout(argv, timeout):
    if OP_DEADLINE is not None:
        timeout = min(timeout, OP_DEADLINE - time.monotonic())
        if timeout <= 0:
            raise subprocess.TimeoutExpired(argv, 0)
    return timeout


@contextmanager
def git_stream(cmd, *, writable=False):
    """Enforce the Git deadline while exchanging records through pipes."""
    import threading
    timeout = command_timeout(cmd, 30)
    with stderr_file() as errors:
        proc = subprocess.Popen(
            cmd, stdin=subprocess.PIPE if writable else subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=errors, env={**os.environ, 'GIT_OPTIONAL_LOCKS': '0'}, start_new_session=os.name == 'posix',
        )
        expired = False

        def stop(timed_out):
            nonlocal expired
            # A helper can hold stdout open after Git exits. Leave the leader
            # unreaped until its private process group has been signalled.
            if proc.returncode is not None:
                return
            expired = timed_out
            if os.name == 'posix':
                import signal
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            else:
                proc.kill()

        timer = threading.Timer(timeout, stop, args=(True,))
        timer.start()
        try:
            # Close both pipes before waiting so a Git launcher can reap its
            # child even when a missing object aborts the request.
            with proc:
                yield proc, errors
        finally:
            timer.cancel()
            timer.join()
            if expired:
                raise subprocess.TimeoutExpired(cmd, timeout)
            if proc.returncode is None:  # interrupted during cleanup
                stop(False)
                proc.wait()


def run(argv, *, check=True, timeout=30, cwd=None, input_bytes=None, binary=False):
    env = {**os.environ, 'GIT_OPTIONAL_LOCKS': '0'} if argv[0] == 'git' else None
    if argv[0] in ['ps', 'du', 'systemctl', 'journalctl']:
        env = {**os.environ, 'LC_ALL': 'C'}
    timeout = command_timeout(argv, timeout)
    global CAPTURED_VIEW
    if CAPTURED_VIEW is None:
        result = subprocess.run(argv, capture_output=True, timeout=timeout, env=env, cwd=cwd, input=input_bytes)
    else:
        result, CAPTURED_VIEW = CAPTURED_VIEW, None
        if result.args != argv:
            raise CopsError('captured view response does not match command')
    # Preserve NUL-delimited Git paths, including CR and non-UTF-8 filesystem bytes.
    if not binary:
        result.stdout = result.stdout.decode('utf-8', errors='surrogateescape')
    result.stderr = result.stderr.decode('utf-8', errors='replace')
    if check and result.returncode:
        raise CopsError(f'{shlex.join(argv[:3])}: {result.stderr.strip()[:1200] or "command failed"}')
    return result


@contextmanager
def open_input(path):
    """Read bytes, counting limits and offsets after gzip decompression."""
    with path.open('rb') as raw:
        if not path.name.lower().endswith('.gz'):
            yield raw
            return
        try:
            import gzip
            import zlib
        except ImportError:
            raise CopsError('gzip input requires Python with zlib') from None
        # GzipFile otherwise treats a zero-byte file as a valid empty log.
        if not raw.peek(1):
            raise CopsError(f'{path}: missing gzip header')
        with gzip.GzipFile(fileobj=raw, mode='rb') as stream:
            try:
                yield stream
            except (gzip.BadGzipFile, EOFError, zlib.error) as error:
                raise CopsError(f'{path} byte {stream.tell()}: invalid gzip stream: {error}') from error


def read_json(path, *, with_mtime=False):
    with open_input(path) as f:
        data = f.read(MAX_JSON_BYTES + 1)
        stamp = os.fstat(f.fileno()).st_mtime if with_mtime else None
    if len(data) > MAX_JSON_BYTES:
        raise CopsError(f'{path}: exceeds the 32 MiB JSON input limit')
    try:
        value = json.loads(data)
    except RecursionError as error:
        raise CopsError(f'{path}: JSON nesting too deep') from error
    return (value, stamp) if with_mtime else value


def select(value, field):
    for key in field.split('.'):
        if isinstance(value, dict):
            value = value[key]
        elif isinstance(value, list) and key.isdecimal():
            value = value[int(key)]
        else:
            raise KeyError(field)
    return value


def json_string_length(value):
    """Count extra characters that JSON quoting adds, in bounded chunks."""
    literal = bytes(range(32, 256)).translate(None, b'"\\')
    size = len(value) + 2
    # UTF-8 continuation bytes are above 127. Only ASCII characters need escapes.
    for i in range(0, len(value), 65536):
        block = value[i:i + 65536].encode('utf-8', 'surrogatepass')
        escaped = block.translate(None, literal)
        if escaped:
            # Two characters for a short escape, six for the remaining controls.
            size += len(escaped) + 4 * len(escaped.translate(None, b'"\\\b\f\n\r\t'))
    return size


def path_text(path):
    """Quote a name that a list could confuse with another, or that could act on a terminal."""
    if path.isprintable() and not path.startswith('"'):
        return path
    return ''.join(c if c.isprintable() else json.dumps(c)[1:-1] for c in json.dumps(path, ensure_ascii=False))


def bounded(value, limit=1600):
    if isinstance(value, str) and 0 <= limit < 65536 < len(value):
        preview = json.encoder.encode_basestring(value[:limit])[:limit]
        return {'truncated': True, 'preview': preview, 'total_chars': json_string_length(value)}
    text = json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    if len(text) <= limit:
        return value
    return {'truncated': True, 'preview': text[:limit], 'total_chars': len(text)}


@contextmanager
def json_output(path, *, compressed=False):
    """Publish the completed UTF-8 document only after all writes and closes succeed."""
    from io import TextIOWrapper
    import tempfile
    path = Path(path).expanduser().absolute()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f'.{path.name}.', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as raw:
            stream = raw
            if compressed:
                try:
                    import gzip
                except ImportError:
                    raise CopsError('--save-gz requires Python with zlib') from None
                stream = gzip.GzipFile(filename='', fileobj=raw, mode='wb', compresslevel=1, mtime=0)
            with TextIOWrapper(stream, encoding='utf-8', errors='backslashreplace', newline='\n') as f:
                yield f, str(path)
                f.write('\n')
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def save_json(path, value, *, compressed=False):
    with json_output(path, compressed=compressed) as (f, destination):
        json.dump(value, f, ensure_ascii=False, indent=2, allow_nan=False)
    return destination


def expire_artifacts(directory, days):
    import re
    import stat
    # Match only opted-in temporary names from mkstemp and native/render.inc.
    names = re.compile(r'expiring-(?:text-(?:[a-z0-9_]{8}|[0-9a-f]{16})\.txt(?:\.gz)?|'
                       r'qa-[a-z0-9_]{8}\.txt|verify-[a-z0-9_]{8}\.log\.gz)')
    cutoff = int(time.time()) - days * 86400
    with os.scandir(directory) as entries:
        for entry in entries:
            if not names.fullmatch(entry.name):
                continue
            try:
                # DirEntry.stat can report zero links on Windows.
                info = os.stat(entry.path, follow_symlinks=False)
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_mtime >= cutoff:
                    continue
                if os.name == 'nt':
                    if info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                        continue
                elif info.st_uid != os.getuid():
                    continue
                os.unlink(entry.path)
            except OSError:
                continue  # Locked or already removed by a concurrent writer.


@contextmanager
def new_artifact(prefix='text-', *, suffix=None):
    if not ALLOW_ARTIFACTS:
        raise CopsError('output exceeds the prompt limit, select fewer lines')
    from pathlib import Path
    import tempfile
    from cops_remote import private_dir
    compressed = prefix == 'text-' and os.environ.get('COPS_TEXT_GZIP') == '1'
    if compressed:
        try:
            import gzip
        except ImportError:
            raise CopsError('COPS_TEXT_GZIP requires Python with zlib') from None
    directory = Path(os.environ.get('XDG_STATE_HOME', str(Path.home() / '.local/state'))) / 'cops/output'
    private_dir(directory)
    value = os.environ.get('COPS_OUTPUT_DAYS', '')
    days = int(value) if (value and len(value) <= 4 and value[0] != '0'
                          and value.isascii() and value.isdecimal()) else 0
    if days:
        prefix = 'expiring-' + prefix
    fd, name = tempfile.mkstemp(prefix=prefix, suffix=suffix or ('.txt.gz' if compressed else '.txt'), dir=directory)
    try:
        with os.fdopen(fd, 'wb') as raw:
            if compressed:
                with gzip.GzipFile(filename='', fileobj=raw, mode='wb', compresslevel=1, mtime=0) as stream:
                    yield stream, name
            else:
                yield raw, name
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise
    if days:
        try:
            expire_artifacts(directory, days)
        except OSError:
            pass  # A failed directory scan must not hide the new capture.


def output_artifact(text, prefix='text-'):
    with new_artifact(prefix) as (stream, name):
        stream.write(text.encode('utf-8', 'backslashreplace'))
    return name


def artifact_preview(text, length, path):
    # Fixed width keeps the byte offset independent of the footer length.
    rest = 'tail -c+00000 FILE'
    if path.endswith('.gz'):
        rest = ('decompress FILE, start at byte +00000 (1-based)' if os.name == 'nt'
                else 'gzip -dc -- FILE | tail -c+00000')
    footer = f'\n[Rendered output: {length} characters. Rest: {rest}]\nFull text: {path}'
    preview = text[:max(0, HUMAN_OUTPUT_CHARS - len(footer) - 1)]
    return preview + footer.replace('+00000', f'+{len(preview.encode()) + 1:05d}', 1)


def overwrites_input(destination, sources):
    """Match existing inputs by identity, including hard links and case aliases.

    The destination is already resolved. Keep the name check for inputs that
    may not exist yet, such as an expected job result.
    """
    try:
        target = destination.stat()
    except FileNotFoundError:
        target = None
    for name in sources:
        path = Path(name)
        if target is not None:
            try:
                if os.path.samestat(target, path.stat()):
                    return True
                continue
            except (FileNotFoundError, NotADirectoryError):
                pass
        if destination == path.resolve():
            return True
    return False


def emit(args, result, lines, *, raw=None, end='\n'):
    if REMOTE_CHANNEL is not None:
        REMOTE_CHANNEL(result, lines, raw)
        return
    if getattr(args, 'save', None):
        import socket
        destination = Path(args.save).expanduser().resolve()
        sources = [result['file']] if 'file' in result else result.get('searched', [])
        remote = result.get('remote')
        same_machine = not remote or remote.get('hostname') == socket.gethostname()
        if same_machine and getattr(args, 'host', None) and args.command == 'job':
            validate_job_save(args)
        if same_machine and isinstance(raw, dict) and 'diffs' in raw and 'root' in raw:
            # The saved check can include renames and files beyond the displayed page.
            sources = (Path(raw['root']) / change[key] for group in raw['diffs']
                       for change in group['files'] for key in ('path', 'old_path') if key in change)
        if same_machine and overwrites_input(destination, sources):
            raise CopsError('--save must not overwrite an input file')
        result['saved_to'] = save_json(args.save, raw if raw is not None else result,
                                       compressed=hasattr(args, 'save_gz'))
    render_output(args, result, lines, end)


def render_output(args, result, lines, end='\n'):
    if getattr(args, 'json', False):
        text = json.dumps(result, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
        print(text.encode('utf-8', 'backslashreplace').decode('utf-8'), flush=True)
    else:
        text = '\n'.join(lines)
        if 'saved_to' in result:
            text += f"\nSaved: {result['saved_to']}"
            end = '\n'
        text = text.encode('utf-8', 'backslashreplace').decode('utf-8')
        if len(text) + len(end) > HUMAN_OUTPUT_CHARS:
            end = '\n'
            text = artifact_preview(text, len(text), output_artifact(text))
        print(text, end=end, flush=True)


def gzip_input(stream):
    # Avoid importing gzip and its optional zlib dependency for ordinary reads.
    gzip = sys.modules.get('gzip')
    return gzip is not None and isinstance(stream, gzip.GzipFile)


def skip_line_blocks(stream, count):
    """Skip up to count physical lines, leaving nonseekable gaps to the caller."""
    if count <= 0 or not hasattr(stream, 'seekable') or not stream.seekable():
        return 0
    if count < 4096 or gzip_input(stream):
        # A backward seek on gzip restarts decompression. Bound even huge skipped lines.
        for skipped in range(count):
            chunk = stream.readline(65536)
            if not chunk:
                return skipped
            while len(chunk) == 65536 and not chunk.endswith(b'\n'):
                chunk = stream.readline(65536)
        return count
    skipped = 0
    partial = False
    while chunk := stream.read(65536):
        lines = chunk.count(b'\n')
        if skipped + lines >= count:
            # Only the block containing the boundary needs to be split.
            unread = len(chunk.split(b'\n', count - skipped)[-1])
            if unread:
                stream.seek(-unread, os.SEEK_CUR)
            return count
        skipped += lines
        partial = not chunk.endswith(b'\n')
    return skipped + partial


def slice_lines(args, source):
    skipped = skip_line_blocks(source, args.first - 1)
    return [s.removesuffix(b'\n').decode('utf-8', 'surrogateescape')
            for s in islice(source, args.first - 1 - skipped, args.last_line - skipped)]


def close_pipe():
    # A downstream reader such as head can finish before us. Prevent a second
    # broken-pipe exception when Python flushes stdout during shutdown.
    with open(os.devnull, 'w') as sink:
        os.dup2(sink.fileno(), sys.stdout.fileno())
    return 0


def plain_lines(words):
    # Only the unambiguous positive positional form. Let argparse diagnose everything else.
    if (len(words) not in (3, 4) or words[0] not in ('11', 'lines')
            or words[1].startswith('-') or '~' in words[1] or words[1][-3:].lower() == '.gz'):
        return None
    try:
        first, last = int(words[2]), int(words[-1])
    except ValueError:
        return None
    if not 1 <= first <= last <= sys.maxsize:
        return None
    from types import SimpleNamespace
    args = SimpleNamespace(first=first, last_line=last)
    try:
        try:
            stream = open(words[1], 'rb')
        except OSError:
            return None  # Preserve normal path handling and suggestions on errors.
        with stream:
            rows = slice_lines(args, stream)
        if rows:
            render_output(args, {}, rows)
        return 0
    except BrokenPipeError:
        return close_pipe()
    except (CopsError, OSError, ValueError) as exc:
        print(f'cops: {exc}', file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == '__main__':
    # Under -I the script directory is absent from sys.path. Wait until this
    # module can handle oversized output. Git reads need the imports below.
    if source_command and sys.flags.safe_path:
        try:
            code = plain_read(words[0], words[1:], local_only=True)
        except CopsError as exc:
            print(f'cops: {exc}', file=sys.stderr)
            code = 2
    else:
        code = plain_lines(words)
    if code is not None:
        sys.exit(code)


# Plain reads finish before loading the general CLI and its dependencies.
import argparse
import json
from pathlib import Path
import re
import shlex
import subprocess


def check_search_output(args, sources, error, found):
    if error and not found:
        raise CopsError(error)
    if getattr(args, 'save', None):
        dest = Path(args.save).expanduser().resolve()
        if overwrites_input(dest, sources):
            raise CopsError('--save must not overwrite an input file')


def emit_search(args, field, rows, lines, *, sources, error='', total=None, more=False, full=None, saved_to=None):
    if saved_to is None:
        check_search_output(args, sources, error, rows or total)
    if total is None and not more:
        result, status = {field: rows}, 0 if rows else 1
    else:
        from cops_source import search_page
        result, lines, status = search_page(args, field, rows, lines, total, more)
    if error:
        result.update(partial=True, diagnostic=error)
    if saved_to is not None:
        result['saved_to'] = saved_to
        render_output(args, result, lines)
    elif rows or total is not None or getattr(args, 'json', False) or getattr(args, 'save', None):
        raw = None
        if full is not None and getattr(args, 'save', None):
            raw = {**result, field: full}
            raw.pop('next', None)
        emit(args, result, lines, raw=raw)
    if error:
        raise CopsError(error)
    return status


def pytest_command(args):
    from cops_pytest import run
    return run(args.pytest_args, getattr(args, 'json', False))


def shell_frame(args):
    from cops_frame import GUIDE, POSITIONAL_GUIDE
    guide = POSITIONAL_GUIDE if args.format == 'p' else GUIDE
    emit(args, {'guide': guide}, [guide])


def run_tests(cmd, directory, jobs, timeout):
    """Run discovery once, or each test module in its own process, within one deadline."""
    deadline = time.monotonic() + timeout

    def attempt(argv):
        left = deadline - time.monotonic()
        if left <= 0:
            return '', '', 124
        try:
            check = run(argv, check=False, timeout=left, cwd=directory)
            return check.stdout, check.stderr, check.returncode
        except subprocess.TimeoutExpired as exc:
            return *(text.decode('utf-8', 'replace') if isinstance(text, bytes) else text or ''
                     for text in (exc.output, exc.stderr)), 124

    # Large modules tend to take longest. Start them first.
    modules = sorted((directory / 'tests').glob('test*.py'), key=lambda path: (-path.stat().st_size, path.name))
    if jobs == 1 or not modules:
        return [attempt(cmd)]
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(jobs) as pool:
        return list(pool.map(attempt, ([*cmd, '-p', path.name] for path in modules)))


def self_check(args):
    directory = Path(__file__).resolve().parent
    if not (directory / 'tests').is_dir():
        raise CopsError(f'test suite not found: {directory / "tests"}')
    cmd = [sys.executable, '-m', 'unittest', 'discover', '-s', str(directory / 'tests'), '-q']
    module = None
    if args.module is not None:
        module = 'test_' + args.module.removeprefix('test_')
        if module == 'test_' or not module.isidentifier():
            raise CopsError('expected a test module name, e.g. efficiency')
        cmd.extend(['-p', module + '.py'])
    for pattern in args.patterns:
        if not pattern.strip():
            raise CopsError('-k needs a test name or pattern')
        cmd.append('-k' + pattern)
    start = time.monotonic()
    runs = run_tests(cmd, directory, 1 if module or args.patterns else args.jobs, args.timeout)
    stdout, stderr = (''.join(texts) for texts in zip(*(texts for *texts, _ in runs), strict=True))
    codes = {code for *_, code in runs}
    timed_out = 124 in codes
    # A module without tests exits 5 on Python 3.12+. The total decides.
    code = 124 if timed_out else max(codes - {0, 5}, default=0)
    log = 'stdout:\n' + stdout + '\nstderr:\n' + stderr
    count, summary = None, ''
    for _, errors, _ in runs:
        summaries = re.findall(r'(?m)^Ran (\d+) tests? in [^\r\n]*(?:\r?\n\r?\n([^\r\n]*))?', errors)
        if summaries:
            count, summary = (count or 0) + int(summaries[-1][0]), summaries[-1][1]
    passed = code == 0 and count is not None and count > 0
    if code == 0 and not passed:
        code = 2
    # Tests can print FAIL: and ERROR: on either stream. unittest frames each
    # report on stderr and may put the test's short description after its ID.
    pattern = r'={70}\r?\n(?:FAIL|ERROR): ([^\r\n]+)\r?\n(?:[^\r\n]*\r?\n)?-{70}\r?\n'
    reports = [] if passed else list(islice(re.finditer(pattern, stderr), 5))
    failures = [report[1][:160] for report in reports]
    result = {'suite': 'cops', 'passed': passed, 'tests_run': count, 'exit_code': code, 'timed_out': timed_out,
              'elapsed_seconds': round(time.monotonic() - start, 3), 'failures': failures}
    filtered = bool(module or args.patterns)
    scope = ''
    if module:
        result['module'] = module
    if args.patterns:
        result['patterns'] = args.patterns
    if filtered:
        scope = 'filtered, '
        skipped = re.match(r'(?:OK|FAILED) \([^)]*\bskipped=(\d+)\b', summary)
        if skipped:
            result['skipped'] = int(skipped[1])
            scope += f'{skipped[1]} skipped, '
    status = 'PASS' if passed else ('TIMEOUT' if timed_out else 'FAIL')
    unit = 'test' if count == 1 else 'tests'
    lines = [f"{status}: {count if count is not None else 'unknown'} COPS {unit} ({scope}{result['elapsed_seconds']}s)",
             *failures]
    if filtered and failures and not passed and not timed_out:
        from cops_pytest import child_traceback, failure_preview
        lines[1:] = [re.sub(r'^(\w+) \(([\w.]+\.\1)\)$', r'\2', name) for name in failures]
        offset = reports[0].end()
        block = stderr[offset:offset + 65536].partition('\n' + '=' * 70)[0]
        detail = child_traceback(block)
        if detail and detail.isprintable():
            result['first_failure'] = failure_preview(detail, True)
            lines.insert(2, '  ' + result['first_failure'])
    clean = passed and not stdout and re.fullmatch(
        r'-+\nRan \d+ tests? in [\d.]+s\n\nOK\n?', stderr.replace('\r\n', '\n'))
    if not (filtered and clean) or getattr(args, 'json', False) or getattr(args, 'save', None):
        result['log'] = output_artifact(log, prefix='qa-')
        lines.append(f"Full test log: {result['log']}")
    emit(args, result, lines)
    return code


def process_status(pid, *, timeout=30):
    result = run(['ps', '-p', str(pid), '-o', 'pid=,stat=,etime=,pcpu=,rss='], check=False, timeout=timeout)
    if result.returncode == 1 and not result.stdout.strip() and not result.stderr.strip():
        return {'pid': pid, 'alive': False}
    if result.returncode:
        raise CopsError(f'ps: {result.stderr.strip()[:500]}')
    parts = result.stdout.split()
    if len(parts) != 5:
        raise CopsError('ps returned an unexpected process record')
    return {'pid': int(parts[0]), 'alive': not parts[1].startswith('Z'), 'state': parts[1],
            'elapsed': parts[2], 'cpu_percent_avg': float(parts[3]), 'rss_kib': int(parts[4])}


def job_summary(raw):
    summary = {}
    for field in JOB_FIELDS:
        try:
            summary[field] = select(raw, field)
        except (KeyError, IndexError):
            pass
    return summary


def job_snapshot(path, pid=None, *, process_timeout=30, deadline=None):
    from datetime import datetime, timezone
    path = Path(path).expanduser().absolute()
    if path.is_dir():
        path = next((path / f for f in JOB_FILES
                     if (path / f).is_file()), path / 'result.json')
    raw, stamp = read_json(path, with_mtime=True)
    if not isinstance(raw, dict):
        raise CopsError(f'{path}: expected a JSON object')
    summary = job_summary(raw)
    inferred_pid = raw.get('pid')
    if pid is None and isinstance(inferred_pid, int) and not isinstance(inferred_pid, bool) and inferred_pid > 0:
        pid = inferred_pid
    status = str(summary.get('status', summary.get('state', 'unknown'))).lower()
    result = {'file': str(path), 'observed_at': datetime.now(timezone.utc).isoformat(),
              'updated_at': datetime.fromtimestamp(stamp, timezone.utc).isoformat(),
              'age_seconds': round(max(0, time.time() - stamp), 1),
              'summary': {k: bounded(v, 1200 if k == 'error' else 400) for k, v in summary.items()}, 'terminal': status in SUCCESS | FAILED,
              'failed': status in FAILED, 'process': None}
    if pid:
        if deadline is not None:
            process_timeout = min(process_timeout, deadline - time.monotonic())
            if process_timeout <= 0:
                raise subprocess.TimeoutExpired('ps', 0)
        result['process'] = process_status(pid, timeout=process_timeout)
    return result, {'snapshot': result, 'result': raw}


def job_lines(result):
    s = result['summary']
    return [f"Job: {result['file']}",
            f"Updated: {result['updated_at']} ({result['age_seconds']}s ago)",
            'Summary: ' + json.dumps(s, ensure_ascii=False),
            'Process: ' + (json.dumps(result['process']) if result['process'] else 'not checked; pass --pid PID')]


def validate_job_save(args):
    source = Path(args.path).expanduser()
    if getattr(args, 'save', None) and source.is_dir():
        destination = Path(args.save).expanduser().resolve()
        if overwrites_input(destination, (source / name for name in JOB_FILES)):
            raise CopsError('--save must not replace or create a job input file')


def job_status(args):
    validate_job_save(args)
    result, raw = job_snapshot(args.path, args.pid, process_timeout=getattr(args, 'timeout', 30))
    emit(args, result, job_lines(result), raw=raw)
    return 3 if result['failed'] else 0


def watch_timeout(args, result, raw):
    if result is None:
        result = {'file': str(Path(args.path).expanduser().absolute()), 'summary': {},
                  'terminal': False, 'failed': False, 'process': None}
        raw = {'snapshot': result, 'result': None}
    result['event'] = 'timeout'
    emit(args, result, [f'Timed out after {args.timeout:g}s; latest summary: {json.dumps(result["summary"])}'], raw=raw)
    return 124


def _native_job_resume():
    state = os.environ.pop('_COPS_NATIVE_JOB_RESUME', None)
    if not state:
        return None
    try:
        deadline, snapshot = json.loads(state)
        if (type(deadline) in (float, int) and 0 < deadline < float('inf') and
                isinstance(snapshot, dict) and set(snapshot) == {
                    'file', 'observed_at', 'updated_at', 'age_seconds', 'summary', 'terminal', 'failed', 'process'
                } and isinstance(snapshot['summary'], dict) and snapshot['process'] is None):
            return deadline, snapshot
    except (TypeError, ValueError):
        pass
    return None


def job_watch(args):
    validate_job_save(args)
    deadline, previous = time.monotonic() + args.timeout, None
    result, raw = None, None
    if not getattr(args, 'save', None) and (resume := _native_job_resume()):
        native_deadline, result = resume
        deadline = min(deadline, native_deadline)
        previous = json.dumps([result['summary'], None], sort_keys=True)
    while True:
        for attempt in range(2):
            if time.monotonic() >= deadline:
                return watch_timeout(args, result, raw)
            try:
                result, raw = job_snapshot(args.path, args.pid, deadline=deadline)
                break
            except json.JSONDecodeError:
                if attempt:
                    raise
                # Tolerate one partial write without sleeping beyond the deadline.
                time.sleep(min(args.interval, 0.2, max(0, deadline - time.monotonic())))
            except subprocess.TimeoutExpired:
                return watch_timeout(args, result, raw)
        if time.monotonic() >= deadline:
            return watch_timeout(args, result, raw)
        process = result['process']
        signature = json.dumps([job_summary(raw['result']), process and (process['pid'], process['alive'])], sort_keys=True)
        changed = previous is not None and signature != previous
        if signature != previous:
            result['event'] = 'initial' if previous is None else 'change'
            emit(args, result, job_lines(result), raw=raw)
        if result['terminal']:
            return 3 if result['failed'] else 0
        if args.until == 'change' and changed:
            return 0
        previous = signature
        time.sleep(min(args.interval, max(0, deadline - time.monotonic())))


def json_get(args):
    path = Path(args.path).expanduser().absolute()
    source = read_json(path)
    selected, missing = {}, []
    for field in args.fields:
        try:
            selected[field] = select(source, field)
        except (KeyError, IndexError):
            missing.append(field)
    result = {'file': str(path), 'values': {k: bounded(v, args.chars) for k, v in selected.items()}, 'missing': missing}
    lines = [f'{k}: {json.dumps(v, ensure_ascii=False)}' for k, v in result['values'].items()]
    if missing:
        lines.append('Missing: ' + ', '.join(missing))
    emit(args, result, lines, raw={'file': str(path), 'values': selected, 'missing': missing})
    return 1 if missing else 0


def parse_status(text):
    branch, changes = {}, []
    records = iter(text.split('\0'))
    for record in records:
        if record.startswith('# branch.'):
            key, _, value = record[9:].partition(' ')
            branch[key] = value
        elif record.startswith('1 '):
            fields = record.split(' ', 8)
            changes.append({'status': fields[1], 'path': fields[8]})
        elif record.startswith('2 '):
            fields = record.split(' ', 9)
            changes.append({'status': fields[1], 'path': fields[9], 'original_path': next(records)})
        elif record.startswith('u '):
            fields = record.split(' ', 10)
            changes.append({'status': fields[1], 'path': fields[10]})
        elif record.startswith('? '):
            changes.append({'status': '??', 'path': record[2:]})
    return branch, changes


def parse_worktrees(text):
    result = []
    for block in text.strip('\0').split('\0\0'):
        entry = {}
        for line in block.split('\0'):
            key, _, value = line.partition(' ')
            entry[key] = value if value else True
        if 'worktree' in entry:
            result.append(entry)
    return result


def instruction_files(path):
    home = Path(os.environ.get('CODEX_HOME', str(Path.home() / '.codex'))).expanduser()
    directories = [home, *reversed(path.parents), path]
    result = []
    for directory in directories:
        for name in ('AGENTS.override.md', 'AGENTS.md'):
            f = directory / name
            if f.is_file():
                if str(f) not in result:
                    result.append(str(f))
                break
    return result


def repo_inspect(args):
    path = Path(args.path).expanduser().resolve()
    if path.is_file():
        path = path.parent
    root = run(['git', '-C', str(path), 'rev-parse', '--show-toplevel']).stdout.removesuffix('\n')
    git = ['git', '-C', root]
    branch, changes = parse_status(run([*git, 'status', '--porcelain=v2', '--branch', '-z', '--untracked-files=normal']).stdout)
    worktrees = parse_worktrees(run([*git, 'worktree', 'list', '--porcelain', '-z']).stdout)
    raw = {'root': root, 'branch': branch, 'clean': not changes, 'changes_total': len(changes),
           'changes': changes, 'worktrees_total': len(worktrees), 'worktrees': worktrees,
           'instruction_files': instruction_files(path)}
    result = {**raw, 'changes': changes[:args.limit], 'worktrees': worktrees[:args.limit]}
    lines = [f'Repository: {root}', 'Branch: ' + json.dumps(branch),
             f'Changes: {len(changes)}; worktrees: {len(worktrees)}']
    lines += [f"  {c['status']} {json.dumps(c['path'], ensure_ascii=False)}" for c in result['changes']]
    if len(changes) > args.limit:
        lines.append(f'  … {len(changes) - args.limit} more; use --limit or --save')
    lines += [f"Worktree: {w['worktree']} ({w.get('branch', 'detached')})" for w in result['worktrees']]
    if len(worktrees) > args.limit:
        lines.append(f'  … {len(worktrees) - args.limit} more worktrees; use --limit or --save')
    lines += [f'Instructions: {f}' for f in result['instruction_files']]
    emit(args, result, lines, raw=raw)
    return 0


def diff_files(text):
    # With -z, a rename has an empty path followed by the old and new paths.
    records = iter(text.removesuffix('\0').split('\0') if text else [])
    files = []
    for record in records:
        added, deleted, path = record.split('\t', 2)
        row = {'added': None if added == '-' else int(added), 'deleted': None if deleted == '-' else int(deleted)}
        if not path:
            row['old_path'] = next(records)
            path = next(records)
        files.append({**row, 'path': path})
    return files


def diff_scopes(git, args):
    scopes = [('staged', ['--cached'])]
    revisions = {}
    if args.rev_range is not None:
        parts = re.fullmatch(r'(.+?)(\.{2,3})([^.].*)', args.rev_range)
        if not parts:
            raise CopsError('--range requires BASE..HEAD or BASE...HEAD')
        base, dots, head = parts.groups()
        for key, rev in [('base', base), ('head', head)]:
            revisions[key] = run([*git, 'rev-parse', '--verify', '--end-of-options', rev + '^{commit}']).stdout.strip()
        scopes = [(args.rev_range, [revisions['base'] + dots + revisions['head']])]
    elif not args.staged:
        scopes.append(('unstaged', []))
    return scopes, revisions


def diff_paths(parser):
    parser.add_argument('-g', '--pathspec', action='append', default=[], metavar='PATH',
                        help='limit to a Git pathspec relative to the worktree root (repeatable)')


def show_pathspecs(result, lines, paths):
    if paths:
        result['pathspecs'] = paths
        lines.insert(0, 'paths ' + json.dumps(paths, ensure_ascii=False, separators=(',', ':')))


def read_diff(git, spec, context=None, *, unmerged=False, paths=(), locations=False):
    # Git can refresh timestamps in the index even with GIT_OPTIONAL_LOCKS=0.
    diff = [*git, '-c', 'diff.autoRefreshIndex=false', 'diff', '--no-color', '--no-ext-diff',
            '--no-textconv', '--no-relative']
    options = [] if context is None else [f'--unified={context}', '--submodule=short']
    # Git can emit combined diffs instead of NUL-terminated statistics for
    # unresolved paths. Ask for the two streams separately in that case.
    selection = [*spec, '--', *paths]
    stats = run([*diff, '--numstat', '-z', *([] if unmerged else options), *selection],
                binary=locations).stdout
    patch = b'' if locations else ''
    if context is not None:
        if unmerged:
            patch = run([*diff, *options, *selection], binary=locations).stdout
        elif locations:
            # The range reader needs only ASCII headers. Avoid copying the
            # patch or decoding an entire diff to the width of its widest line.
            split = stats.find(b'\0\0')
            if split >= 0:
                patch = memoryview(stats)[split + 2:]
                stats = stats[:split]
        else:
            stats, _, patch = stats.partition('\0\0')
    if locations:
        stats = stats.decode('utf-8', 'surrogateescape')
    files = diff_files(stats)
    check = run([*diff, '--check', *selection], check=False)
    if check.returncode not in (0, 2) or (check.returncode and not check.stdout):
        raise CopsError(check.stderr.strip()[:1200] or f'git diff --check exited {check.returncode}')
    return files, check, patch


def repo_check(args):
    path = Path(args.path).expanduser()
    root = run(['git', '-C', str(path), 'rev-parse', '--show-toplevel']).stdout.removesuffix('\n')
    git = ['git', '-C', root]
    scopes, revisions = diff_scopes(git, args)
    groups, raw_groups, lines = [], [], []
    for name, spec in scopes:
        files, check, _ = read_diff(git, spec, paths=args.pathspec)
        group = {'scope': name, 'passed': check.returncode == 0, 'files_total': len(files),
                 'added': sum(f['added'] or 0 for f in files), 'deleted': sum(f['deleted'] or 0 for f in files)}
        raw_groups.append({**group, 'files': files, 'diagnostics': check.stdout})
        preview = '\n'.join(check.stdout.splitlines()[:args.limit])[:2000]
        groups.append({**group, 'files': files[:args.limit], 'diagnostics': preview,
                       'diagnostics_truncated': preview != check.stdout.removesuffix('\n')})
        if args.brief and group['passed']:
            if files:
                unit = 'file' if len(files) == 1 else 'files'
                lines.append(f"PASS {name} {len(files)} {unit} +{group['added']} -{group['deleted']}")
            continue
        label = 'PASS' if group['passed'] else 'FAIL'
        lines.append(f"{label}  {name}  {len(files)} files  +{group['added']} -{group['deleted']}")
        for f in files[:args.limit]:
            lines.append('  ' + json.dumps(f['path'], ensure_ascii=False))
        if len(files) > args.limit:
            lines.append(f'  … {len(files) - args.limit} more files')
        if preview:
            lines.append(preview)
            if groups[-1]['diagnostics_truncated']:
                lines.append('  … additional diagnostics available with --save')
    result = {'root': root, 'passed': all(g['passed'] for g in groups), 'revisions': revisions, 'diffs': groups}
    if not lines:
        lines.append('PASS 0 files')
    show_pathspecs(result, lines, args.pathspec)
    emit(args, result, lines, raw={**result, 'diffs': raw_groups})
    return 0 if result['passed'] else 1


def passages(stream):
    paragraph, start = [], 1
    for number, line in enumerate(stream, 1):
        if line.strip():
            paragraph.append(line.rstrip('\n'))
        else:
            if paragraph:
                yield start, '\n'.join(paragraph)
                paragraph.clear()
            start = number + 1
    if paragraph:
        yield start, '\n'.join(paragraph)


def context_search(args):
    terms = ' '.join(args.terms).casefold().split()
    if not terms:
        raise CopsError('provide at least one nonblank search term')
    if args.skip is not None and args.skip < 0:
        raise CopsError('skip must be nonnegative')
    skip = args.skip or 0
    if args.file:
        if args.directory is not None or args.topic is not None:
            raise CopsError('--file replaces the notes directory; omit --dir and --topic')
        paths = list(dict.fromkeys(path.expanduser() for path in args.file))
    else:
        base = args.directory
        if base is None:
            base = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config') / 'cops/context'
        if args.topic is not None and (not args.topic or Path(args.topic).name != args.topic):
            raise CopsError('--topic expects a note name without a directory')
        paths = [base / f'{args.topic}.md'] if args.topic else sorted(base.glob('*.md'))
    required = paths.copy() if args.file or args.topic else []
    if args.memory:
        memory = Path(os.environ.get('CODEX_HOME', str(Path.home() / '.codex'))).expanduser() / 'memories/MEMORY.md'
        required.append(memory)
        if memory not in paths:
            paths.append(memory)
    for path in required:
        if not path.is_file():
            raise CopsError(f'context source not found: {path}')
    page, searched = [], []
    full = [] if getattr(args, 'save', None) else None
    total = 0
    for path in paths:
        if not path.is_file():
            continue
        searched.append(str(path))
        with path.open(encoding='utf-8') as f:
            for start, text in passages(f):
                folded = text.casefold()
                if not all(term in folded for term in terms):
                    continue
                total += 1
                shown = skip < total <= skip + args.limit
                if shown or full is not None:
                    match = {'file': str(path), 'line': start, 'text': text}
                    if full is not None:
                        full.append(match)
                    if shown:
                        page.append(match)
    if not searched:
        raise CopsError('no context sources found')
    excerpts = []
    for match in page:
        text = match['text']
        if args.locations:
            excerpts.append(dict(file=match['file'], line=match['line'], last=match['line'] + text.count('\n')))
            continue
        folded = text.casefold()
        pos = min(folded.index(term) for term in terms)
        if len(folded) != len(text):
            count = 0
            for index, char in enumerate(text):
                count += len(char.casefold())
                if count > pos:
                    pos = index
                    break
        offset = max(0, pos - args.chars // 4) if len(text) > args.chars else 0
        excerpts.append({**match, 'line': match['line'] + text[:offset].count('\n'),
                         'text': text[offset:offset + args.chars],
                         'truncated': offset > 0 or len(text) > offset + args.chars})
    result = {'query': ' '.join(args.terms), 'searched': searched, 'matches_total': total, 'matches': excerpts}
    raw = {**result, 'matches': full} if full is not None else None
    if args.locations:
        groups = {}
        for m in excerpts:
            a, b = m['line'], m['last']
            groups.setdefault(m['file'], []).append(str(a) if a == b else f'{a}-{b}')
        lines = [f"{path}:{','.join(spans)}" for path, spans in groups.items()]
    else:
        lines = [f"{m['file']}:{m['line']}\n{m['text']}" + ('\n[excerpt truncated]' if m['truncated'] else '') for m in excerpts]
    lines.append(f'{total} matching passages; showing {len(excerpts)}')
    if (args.skip is not None or args.locations) and skip + len(excerpts) < total:
        result['next'] = skip + len(excerpts)
        lines.append(f"+ -s {result['next']}")
    emit(args, result, lines, raw=raw)
    return 0 if page else 1


def discussion_read(args):
    if args.since is not None and not args.since.strip():
        raise CopsError('--since cursor must not be empty')
    owner, sep, repo = args.repo.partition('/')
    if not sep or not owner or not repo or '/' in repo:
        raise CopsError('repository must be OWNER/REPO')
    after, comments, info, discussion = args.since, [], {}, None
    target = args.limit if after else (args.last or 5)
    while len(comments) < target:
        count = min(100, target - len(comments))
        paging = 'first:$count, after:$cursor' if args.since else 'last:$count'
        cursor_decl = ', $cursor:String' if args.since else ''
        query = ('query($owner:String!,$repo:String!,$number:Int!,$count:Int!' + cursor_decl + ') {'
                 ' repository(owner:$owner,name:$repo) { discussion(number:$number) { title url'
                 ' comments(' + paging + ') { pageInfo { endCursor hasNextPage hasPreviousPage }'
                 ' nodes { id createdAt updatedAt url author { login } body } } } } }')
        argv = ['gh', 'api', 'graphql', '-f', 'query=' + query, '-f', f'owner={owner}',
                '-f', f'repo={repo}', '-F', f'number={args.number}', '-F', f'count={count}']
        if args.since:
            argv += ['-f', f'cursor={after}']
        response = json.loads(run(argv).stdout)
        if response.get('errors'):
            raise CopsError(json.dumps(response['errors'])[:1200])
        repository = response.get('data', {}).get('repository')
        discussion = repository and repository.get('discussion')
        if not discussion:
            raise CopsError('discussion not found or not accessible')
        connection = discussion['comments']
        comments.extend(connection['nodes'])
        info = connection['pageInfo']
        cursor = info.get('endCursor')
        if not args.since or not info['hasNextPage']:
            break
        if not cursor or cursor == after:
            raise CopsError('GitHub returned a nonadvancing pagination cursor')
        after = cursor
    raw = {'repository': args.repo, 'number': args.number, 'title': discussion['title'], 'url': discussion['url'],
           'comments': comments, 'next_cursor': info.get('endCursor') or args.since,
           'has_more': info.get('hasNextPage', False), 'has_older': info.get('hasPreviousPage', False)}
    result = {**raw, 'comments': [{**c, 'body': c['body'][:args.chars],
                                 'body_truncated': len(c['body']) > args.chars} for c in comments]}
    lines = [f"{result['title']} — {result['url']}"]
    for comment in result['comments']:
        lines += [f"{comment['createdAt']} {(comment['author'] or {}).get('login', '[deleted]')} — {comment['url']}",
                  comment['body'] + ('\n[body truncated; use --save for full comments]' if comment['body_truncated'] else '')]
    lines += [f"Next cursor: {result['next_cursor']}", f"More new comments: {result['has_more']}"]
    emit(args, result, lines, raw=raw)
    return 0


def line_range(value):
    first, dash, last = value.partition('-')
    if first.isascii() and first.isdecimal() and int(first) > 0:
        if not dash:
            return int(first), int(first)
        if not last:
            return int(first), None
        if last.isascii() and last.isdecimal() and int(last) >= int(first):
            return int(first), int(last)
    raise argparse.ArgumentTypeError('expected N, N-M or N- with positive, ordered line numbers')


def closed_ranges(numbers):
    ranges = []
    for part in numbers.split(','):
        if part.startswith('-') and part.isascii() and part[1:].isdecimal() and int(part) < 0:
            ranges.append((int(part), -1))
        else:
            ranges.append(line_range(part))
    if any(last is None for _, last in ranges):
        raise argparse.ArgumentTypeError('expected a line number or a closed range')
    return ranges


def page_number(value):
    number = int(value)
    if number < 0:
        raise argparse.ArgumentTypeError('must be nonnegative')
    return number


def positive_int(value):
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError('must be positive')
    return number


def positive_float(value):
    number = float(value)
    if not 0 < number < float('inf'):
        raise argparse.ArgumentTypeError('must be finite and positive')
    return number


def output_flags(parser):
    parser.add_argument('--json', action='store_true', default=argparse.SUPPRESS, help='JSON (watch uses JSONL)')
    parser.add_argument('--save', default=argparse.SUPPRESS, metavar='FILE', help='full local JSON (SSH log references)')
    parser.add_argument('--save-gz', default=argparse.SUPPRESS, metavar='FILE', help='gzip the full JSON')


def remote_flags(parser, *, timeout=True):
    parser.add_argument('--host', help='inspect through SSH using the local cops source; no remote installation needed')
    parser.add_argument('--connect-timeout', type=positive_float, default=8, help='SSH connection seconds (default: 8)')
    parser.add_argument('--no-reuse', action='store_true', help='disable the cops-owned SSH connection sharing profile')
    if timeout:
        parser.add_argument('--timeout', type=positive_float, default=30, help='operation budget seconds (default: 30)')


class _ValidationFormatter(argparse.HelpFormatter):
    # Python 3.14 loads inspect/dataclasses for a theme validation never uses.
    def _set_color(self, color):
        pass


class CliParser(argparse.ArgumentParser):
    if sys.version_info < (3, 14):
        def _match_arguments_partial(self, actions, pattern):
            # Older argparse releases, including 3.12.3, consume empty slots
            # before flags in "117 FILE -p items COLUMN". On patched versions
            # argparse already removes these trailing zeros.
            counts = super()._match_arguments_partial(actions, pattern)
            if pattern.startswith('O', sum(counts)):
                while counts and not counts[-1]:
                    counts.pop()
            return counts

    if hasattr(argparse.ArgumentParser, '_get_validation_formatter'):
        def _get_validation_formatter(self):
            if self._cached_formatter is None:
                if sys.version_info >= (3, 15):
                    # Keep argparse's theme cache without measuring the terminal.
                    formatter = self.formatter_class(prog=self.prog, width=80)
                    formatter._set_color(False)
                    self._cached_formatter = formatter
                else:
                    self._cached_formatter = _ValidationFormatter(prog=self.prog, width=80)
            return self._cached_formatter
    elif sys.version_info < (3, 14):
        _validation = argparse.HelpFormatter(prog='', width=80)

        def add_argument(self, *args, **options):
            # Older releases import shutil and measure the terminal for every
            # argument, only to check its metavar. Help keeps the real formatter.
            self._get_formatter = lambda: self._validation
            try:
                return super().add_argument(*args, **options)
            finally:
                del self._get_formatter

    def add_subparsers(self, **options):
        # Without parent operands the default prefix is simply the program name.
        if not self._get_positional_actions():
            options.setdefault('prog', self.prog.strip())
        return super().add_subparsers(**options)


def parser(command=None, leaf=None):
    from cops_codes import COMMANDS, add_code_parsers

    # Discovery and usage errors need the complete menu. Ordinary requests only
    # load the module and argparse branch that will actually handle them.
    if command not in {route[0] for route in COMMANDS.values()} | {'id', 'link'}:
        command = None
    # Only a known verb can skip its siblings. Help and errors list them all.
    if (command, leaf) not in {route[:2] for route in COMMANDS.values()}:
        leaf = None
    p = CliParser(formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='''cops GROUP lists commands. ID+500 for JSON.
cops ssh HOST -- COMMAND ARG...''')
    output_flags(p)
    commands = p.add_subparsers(dest='command', metavar='COMMAND', required=True)
    if command in (None, 'gh', 'issue', 'run'):
        from cops_github import add_github_parsers
        add_github_parsers(commands)
    if command == 'peek':
        from cops_reads import add_peek
        add_peek(commands)
    elif command in (None, 'match', 'hits', 'lines', 'fold', 'http'):
        from cops_reads import add_reads
        add_reads(commands)
    if command in (None, 'paths', 'tree', 'checks', 'steps', 'workflows', 'body'):
        from cops_brief import add_brief_reads
        add_brief_reads(commands)
    if command in (None, 'symbol'):
        from cops_symbol import add_symbol
        add_symbol(commands)
    if command in (None, 'where', 'at', 'windows', 'tb'):
        from cops_lookup import add_lookups
        add_lookups(commands)
    if command in (None, 'outline', 'focus'):
        from cops_source import add_source
        add_source(commands)
    if command in (None, 'q', 'id', 'link'):
        add_code_parsers(commands)
    if command in (None, 'mail'):
        from cops_mail import add_mail_parsers
        add_mail_parsers(commands)
    if command in (None, 'text', 'fs'):
        from cops_local_reads import add_file_shortcuts
        add_file_shortcuts(commands)
    if command in (None, 'frame'):
        q = commands.add_parser('frame', description='Codex Code Mode recipe for compact full shell results with named or positional metadata')
        q.add_argument('format', nargs='?', choices=('p',), metavar='p', help='positional headers (default: named)')
        output_flags(q); q.set_defaults(handler=shell_frame)
    if command in (None, 'files'):
        from cops_inspect import file_search, search_scope_options
        q = commands.add_parser('files', help='matching paths (rg --files)')
        search_scope_options(q)
        q.add_argument('pattern', nargs='?', help='path regex, optional for glob or hidden traversal')
        q.add_argument('paths', nargs='*', metavar='DIR')
        q.add_argument('-i', '--ignore-case', action='store_true')
        q.add_argument('-n', '--limit', type=page_number, default=30,
                       help='maximum paths (default 30, 0 for count only)')
        q.add_argument('-c', '--count', action='store_true',
                       help='count all matches and show one ordered page (--json for full paths)')
        q.add_argument('-s', '--skip', type=int, metavar='N',
                       help='skip N matches in path order (implies --count)')
        output_flags(q); q.set_defaults(handler=file_search)
    if command in (None, 'pytest'):
        q = commands.add_parser('pytest', help='compact pytest report')
        q.add_argument('pytest_args', nargs=argparse.REMAINDER, metavar='PYTEST_ARG')
        q.set_defaults(handler=pytest_command)
    if command in (None, 'batch'):
        from cops_batch import add_batch
        add_batch(commands)
    if command in (None, 'tokens'):
        from cops_tokens import add_tokens
        add_tokens(commands)
    if command in (None, 'verify'):
        from cops_verify import add_verify
        add_verify(commands)
    if command in (None, 'ssh'):
        from cops_remote import ssh_run
        ssh = commands.add_parser('ssh', help='shared SSH commands')
        ssh.add_argument('host'); ssh.add_argument('--cwd', help='remote working directory')
        ssh.add_argument('--script', metavar='FILE', help='local Bash script, or - for stdin; otherwise use -- COMMAND ARG...')
        ssh.add_argument('--timeout', type=positive_float, default=60)
        ssh.add_argument('--connect-timeout', type=positive_float, default=8)
        ssh.add_argument('--no-reuse', action='store_true')
        ssh.add_argument('--chars', type=positive_int, default=4000, help='preview bytes per stdout/stderr stream (default: 4000)')
        output_flags(ssh); ssh.set_defaults(handler=ssh_run)
    if command in (None, 'job'):
        job = commands.add_parser('job', help='status and progress')
        sub = job.add_subparsers(required=True)
        for name, handler in [('status', job_status), ('watch', job_watch)]:
            q = sub.add_parser(name, help='one snapshot' if name == 'status' else 'poll internally; print meaningful changes')
            q.add_argument('path', help='JSON file or job directory (result.json, status.json, then progress.json)')
            q.add_argument('--pid', type=positive_int, help='check this PID (otherwise use a top-level pid if present)')
            if name == 'watch':
                q.add_argument('--interval', type=positive_float, default=5, help='poll seconds (default: 5)')
                q.add_argument('--timeout', type=positive_float, default=300, help='total seconds (default: 300)')
                q.add_argument('--until', choices=['terminal', 'change'], default='terminal')
            remote_flags(q, timeout=name != 'watch')
            output_flags(q); q.set_defaults(handler=handler)
    if command in (None, 'discussion'):
        discussion = commands.add_parser('discussion', help='GitHub comments and cursors')
        q = discussion.add_subparsers(required=True).add_parser('read')
        q.add_argument('repo', metavar='OWNER/REPO'); q.add_argument('number', type=positive_int)
        group = q.add_mutually_exclusive_group()
        group.add_argument('--last', type=positive_int, help='last N comments, at most 100 (default: 5)')
        group.add_argument('--since', metavar='CURSOR', help='read comments added after a previous next_cursor')
        q.add_argument('--limit', type=positive_int, default=5, help='maximum new comments with --since (default: 5)')
        q.add_argument('--chars', type=positive_int, default=1200, help='body characters per comment (default: 1200)')
        output_flags(q); q.set_defaults(handler=discussion_read)
    if command in (None, 'repo'):
        repo = commands.add_parser('repo', help='branches, worktrees and diffs')
        sub = repo.add_subparsers(required=True)
        if leaf in (None, 'lines', 'last', 'changed'):
            from cops_reads import add_repo_reads
            add_repo_reads(sub)
        if leaf not in ('lines', 'last', 'changed', 'tip', 'contains', 'inspect', 'check', 'review', 'brief'):
            from cops_local_reads import add_repo_shortcuts
            add_repo_shortcuts(sub)
        if leaf in (None, 'tip', 'contains'):
            from cops_inspect import remote_tip, repo_contains
            q = sub.add_parser('tip', help='print the full SHA of an exact remote branch')
            q.add_argument('branch')
            q.add_argument('--remote', default='origin')
            output_flags(q); q.set_defaults(handler=remote_tip)
            q = sub.add_parser('contains', help='is ANCESTOR in TIP? Quiet exit 0=yes, 1=no')
            q.add_argument('ancestor', metavar='ANCESTOR')
            q.add_argument('tip', metavar='TIP', nargs='?', default='HEAD')
            output_flags(q); q.set_defaults(handler=repo_contains)
        if leaf in (None, 'inspect'):
            q = sub.add_parser('inspect')
            q.add_argument('path', nargs='?', default='.')
            q.add_argument('--limit', type=positive_int, default=20, help='maximum changed files/worktrees displayed (default: 20)')
            remote_flags(q)
            output_flags(q); q.set_defaults(handler=repo_inspect)
        if leaf in (None, 'check'):
            q = sub.add_parser('check', help='Git diff statistics and whitespace/conflict-marker checks')
            q.add_argument('path', nargs='?', default='.')
            scope = q.add_mutually_exclusive_group()
            scope.add_argument('--staged', action='store_true', help='check only the staged diff')
            scope.add_argument('--range', dest='rev_range', metavar='BASE...HEAD', help='check BASE..HEAD or BASE...HEAD')
            diff_paths(q)
            q.add_argument('-q', '--brief', action='store_true', help='show only totals for passing diffs')
            q.add_argument('--limit', type=positive_int, default=12, help='file rows and diagnostic lines per diff')
            remote_flags(q); output_flags(q); q.set_defaults(handler=repo_check)
        if leaf in (None, 'review'):
            from cops_review import add_review
            add_review(sub)
        if leaf in (None, 'brief'):
            from cops_brief import add_task_brief
            add_task_brief(sub)
    if command in (None, 'context'):
        context = commands.add_parser('context', help='search notes and memory')
        q = context.add_subparsers(required=True).add_parser('search', description='Literal, case-insensitive words; all words must occur in the same paragraph.')
        q.add_argument('terms', nargs='+')
        q.add_argument('--dir', dest='directory', type=Path,
                       help='directory of Markdown notes (default: $XDG_CONFIG_HOME/cops/context or ~/.config/cops/context)')
        q.add_argument('-t', '--topic', help='search one note by filename without the .md extension')
        q.add_argument('-f', '--file', type=Path, action='append',
                       help='search this file in place of the notes directory (repeatable)')
        q.add_argument('-m', '--memory', action='store_true', help='also search the active CODEX_HOME memories/MEMORY.md')
        q.add_argument('-l', '--locations', action='store_true', help='group paragraph ranges by file for 114')
        q.add_argument('-s', '--skip', type=int, help='skip N matches and include a continuation when available')
        q.add_argument('-n', '--limit', type=positive_int, default=5); q.add_argument('-c', '--chars', type=positive_int, default=1200)
        output_flags(q); q.set_defaults(handler=context_search)
    if command in (None, 'json'):
        js = commands.add_parser('json', help='JSON fields and tables')
        sub = js.add_subparsers(required=True)
        q = sub.add_parser('get')
        q.add_argument('path'); q.add_argument('fields', nargs='+', help='dot paths; numeric components index arrays')
        q.add_argument('--chars', type=positive_int, default=1600, help='maximum serialized characters per field before preview')
        remote_flags(q)
        output_flags(q); q.set_defaults(handler=json_get)
        if leaf != 'get':
            from cops_tables import add_tables
            add_tables(sub)
    if command in (None, 'process'):
        process = commands.add_parser('process', help='process tree, IO and cgroups')
        sub = process.add_subparsers(required=True)
        if leaf in (None, 'cwd', 'exe'):
            from cops_local_reads import add_system_shortcuts
            add_system_shortcuts(sub, 'process')
        if leaf not in ('cwd', 'exe'):
            from cops_inspect import process_inspect, process_usage
            q = sub.add_parser('usage', help='elapsed time, CPU percent and resident KiB of one PID')
            q.add_argument('pid', type=positive_int)
            remote_flags(q); output_flags(q); q.set_defaults(handler=process_usage)
            q = sub.add_parser('inspect')
            q.add_argument('pid', type=positive_int); q.add_argument('--limit', type=positive_int, default=20)
            remote_flags(q); output_flags(q); q.set_defaults(handler=process_inspect)
    if command in (None, 'service'):
        service = commands.add_parser('service', help='systemd properties and journal')
        sub = service.add_subparsers(required=True)
        if leaf in (None, 'pid', 'active', 'enabled', 'props'):
            from cops_local_reads import add_system_shortcuts
            add_system_shortcuts(sub, 'service')
        if leaf not in ('pid', 'active', 'enabled', 'props'):
            from cops_inspect import service_inspect, service_log, service_state, service_timers
            q = sub.add_parser('state', help='unit ID, active state, substate and main exit status')
            q.add_argument('units', nargs='+', metavar='UNIT')
            q.add_argument('-u', '--usage', action='store_true', help='append PID, memory bytes, CPU nanoseconds and task count')
            q.add_argument('--system', action='store_true')
            remote_flags(q); output_flags(q); q.set_defaults(handler=service_state)
            q = sub.add_parser('log', help='newest journal messages for one unit')
            q.add_argument('unit')
            q.add_argument('-n', '--lines', type=positive_int, default=20)
            q.add_argument('--since', help='journalctl time expression')
            q.add_argument('--system', action='store_true')
            remote_flags(q); output_flags(q); q.set_defaults(handler=service_log)
            q = sub.add_parser('timers', help='matching user timers, one compact schedule per row')
            q.add_argument('patterns', nargs='*', metavar='GLOB')
            q.add_argument('--all', action='store_true', help='include inactive timers')
            q.add_argument('--system', action='store_true')
            remote_flags(q); output_flags(q); q.set_defaults(handler=service_timers)
            q = sub.add_parser('inspect')
            q.add_argument('unit'); q.add_argument('--system', action='store_true', help='inspect the system manager (default: user manager)')
            q.add_argument('--lines', type=positive_int, default=20); q.add_argument('--since', default='1 hour ago')
            q.add_argument('--chars', type=positive_int, default=600, help='message characters per journal entry')
            remote_flags(q); output_flags(q); q.set_defaults(handler=service_inspect)
    if command in (None, 'disk'):
        from cops_inspect import disk_inspect
        disk = commands.add_parser('disk', help='space and largest entries')
        q = disk.add_subparsers(required=True).add_parser('inspect')
        q.add_argument('path', nargs='?', default='.')
        q.add_argument('-n', '--limit', type=positive_int, default=20)
        q.add_argument('-f', '--filesystem', action='store_true',
                       help='only free, used and total bytes, without walking the directory')
        remote_flags(q); output_flags(q); q.set_defaults(handler=disk_inspect)
    if command in (None, 'pr'):
        from cops_github import add_pr_reads
        from cops_inspect import pr_inspect
        pr = commands.add_parser('pr', help='head, checks, reviews and changes')
        sub = pr.add_subparsers(required=True)
        add_pr_reads(sub)
        q = sub.add_parser('inspect')
        q.add_argument('repo', nargs='?', metavar='OWNER/REPO', help='default to the repository selected by gh')
        q.add_argument('number', type=positive_int, nargs='+')
        q.add_argument('-q', '--brief', action='store_true',
                       help='head, merge and review state, check totals and unresolved checks for up to 20 PRs')
        q.add_argument('-n', '--limit', type=page_number, default=20,
                       help='rows per section, 0 for totals only (default: 20)')
        q.add_argument('--timeout', type=positive_float, default=30)
        output_flags(q); q.set_defaults(handler=pr_inspect)
    if command in (None, 'check'):
        q = commands.add_parser('check', help='COPS self-tests and QA log',
                                description='Check the COPS installation with its own tests.')
        q.add_argument('module', nargs='?', metavar='MODULE',
                       help='discover one test module, e.g. efficiency or test_efficiency')
        q.add_argument('-k', dest='patterns', action='append', default=[], metavar='NAME',
                       help='match test names by substring or * pattern (repeat for alternatives)')
        q.add_argument('-j', '--jobs', type=positive_int, default=min(4, os.cpu_count() or 1), metavar='N',
                       help='test modules to run at once for the whole suite (default: up to 4)')
        q.add_argument('--timeout', type=positive_float, default=600, help='test budget seconds (default: %(default)s)')
        output_flags(q); q.set_defaults(handler=self_check)
    return p


def root_help(choices):
    from cops_codes import JSON_OFFSET
    return '\n'.join((
        ' '.join(choices),
        '10 -C2 search | 28 outline | 29 NAME definitions + refs | 51 -p Git review | 53 quiet check | 113 Markdown | 114 FILE:LINES | 115-118 JSON | 119 head + tail | 125 line counts | 126 file info',
        'cops GROUP lists subcommands',
        '8 KEY... or cops q KEY... finds signatures. Add -o for options. 8 -f 29 refs explains a flag',
        f'cops q ID [ID ...] shows options. ID+{JSON_OFFSET} selects JSON',
        '--json (watch JSONL)  --save FILE or --save-gz FILE (SSH log references)',
        'cops -hh full help',
    ))


def command_index(parser, argv):
    """A bare command group lists its children. Leaf commands retain their normal behavior."""
    if len(argv) > 1:
        return False
    def children(p):
        return next((action.choices for action in p._actions if isinstance(action, argparse._SubParsersAction)), {})
    root = children(parser)
    if argv in (['-h'], ['--help']):
        print(root_help(root))
        return True
    choices = root
    if argv:
        if argv[0] not in root:
            return False
        choices = children(root[argv[0]])
    if not choices:
        return False
    print(' '.join(choices))
    return True


def reject_unknown(parser, name):
    """Name a likely fix. argparse would list every command."""
    names = next(a.choices for a in parser._actions if isinstance(a, argparse._SubParsersAction))
    if name.startswith('-') or name in names:
        return
    import difflib
    import shutil
    from cops_codes import TOOL_NAMES
    close = difflib.get_close_matches(name, names, cutoff=.7)
    hint = f'Try 8 {shlex.quote(name)}'
    if not any(name in tools for tools in TOOL_NAMES.values()):
        if name and shutil.which(name):
            hint = f'Run the {name} program without cops'
        elif close:
            hint = 'Did you mean ' + ' or '.join(close) + '?'
    parser.error(f'{name!r} is not a COPS command. {hint}')


def main(argv=None, *, source_candidates=None):
    from cops_codes import expand_command
    try:
        argv = (expand_command(sys.argv[1:], Path(sys.argv[0]).name)
                if argv is None else expand_command(list(argv), ''))
    except CopsError as exc:
        parser().error(str(exc))
    # Agents pair this separate program with `cops 170` and carry the prefix over. Run only this name.
    if argv[:1] == ['mail-work']:
        import shutil
        if program := shutil.which('mail-work'):
            os.execv(program, argv)
    # Keep isolated reads independent of other commands in their group.
    if argv[:1] == ['symbol'] or argv[:2] == ['--json', 'symbol']:
        from cops_symbol import add_symbol
        p = CliParser(prog='cops')
        output_flags(p)
        add_symbol(p.add_subparsers(dest='command', required=True))
        return execute(p.parse_args(argv))
    command = argv[1:3] if argv[:1] == ['--json'] else argv[:2]
    # Pass pytest options, plugin arguments and separators literally.
    if argv[:1] == ['pytest'] or argv[:2] == ['--json', 'pytest']:
        from cops_pytest import run
        json_mode = argv[0] == '--json'
        return run(argv[2 if json_mode else 1:], json_mode)
    first = argv[1:2] if argv[:1] == ['--json'] else argv[:1]
    p = parser(*command)
    # On 3.11 even the root parser looks for ambiguous options in the child's
    # literal argv. A global --save can also precede the named command.
    if first in (['verify'], ['batch']) or (first and first[0].startswith('--save') and 'verify' in argv):
        p.allow_abbrev = False
    if first:
        reject_unknown(p, first[0])
    if command_index(p, argv):
        return 0
    args, extra = p.parse_known_args(argv)
    if command == ['text', 'section'] and source_candidates is not None:
        args.source_candidates = source_candidates
    if args.command == 'ssh':
        if '--' in argv:
            split = argv.index('--')
            args = p.parse_args(argv[:split])
            args.ssh_argv = argv[split + 1:]
        else:
            if extra:
                p.error('put the remote command after --, or use --script FILE')
            args.ssh_argv = []
    elif extra:
        p.error('unrecognized arguments: ' + ' '.join(extra))
    if args.command == 'discussion' and getattr(args, 'last', None) and args.last > 100:
        p.error('--last must be at most 100; use --since with --limit for pagination')
    return execute(args)


def execute(args):
    global OP_DEADLINE
    previous = OP_DEADLINE
    if hasattr(args, 'timeout') and args.handler.__name__ != 'job_watch':
        OP_DEADLINE = time.monotonic() + args.timeout
        if getattr(args, 'command', '') == 'repo':
            native = os.environ.pop('_COPS_NATIVE_REPO_DEADLINE_MS', '')
            if native.isascii() and native.isdecimal() and len(native) <= 20:
                OP_DEADLINE = min(OP_DEADLINE, int(native) / 1000)
    try:
        if hasattr(args, 'save_gz'):
            if hasattr(args, 'save'):
                raise CopsError('choose --save or --save-gz')
            args.save = args.save_gz
        if getattr(args, 'host', None) is not None and not args.host.strip():
            raise CopsError('SSH host must not be empty')
        if getattr(args, 'host', None) and args.command != 'ssh':
            from cops_remote import remote_dispatch
            return remote_dispatch(args)
        return args.handler(args)
    except BrokenPipeError:
        return close_pipe()
    except subprocess.TimeoutExpired as exc:
        print(f'cops: {exc}', file=sys.stderr)
        return 124
    except (CopsError, OSError, ValueError) as exc:
        print(f'cops: {exc}', file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
    finally:
        OP_DEADLINE = previous


def cli():
    global CAPTURED_VIEW
    native_argv0 = os.environ.pop('_COPS_NATIVE_ARGV0', None)
    if native_argv0 is None:
        os.environ.pop('_COPS_NATIVE_JOB_RESUME', None)
        os.environ.pop('_COPS_NATIVE_REPO_DEADLINE_MS', None)
    else:
        sys.argv[0] = native_argv0
    # The previous build may still be handing off an issue during an atomic upgrade.
    command = None
    if (len(sys.argv) in (6, 7) and sys.argv[1] == '--_captured-issue'
            and sys.argv[2] in ('body', 'title', 'state', 'labels', 'assignees', 'dates')
            and sys.argv[3] in ('text', 'json') and sys.argv[4] in ('ok', 'error')):
        field, mode, outcome, number, *repo = sys.argv[2:]
        fields = 'createdAt,updatedAt,closedAt' if field == 'dates' else field
        command = ['gh', 'issue', 'view', number] + (['-R', *repo] if repo else []) + ['--json', fields]
        sys.argv[1:] = ['issue', field, number]
        if repo:
            sys.argv.append('--repo=' + repo[0])
        if mode == 'json':
            sys.argv.append('--json')
    # Pass the original gh command alongside the COPS arguments. run() checks
    # that the Python handler asks for that exact request before consuming it.
    elif (len(sys.argv) > 7 and sys.argv[1] == '--_captured-gh'
          and (sys.argv[2] in ('ok', 'error') or re.fullmatch(r'checks[018]:[0-9]{1,20}', sys.argv[2]))
          and sys.argv[3].isdecimal() and len(sys.argv[3]) <= 2 and sys.argv[4] == 'gh'):
        outcome, count = sys.argv[2], int(sys.argv[3])
        command, sys.argv[1:] = sys.argv[4:4 + count], sys.argv[4 + count:]
        if (count < 3 or len(sys.argv) < 2 or len(sys.argv[1]) > 3 or not sys.argv[1].isdecimal()
                or int(sys.argv[1]) % 500 not in (12, 14, 15, 16, 17, *range(60, 100), 150, 151)):
            sys.exit('cops: invalid GitHub response handoff')
    elif (len(sys.argv) > 7 and sys.argv[1] == '--_captured-service'
          and re.fullmatch(r'-?[0-9]{1,3}:[0-9]{1,20}', sys.argv[2])
          and sys.argv[3].isdecimal() and len(sys.argv[3]) <= 2):
        outcome, count = sys.argv[2], int(sys.argv[3])
        command, sys.argv[1:] = sys.argv[4:4 + count], sys.argv[4 + count:]
        if (count < 3 or len(sys.argv) < 2 or len(sys.argv[1]) > 3 or not sys.argv[1].isdecimal()
                or int(sys.argv[1]) % 500 not in range(140, 147)
                or command[0] != ('journalctl' if int(sys.argv[1]) % 500 == 145 else 'systemctl')):
            sys.exit('cops: invalid service response handoff')
    if command:
        data = sys.stdin.buffer.read()
        resume = os.environ.pop('_COPS_NATIVE_RUN_RESUME', None)
        if resume and command[:2] == ['gh', 'run'] and int(sys.argv[1]) % 500 in (85, 86):
            deadline, size = resume.split(':')
            data, previous = data[:int(size)], data[int(size):]
            resume = float(deadline), json.loads(previous) if previous else None
        else:
            resume = None
        if ':' in outcome:
            status, size = map(int, outcome.removeprefix('checks').split(':'))
            if size > len(data) or (outcome.startswith('checks') and int(sys.argv[1]) % 500 not in (14, 95)):
                sys.exit('cops: invalid captured response handoff')
            CAPTURED_VIEW = subprocess.CompletedProcess(command, status, data[:size], data[size:])
        else:
            failed = outcome == 'error'
            CAPTURED_VIEW = subprocess.CompletedProcess(command, int(failed), b'' if failed else data, data if failed else b'')
        CAPTURED_VIEW.watch_resume = resume
    candidates = None
    fd = os.environ.pop('_COPS_NATIVE_SOURCE_FD', None)
    if native_argv0 and fd:
        with os.fdopen(int(fd), 'rb') as stream:
            candidates = stream.read()
    sys.exit(main(source_candidates=candidates))


if __name__ == '__main__':
    cli()
