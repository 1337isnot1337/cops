"""Pair two built checkouts on Linux. No external services or user data."""
import argparse
from contextlib import chdir
import gzip
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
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
    if argv[-1] == 'whole.log':
        preview, separator, name = output.rpartition(b'\nFull text: ')
        path = Path(os.fsdecode(name.rstrip(b'\n')))
        if not separator or path.parent != Path.cwd() / 'cops/output':
            raise ValueError('expected an output artifact')
        stored = path.stat().st_size
        with path.open('rb') as f:
            output = preview + hashlib.file_digest(f, 'sha256').digest()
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


def bench(roots, rounds, server):
    env = dict(os.environ, XDG_CONFIG_HOME=os.getcwd(), XDG_STATE_HOME=os.getcwd(),
               COPS_MAIL_URL=f'http://127.0.0.1:{server.server_port}/mcp', COPS_MAIL_PROJECT='/example',
               COPS_MAIL_AGENT='bench', COPS_MAIL_TOKEN='', NO_COLOR='1')
    server.rows = [dict(id=i, project_id=7, topic='build' if i == 17 else 'other',
                        subject='build', body_md='test passed\n' * 400, ack_required=False,
                        kind='project', read_ts='2026-12-17T12:00:00.123456Z', **{'from': 'tester'})
                   for i in range(64, 0, -1)]
    server.transfers = []
    for name, native, command in cases():
        server.case = name
        runs = [[], []]
        expected = None
        for i in range(rounds + 1):
            for side in (i % 2, 1 - i % 2):
                root = roots[side]
                prefix = [str(root / 'build/cops')] if native else [sys.executable, str(root / 'cops.py')]
                output, record = invoke([*prefix, *command.split()], server, env)
                if expected is None:
                    expected = output
                if output != expected:
                    raise ValueError(f'{name}: output mismatch')
                if i:
                    runs[side].append(record)
        def summary(samples):
            return {key: round(median(row[key] for row in samples), 3) for key in samples[0]}
        print(json.dumps(dict(case=name, native=native, command=command, rounds=rounds,
                              before=summary(runs[0]), after=summary(runs[1]))), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('checkouts', nargs=2, type=Path, metavar='ROOT')
    parser.add_argument('--rounds', type=int, default=7)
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
            bench(roots, args.rounds, server)
        finally:
            server.shutdown()
            thread.join()
