"""Exercise real shell-yield behavior through a local deterministic Responses server."""

import argparse
import gzip
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
from threading import Thread
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from agents import save_json
from warm_session import session
from wheel_ordinary import installed_context

COMMAND = 'PYTHONPATH=src python -m pytest tests/cli tests/test_wheelfile.py tests/test_release_stage1.py'


class Mock(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        blob = self.rfile.read(int(self.headers['Content-Length']))
        if self.headers.get('Content-Encoding') == 'gzip':
            blob = gzip.decompress(blob)
        req = json.loads(blob)
        calls = self.server.calls
        n = len(calls) + 1
        items = [
            x
            for x in req.get('input', [])
            if x.get('type') in ('function_call_output', 'custom_tool_call_output')
        ]
        output = items[-1]['output'] if items else ''
        if isinstance(output, list):
            output = '\n'.join(x.get('text', '') for x in output)
        match = re.search(r'"session_id"\s*:\s*(\d+)', output)
        if n == 1:
            tool = 'exec_command'
            args = dict(cmd=COMMAND, yield_time_ms=self.server.yield_ms)
        elif match and n <= 4:
            tool = 'write_stdin'
            args = dict(session_id=int(match[1]), chars='', yield_time_ms=10000)
        else:
            tool = None
        calls.append(tool or 'finish')
        (self.server.private / f'output-{n}.txt').write_text(output)
        if tool:
            item = dict(
                type='custom_tool_call',
                id=f'c{n}',
                call_id=f'c{n}',
                namespace='functions',
                name='exec',
                input=f'text(await tools.{tool}(' + json.dumps(args) + '))',
            )
        else:
            item = dict(
                type='message',
                id='m',
                role='assistant',
                status='completed',
                content=[dict(type='output_text', text='done', annotations=[])],
            )
        resp = dict(id=f'r{n}', object='response', model='gpt-6.2-sol', status='in_progress', output=[])
        stream = [
            dict(type='response.created', response=resp.copy()),
            dict(type='response.output_item.added', output_index=0, item=item),
            dict(type='response.output_item.done', output_index=0, item=item),
        ]
        resp.update(
            status='completed', output=[item], usage=dict(input_tokens=100, output_tokens=8, total_tokens=108)
        )
        stream.append(dict(type='response.completed', response=resp))
        body = ''.join('event: ' + v['type'] + '\ndata: ' + json.dumps(v) + '\n\n' for v in stream).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for k in ('root', 'fixture', 'out'):
        p.add_argument('--' + k, type=Path, required=True)
    a = p.parse_args()
    out = a.out.resolve()
    out.mkdir(parents=True)
    results = []
    with tempfile.TemporaryDirectory() as td:
        profile = Path(td) / 'empty'
        profile.mkdir()
        with patch.dict(os.environ, CODEX_HOME=str(profile)):
            for group, wait in [('shell', 1000), ('shell', 10000), ('cops', 10000), ('cops', 1000)]:
                private = out / f'{group}-{wait}'
                private.mkdir()
                work = private / 'work'
                shutil.copytree(a.fixture, work, symlinks=True)
                ctx = installed_context(private, a.root / 'runtime' / group, True)
                with HTTPServer(('127.0.0.1', 0), Mock) as server:
                    server.yield_ms = wait
                    server.private = private
                    server.calls = []
                    cfg = [
                        'model_provider="fixture"',
                        'model_providers.fixture.name="Fixture"',
                        f'model_providers.fixture.base_url="http://127.0.0.1:{server.server_port}/v1"',
                        'model_providers.fixture.wire_api="responses"',
                        'model_providers.fixture.requires_openai_auth=false',
                        'model_providers.fixture.supports_websockets=false',
                        'model_providers.fixture.stream_max_retries=0',
                    ]
                    thread = Thread(target=server.serve_forever, daemon=True)
                    thread.start()
                    try:
                        with session(
                            'control',
                            work,
                            private,
                            'gpt-6.2-sol',
                            'low',
                            [v for x in cfg for v in ('-c', x)],
                            context=ctx,
                        ) as (agent, _):
                            m, _ = agent.turn('Run the existing verification and report its result.', 60)
                    finally:
                        server.shutdown()
                        thread.join()
                    (ob,) = ctx['receipts'].iterdir()
                    rec = json.loads(ob.read_text())
                    assert (
                        m['status'] == 'completed'
                        and rec['total'] == 49
                        and rec['failed'] == 2
                        and rec['status'] == 1
                    )
                    completed_output = (private / f'output-{len(server.calls)}.txt').read_text()
                    assert '2 failed' in completed_output and '47 passed' in completed_output
                    results.append(
                        dict(
                            environment=group,
                            yield_time_ms=wait,
                            request_sequence=server.calls,
                            test_selection_sha256=rec['selection_sha256'],
                            collected=rec['total'],
                            failed=rec['failed'],
                            pytest_seconds=rec['seconds'],
                            exit=rec['status'],
                        )
                    )
    save_json(out / 'summary.json', dict(paid_calls=0, rows=results))


if __name__ == '__main__':
    main()
