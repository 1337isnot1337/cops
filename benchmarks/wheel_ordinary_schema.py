"""Compare the first provider-facing request of two genuine, offline Codex clients."""

import argparse
import hashlib
from http.server import HTTPServer
import json
import os
from pathlib import Path
import shutil
import tempfile
from threading import Thread
from unittest.mock import patch

from agents import save_json
from edit_feedback_smoke import Model
from warm_session import session
from wheel_ordinary import installed_context
from wheel_tuple_trial import SPEC, reveal


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for k in ('root', 'fixture', 'out'):
        p.add_argument('--' + k, type=Path, required=True)
    a = p.parse_args()
    a.out.mkdir(parents=True)
    inputs = {}
    with tempfile.TemporaryDirectory() as t:
        profile = Path(t) / 'empty'
        profile.mkdir()
        with patch.dict(os.environ, CODEX_HOME=str(profile)):
            for g in ('shell', 'cops'):
                private = a.out / g
                private.mkdir()
                work = private / 'work'
                shutil.copytree(a.fixture, work)
                reveal(work, 1)
                ctx = installed_context(private, a.root / 'runtime' / g, True)
                with HTTPServer(('127.0.0.1', 0), Model) as server:
                    server.stage = 1
                    server.requests = []
                    server.probe_command = 'true'
                    settings = [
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
                            [s for v in settings for s in ('-c', v)],
                            context=ctx,
                        ) as (agent, _):
                            result, _ = agent.turn((SPEC / '1.txt').read_text().strip(), 25)
                            assert result['status'] == 'completed' and len(server.requests) == 2
                    finally:
                        server.shutdown()
                        thread.join()
                    items = [{k: v for k, v in i.items() if k != 'id'} for i in server.requests[0]['input']]
                    tools = next(item['tools'] for item in items if item['type'] == 'additional_tools')
                    inputs[g] = {'tools': tools, 'input': items}
    if inputs['shell'] != inputs['cops']:
        raise ValueError('initial model-facing inputs differ')
    save_json(
        a.out / 'summary.json',
        dict(
            equal={k: True for k in inputs['shell']},
            hashes={
                k: hashlib.sha256(json.dumps(v, sort_keys=True).encode()).hexdigest()
                for k, v in inputs['shell'].items()
            },
        ),
    )


if __name__ == '__main__':
    main()
