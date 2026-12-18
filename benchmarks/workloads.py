"""Pair two built checkouts on Linux. No external services or user data."""
import argparse
from contextlib import chdir
import gzip
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import re
from statistics import median
import sys
import tempfile
import threading
import subprocess


class Mail(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        size = int(self.headers['Content-Length'])
        request = json.loads(self.rfile.read(size))
        params = request['params']
        action = params.get('name', request['method'])
        case = self.server.case
        if action == 'resources/read':
            message = dict(id=17, project_id=7, subject='build', body_md='ready', topic='build',
                           to=['project:example'], **{'from': 'tester'})
            result = {'contents': [dict(uri=params['uri'], text=json.dumps(message))]}
        else:
            if action == 'mark_message_read':
                value = dict(message_id=17, read=True)
            elif action == 'fetch_inbox':
                args = params['arguments']
                assert not args['mark_read']
                value = self.server.rows[:args['limit']]
                if args.get('topic'):
                    value = [row for row in value if row['topic'] == args['topic']]
                if not args['include_bodies']:
                    value = [{k: v for k, v in row.items() if k != 'body_md'} for row in value]
            else:
                raise ValueError(action)
            result = dict(content=[dict(type='text', text=json.dumps(value))])
        data = json.dumps(dict(jsonrpc='2.0', id=request['id'], result=result)).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        if case == 'gzip_peek' and 'gzip' in self.headers.get('Accept-Encoding', ''):
            data = gzip.compress(data, compresslevel=1)
            self.send_header('Content-Encoding', 'gzip')
        self.server.transfers.append(size + len(data))
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def invoke(argv, server, env):
    server.transfers.clear()
    proc = subprocess.run(['./measure', *argv], capture_output=True, env=env, timeout=60)
    error, sep, receipt = proc.stderr.rpartition(b'\nCOPS-MEASURE ')
    if proc.returncode or error or not proc.stdout or not sep:
        raise RuntimeError((argv, proc.returncode, proc.stderr[:300]))
    wall, cpu, rss = map(int, receipt.split())
    output = proc.stdout
    stored = 0
    if argv[-4:-1] == ['53', '-p', 'cat']:
        shown, name = output.rstrip(b'\n').rsplit(b'\n', 1)
        log = Path(os.fsdecode(name))
        if log.parent != Path.cwd() / 'cops/output' or not log.name.endswith('.log.gz'):
            raise ValueError('missing preview log')
        with gzip.open(log, 'rb') as saved, open(argv[-1], 'rb') as source:
            if hashlib.file_digest(saved, 'sha256').digest() != hashlib.file_digest(source, 'sha256').digest():
                raise ValueError('preview lost bytes')
        stored, output = log.stat().st_size, shown
        log.unlink()
    if argv[-1] in ('whole.log', 'last-huge.log', 'recovery.log'):
        preview, separator, name = output.rpartition(b'\nFull text: ')
        path = Path(os.fsdecode(name.rstrip(b'\n')))
        if not separator or path.parent != Path.cwd() / 'cops/output':
            raise ValueError('expected an output artifact')
        stored = path.stat().st_size
        compressed = env.get('COPS_TEXT_GZIP') == '1'
        if path.name.endswith('.gz') != compressed:
            raise ValueError('unexpected recovery format')
        with (gzip.open(path, 'rb') if compressed else path.open('rb')) as f:
            if argv[-1] == 'recovery.log':
                # The recovery command changes the available preview length.
                head, sep, footer = preview.rpartition(b'\n[Rendered output: ')
                offset = re.search(rb'tail -c\+([0-9]{5})', footer)
                if not sep or not offset or int(offset[1]) != len(head) + 1 or f.read(len(head)) != head:
                    raise ValueError('misaligned recovery')
                digest = hashlib.sha256(head)
                for block in iter(lambda: f.read(65536), b''):
                    digest.update(block)
                output = digest.digest()
                if output != hashlib.sha256(Path(argv[-1]).read_bytes().removesuffix(b'\n')).digest():
                    raise ValueError('incomplete recovery')
            else:
                output = preview + hashlib.file_digest(f, 'sha256').digest()
        path.unlink()
    if '--save' in argv or '--save-gz' in argv:
        compressed = '--save-gz' in argv
        path = Path(argv[-1])
        stored = path.stat().st_size
        with (gzip.open(path, 'rb') if compressed else path.open('rb')) as f:
            output += hashlib.file_digest(f, 'sha256').digest()
        path.unlink()
    return output, dict(wall_ms=wall / 1000, cpu_ms=cpu / 1000, rss_kib=rss, artifact_bytes=stored,
                        body_bytes=sum(server.transfers), requests=len(server.transfers))


def cases():
    # A build log, a long JSONL record and a dozen notes. Keep the final page small.
    with open('run.log', 'wb') as f:
        block = b'worker 03: completed check in 22ms\n' * 65536
        for _ in range(48):
            f.write(block)
        f.write(b'final row')
    with open('whole.log', 'wb') as f:
        for _ in range(6):
            f.write(block)
    with open('events.jsonl', 'wb') as f:
        f.write(b'{"id":1,"blob":"')
        for _ in range(12):
            f.write(b'a' * 1048576)
        f.write(b'"}\n{"id":2}\n')
    folder = Path('cops/context')
    folder.mkdir(parents=True)
    for n in range(12):
        (folder / f'ops{n}.md').write_text('Check the build log.\n\nOther text.\n' * 32, encoding='utf-8')
    yield 'tail', False, '11 -t5 run.log'
    yield 'tail_window', False, '114 -b run.log:-5'
    yield 'counted_tail', False, '511 -t5 run.log'
    yield 'late_lines', False, '114 -b run.log:3145725-3145728'
    yield 'late_context', False, '19 run.log:3145725'
    yield 'jsonl', False, '116 -tn2 events.jsonl id'
    yield 'small', False, '11 run.log 1 3'
    yield 'whole', False, '11 whole.log'
    yield 'notes', True, '4 -n2 build log'
    yield 'topic', True, '4 -t ops6 -n2 build'
    yield 'native_tail', True, '11 -t5 run.log'
    yield 'plain_peek', True, '170 20'
    yield 'gzip_peek', True, '170 -b 20'
    yield 'reread', True, '671 17'


def scale_cases(env):
    """Larger searches, line reads and Git operations, including portable fallbacks."""
    for key in list(env):
        if key.startswith('GIT_'):
            env.pop(key)
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1')

    def git(*options, data=None):
        return subprocess.run(['git', *options], input=data, env=env, check=True,
                              stdout=subprocess.PIPE).stdout

    block = b'x' * (12 * 1024 * 1024)
    Path('middle.log').write_bytes(b'first\n' + block + b'\nlast\n')
    Path('last-huge.log').write_bytes(b'first\n' + block + b'\n')
    yield 'first_line', False, '11 middle.log 1'
    yield 'skip_long_line', False, '11 middle.log 3'
    yield 'preview_long_line', False, '114 -p1 middle.log:1-3'
    yield 'tail_long_line', False, '11 -t1 last-huge.log'

    Path('dense.log').write_bytes(b'INFO request completed in 22ms\n' * 262144)
    yield 'dense_count', False, '510 -n0 request dense.log'
    yield 'dense_context_count', False, '510 -C1 -n0 request dense.log'
    # A single minified record with many matches on the same line.
    Path('events.json').write_bytes(b'[' + b'{"state":"ok"},' * 200000 + b'{}]\n')
    yield 'wide_count', False, '510 -n0 state events.json'
    Path('warn.log').write_bytes(b'WARN retry\n' * 34000)
    yield 'save_matches', True, '510 -cn3 WARN warn.log --save matches.json'
    yield 'compress_matches', True, '510 -cn3 WARN warn.log --save-gz results'

    git('init', '-q', '-b', 'main', 'review')
    for n in range(64):
        path = Path('review', f'group{n % 4}', f'module_{n}.py')
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(b'def lookup():\n    return 42\n')
    yield 'new_files', False, '51 -un64 review'

    # Populate only the index, without writing 120,000 source files.
    git('init', '-q', '-b', 'main')
    oid = git('hash-object', '-w', '--stdin', data=b'def lookup():\n    return 42\n').strip()
    prefix = b'100644 ' + oid + b'\t'
    paths = [f'lib/package{i // 1000}/mod_{i:06d}.py' for i in range(120000)]
    paths.extend(('src/acme/lookup.py', 'tests/test_lookup.py', 'docs/lookup.rst'))
    git('update-index', '-z', '--index-info',
        data=b''.join(prefix + path.encode() + b'\0' for path in sorted(paths)))
    yield 'large_index', False, '552 -c18000 -n10 Extend acme.lookup with regression tests'


def stress_cases():
    """Large synthetic logs for checking time and resident memory at scale."""
    with open('requests.log', 'wb') as f:
        block = b'INFO request completed in 22ms\n' * 65536
        for _ in range(32):
            f.write(block)
    yield 'dense_2m', False, '510 -n0 request requests.log'
    yield 'dense_2m_context', False, '510 -C1 -n0 request requests.log'
    Path('warn.log').write_bytes(b'WARN retry\n' * 1048576)
    yield 'save_1m', True, '510 -cn3 WARN warn.log --save matches.json'
    with open('retries.log', 'wb') as f:
        for i in range(100000):
            f.write(f'WARN request {i} stalled, will retry after {1 << (i % 5)} seconds\n'.encode())
    yield 'compress_100k', True, '510 -cn3 WARN retries.log --save-gz results'


def portable_saves():
    """Both checkouts must support --save-gz for this direct Python comparison."""
    Path('warn.log').write_bytes(b'WARN retry\n' * 1048576)
    yield 'portable_million', False, '510 -cn3 WARN warn.log --save matches.json'
    Path('sample.log').write_bytes(b'WARN retry\ninfo\n' * 100000)
    yield 'portable_regex', False, '510 -cn3 ^WARN sample.log --save-gz results'


def tail_saves():
    """Compare the same counted tail and complete exported result in both versions."""
    with open('warnings.log', 'wb') as log:
        for i in range(131072):
            log.write(f'WARN request {i} will retry after {1 << (i % 5)} seconds\n'.encode())
    for native in (True, False):
        for option in ('--save', '--save-gz'):
            yield 'tail_' + option[2:], native, f'510 -tcn5 -s3 WARN warnings.log {option} results'


def range_counts():
    """Dense and sparse directory searches plus mixed absolute and tail spans."""
    logs = Path('logs')
    logs.mkdir()
    for i in range(8):
        (logs / f'{i}.txt').write_bytes(b'WARN retrying request\n' * 32768 + b'ready\n')
    # A directory scan can encounter matches before the first NUL.
    (logs / 'late.bin').write_bytes(b'WARN retry\n' + b'other\n' * 16384 + b'\0WARN\n')
    for native in (False, True):
        yield 'directory_dense', native, '510 -C1 -n0 ^WARN logs'
        yield 'directory_sparse', native, '510 -n0 ^ready logs'
    with open('worker.log', 'wb') as f:
        f.write(b'begin\nsecond\n')
        block = b'INFO worker is running\n' * 32768
        for _ in range(128):
            f.write(block)
        f.write(b'end')
    yield 'mixed_bare', False, '114 -b worker.log:1-2,-3'
    yield 'mixed_numbered', False, '614 worker.log:1-2,-3'


def render_cases():
    """Recover actual source, varying errors and a repetitive build log in both implementations."""
    path = Path('recovery.log')
    for name in ('source', 'warnings', 'repeated'):
        if name == 'source':
            path.write_bytes((Path(__file__).resolve().parents[1] / 'src/cops_brief.py').read_bytes())
        elif name == 'warnings':
            with path.open('wb') as stream:
                for i in range(100000):
                    stream.write(f'WARN request {i} stalled, will retry after {1 << (i % 5)} seconds\n'.encode())
        else:
            path.write_bytes(b'worker 03: completed check in 22ms\n' * 393216)
        for native in (False, True):
            yield name + ('_native' if native else '_python'), native, '11 recovery.log'


def json_previews():
    """Small projections from large command results, in both output formats."""
    with open('commands.jsonl', 'wb') as f:
        payload = b'compile ok: ' + b'xy' * 262144
        for i in range(258):
            f.write(b'{"id":%d,"item":{"output":"' % i + payload + b'"}}\n')
    for native in (False, True):
        engine = 'native' if native else 'python'
        yield 'rows_' + engine, native, '116 -n256 --chars 12 commands.jsonl id item.output'
        yield 'rows_tail_' + engine, native, '616 -tn256 --chars 48 commands.jsonl id item.output'
        yield 'ids_' + engine, native, '116 -n256 commands.jsonl id'


def quoted_previews():
    """Compare projected build output, a late escape and an unquoted control."""
    for name, line in (('multiline', 'building target: src/cli.py\n'), ('late', 'x'), ('plain', 'x')):
        payload = line * (524288 // len(line)) + ('\n' if name == 'late' else '')
        with open('log.jsonl', 'w', encoding='utf-8') as f:
            record = json.dumps({'output': payload}) + '\n'
            for _ in range(64):
                f.write(record)
        yield name, False, '116 -n64 --chars 48 log.jsonl output'
        yield name + '_json', False, '616 -n64 --chars 48 log.jsonl output'


def stream_previews():
    """Check the ends of a repeated build log, a wide record and a short control."""
    for name, chunk, copies in [('dense', b'worker 03: completed check in 22ms\n' * 16384, 64),
                                ('wide', b'x' * 262144, 64), ('small', b'ok\n' * 7, 1)]:
        with open('build.log', 'wb') as raw, gzip.open('build.log.gz', 'wb', compresslevel=1) as gz:
            for _ in range(copies):
                raw.write(chunk)
                gz.write(chunk)
        yield name + '_file', False, '119 build.log'
        yield name + '_gzip', False, '119 build.log.gz'
        yield name + '_command', False, '53 -p cat build.log'


def bench(roots, rounds, server, *, scale=False, stress=False, portable=False, render=False, ranges=False,
          tail=False, previews=False, quoted=False, streams=False):
    env = dict(os.environ, XDG_CONFIG_HOME=os.getcwd(), XDG_STATE_HOME=os.getcwd(),
               COPS_MAIL_URL=f'http://127.0.0.1:{server.server_port}/mcp', COPS_MAIL_PROJECT='/example',
               COPS_MAIL_AGENT='bench', COPS_MAIL_TOKEN='', NO_COLOR='1')
    server.rows = [dict(id=i, project_id=7, topic='build' if i == 17 else 'other',
                        subject='build', body_md='test passed\n' * 400, ack_required=False,
                        kind='project', read_ts='2026-12-17T12:00:00.123456Z', **{'from': 'tester'})
                   for i in range(64, 0, -1)]
    server.transfers = []
    if streams:
        jobs = stream_previews()
    elif quoted:
        jobs = quoted_previews()
    elif previews:
        jobs = json_previews()
    elif tail:
        jobs = tail_saves()
    elif ranges:
        jobs = range_counts()
    elif render:
        jobs = render_cases()
    elif portable:
        jobs = portable_saves()
    elif stress:
        jobs = stress_cases()
    elif scale:
        jobs = scale_cases(env)
    else:
        jobs = cases()
    for name, native, command in jobs:
        server.case = name
        before = command if portable or tail else command.replace('--save-gz ', '--save ')
        runs = [[], []]
        expected = None
        for i in range(rounds + 1):
            for side in (i % 2, 1 - i % 2):
                root = roots[side]
                env['COPS_TEXT_GZIP'] = '1' if render and side else '0'
                prefix = [str(root / 'build/cops')] if native else [sys.executable, str(root / 'cops.py')]
                words = (command if side else before).split()
                output, record = invoke([*prefix, *words], server, env)
                if expected is None:
                    expected = output
                if output != expected:
                    raise ValueError(f'{name}: output mismatch')
                if i:
                    runs[side].append(record)
        def summary(samples):
            return {key: round(median(row[key] for row in samples), 3) for key in samples[0]}
        row = dict(case=name, native=native, command=command, rounds=rounds,
                   before=summary(runs[0]), after=summary(runs[1]))
        if before != command:
            row['before_command'] = before
        if render:
            row.update(before_mode='plain', after_mode='COPS_TEXT_GZIP=1', recovered_sha256=expected.hex())
        print(json.dumps(row), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('checkouts', nargs=2, type=Path, metavar='ROOT')
    parser.add_argument('--rounds', type=int, default=7)
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--scale', action='store_true', help='compare large lines, dense searches and Git workloads')
    group.add_argument('--stress', action='store_true', help='compare million-row logs (allow 1 GiB of memory)')
    group.add_argument('--portable', action='store_true', help='compare Python streaming saves (both need --save-gz)')
    group.add_argument('--render', action='store_true', help='compare plain and compressed recovery files')
    group.add_argument('--ranges', action='store_true', help='compare directory counts and mixed ranges')
    group.add_argument('--tail', action='store_true', help='compare counted tail pages with full exports')
    group.add_argument('--previews', action='store_true', help='compare bounded cells on large JSONL pages')
    group.add_argument('--quoted', action='store_true', help='compare quoted and plain Python log previews')
    group.add_argument('--streams', action='store_true', help='compare file, gzip and command previews')
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error('positive --rounds required')
    roots = [root.resolve() for root in args.checkouts]
    runner = Path(__file__).resolve().with_name('resource_run.c')
    with tempfile.TemporaryDirectory() as tmp, chdir(tmp), HTTPServer(('127.0.0.1', 0), Mail) as server:
        subprocess.run(['cc', '-std=c17', '-O2', runner, '-o', 'measure'], check=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            bench(roots, args.rounds, server, scale=args.scale, stress=args.stress,
                  portable=args.portable, render=args.render, ranges=args.ranges, tail=args.tail,
                  previews=args.previews, quoted=args.quoted, streams=args.streams)
        finally:
            server.shutdown()
            thread.join()
