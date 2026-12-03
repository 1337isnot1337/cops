"""Count command and stdout tokens for native 175 against synthetic reservation receipts."""
from http.server import HTTPServer
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
from threading import Thread

import tiktoken

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tests'))
from test_native_mail import Fixture


def measure(server, paths, conflict=False):
    receipt = {'granted': [{'id': i, 'path_pattern': path} for i, path in enumerate(paths, 201)],
               'conflicts': []}
    if conflict:
        receipt['granted'].pop()
        receipt['conflicts'].append({'path': paths[-1], 'holder': 'OtherAgent'})
    env = dict(os.environ, COPS_MAIL_URL=f'http://127.0.0.1:{server.server_port}/mcp',
               COPS_MAIL_PROJECT='/example', COPS_MAIL_AGENT='Agent', COPS_MAIL_TOKEN='')
    enc = tiktoken.get_encoding('o200k_base')
    result = {}
    for name, flags in [('ordinary', []), ('ids_only', ['-i'])]:
        args = ['175', *flags, *paths, '--reason', 'edit']
        server.calls, server.replies = [], [receipt]
        run = subprocess.run([ROOT / 'build/cops', *args], env=env, capture_output=True, timeout=8)
        if len(server.calls) != 1 or run.returncode != int(conflict) or server.replies:
            raise RuntimeError('unexpected mutation count or exit status on loopback fixture')
        tokens = [len(enc.encode_ordinary(text)) for text in
                  (shlex.join(args), run.stdout.decode(), run.stderr.decode())]
        result[name] = dict(zip(('command', 'stdout', 'stderr'), tokens), total=sum(tokens))
    return result


if __name__ == '__main__':
    with HTTPServer(('127.0.0.1', 0), Fixture) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            paths = ['src/parser.c', 'tests/test_parser.py', 'benchmarks/parser_cases.json']
            cases = {'short_path': measure(server, ['x']), 'single': measure(server, paths[:1]),
                     'multiple': measure(server, paths), 'conflict': measure(server, paths, True)}
        finally:
            server.shutdown()
            thread.join()
    print(json.dumps({'encoding': 'o200k_base', 'cases': cases}, indent=2))
