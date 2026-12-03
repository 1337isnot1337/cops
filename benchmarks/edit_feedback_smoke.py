"""Exercise real Codex's first-class apply_patch with an offline local model response."""

import argparse
import gzip
import json
import os
from pathlib import Path
import shutil
import tempfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from unittest.mock import patch
from edit_feedback_trial import assets, ctx_for
from warm_session import session


class Model(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        raw = self.rfile.read(int(self.headers['Content-Length']))
        if self.headers.get('Content-Encoding') == 'gzip':
            raw = gzip.decompress(raw)
        requests = self.server.requests
        requests.append(json.loads(raw))
        n = len(requests)
        if n == 1 and getattr(self.server, 'probe_command', None):
            call = 'stage-command-' + str(self.server.stage)
            args = json.dumps({'cmd': self.server.probe_command})
            if any(
                x.get('type') == 'additional_tools'
                for x in requests[-1].get('input', [])
            ):
                item = dict(
                    type='custom_tool_call',
                    id=call,
                    call_id=call,
                    namespace='functions',
                    name='exec',
                    input='text(await tools.exec_command(' + args + '))',
                )
            else:
                item = dict(
                    type='function_call',
                    id=call,
                    call_id=call,
                    name='exec_command',
                    arguments=args,
                )
        elif n == 1:
            item = dict(
                type='custom_tool_call',
                id='patch1',
                call_id='c1',
                name='apply_patch',
                input='*** Begin Patch\n*** Update File: src/click/core.py\n@@\n from __future__ import annotations\n+# offline transport smoke\n*** End Patch',
            )
        else:
            item = dict(
                type='message',
                id='m2',
                role='assistant',
                status='completed',
                content=[dict(type='output_text', text='done', annotations=[])],
            )
        response = dict(
            id='res' + str(n),
            object='response',
            status='in_progress',
            model='gpt-6.2-sol',
            output=[],
        )
        ev = [
            dict(type='response.created', response=response.copy()),
            dict(type='response.output_item.added', output_index=0, item=item),
            dict(type='response.output_item.done', output_index=0, item=item),
        ]
        response.update(
            status='completed',
            output=[item],
            usage=dict(input_tokens=100, output_tokens=8, total_tokens=108),
        )
        ev.append(dict(type='response.completed', response=response))
        data = ''.join(
            'event: ' + v['type'] + '\ndata: ' + json.dumps(v) + '\n\n' for v in ev
        ).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('fixture', 'fixed', 'hook', 'out'):
        p.add_argument('--' + name, type=Path, required=True)
    p.add_argument("--identical-manifest", action="store_true")
    args = p.parse_args()
    args.out.mkdir(mode=0o700, parents=True)
    assets(args.out, args.fixture, args.hook)
    if args.identical_manifest:
        shared = (
            (args.out / "assets/hook.toml")
            .read_text()
            .removeprefix("[features]\nhooks=true\n")
        )
        for n in ("plain", "hook"):
            (args.out / "assets" / (n + ".toml")).write_text(shared)
    with (
        tempfile.TemporaryDirectory() as td,
        HTTPServer(('127.0.0.1', 0), Model) as srv,
    ):
        td = Path(td)
        profile = td / 'empty-profile'
        profile.mkdir()
        settings = [
            'model_provider="fixture"',
            'model_providers.fixture.name="Fixture"',
            f'model_providers.fixture.base_url="http://127.0.0.1:{srv.server_port}/v1"',
            'model_providers.fixture.wire_api="responses"',
            'model_providers.fixture.requires_openai_auth=false',
            'model_providers.fixture.supports_websockets=false',
            'model_providers.fixture.stream_max_retries=0',
        ]
        options = [k for x in settings for k in ('-c', x)]
        worker = Thread(target=srv.serve_forever, daemon=True)
        worker.start()
        try:
            for name, group, src, status in [
                ('control', 'plain', args.fixed, None),
                ('failure', 'hook', args.fixture, 1),
                ('success', 'hook', args.fixed, 0),
            ]:
                private = args.out / name
                private.mkdir()
                work = private / 'work'
                shutil.copytree(src, work)
                ctx = ctx_for(args.out, private, group)
                if args.identical_manifest:
                    ctx["edit_feedback"]["startup_hooks"] = group == "hook"
                srv.requests = []
                with patch.dict(os.environ, CODEX_HOME=str(profile)):
                    with session(
                        'control',
                        work,
                        private,
                        'gpt-6.2-sol',
                        'low',
                        options,
                        context=ctx,
                    ) as (agent, _):
                        result, _ = agent.turn('Offline editor smoke.', 35)
                msgs = [json.dumps(x.get('input', [])) for x in srv.requests]
                receipts = [
                    json.loads(f.read_text()) for f in ctx['receipts'].iterdir()
                ]
                cmd = [x for x in receipts if x['kind'] == 'targeted_command']
                expectation = 'atomic-check ok' if status == 0 else 'atomic-check 1'
                present = any(expectation in m for m in msgs[1:])
                summary = dict(
                    requests=len(msgs),
                    status=result['status'],
                    first_input_has_receipt=expectation in msgs[0],
                    second_input_has_receipt=present,
                    targeted_commands=len(cmd),
                    exit_codes=[x['status'] for x in cmd],
                    sources=[x['origin'] for x in cmd],
                    file_changed='# offline transport smoke'
                    in (work / 'src/click/core.py').read_text(),
                )
                (private / 'check.json').write_text(
                    json.dumps(summary, indent=2) + '\n'
                )
                print(name, summary, flush=True)
                if (
                    len(msgs) != 2
                    or not summary['file_changed']
                    or summary['first_input_has_receipt']
                    or present != (status is not None)
                    or summary['exit_codes'] != ([status] if status is not None else [])
                ):
                    raise RuntimeError('ordinary apply_patch continuation failed proof')
        finally:
            srv.shutdown()
            worker.join()


if __name__ == '__main__':
    main()
