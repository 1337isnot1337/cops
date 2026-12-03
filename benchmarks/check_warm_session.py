"""Check conversation continuity and per-turn provider usage with no provider account."""

from http.server import HTTPServer
import os
from pathlib import Path
import tempfile
from threading import Thread
from unittest.mock import patch

from check_agent_isolation import MODEL, Provider
from warm_session import session


def main():
    with tempfile.TemporaryDirectory() as tmp, HTTPServer(('127.0.0.1', 0), Provider) as server:
        root = Path(tmp)
        profile = root / 'profile'
        profile.mkdir()
        server.requests = []
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        settings = [
            'model_provider="fixture"',
            'model_providers.fixture.name="Fixture"',
            f'model_providers.fixture.base_url="http://127.0.0.1:{server.server_port}/v1"',
            'model_providers.fixture.wire_api="responses"',
            'model_providers.fixture.requires_openai_auth=false',
            'model_providers.fixture.supports_websockets=false',
            'model_providers.fixture.stream_max_retries=0',
        ]
        options = [word for value in settings for word in ('-c', value)]
        try:
            for arm in ('control', 'treatment'):
                server.requests.clear()
                private = root / arm
                work = private / 'work'
                work.mkdir(parents=True)
                (work / 'datum').write_text('fixture-ok\n')
                with patch.dict(os.environ, CODEX_HOME=str(profile)):
                    with session(arm, work, private, MODEL, 'low', options) as (active, _):
                        first, _ = active.turn('First practice, read datum.', 25)
                        second, _ = active.turn('Second task follows in the same thread.', 25)
                if len(server.requests) != 3 or any(
                    m['inputTokens'] != 369 or m['cachedInputTokens'] != 69 or m['outputTokens'] != 39
                    for m in (first, second)
                ):
                    raise ValueError(f'{arm}: turn token subtraction failed')
                if (
                    first['successful_shell_calls'] != 1
                    or first['dispatches'] != int(arm == 'treatment')
                    or second['dispatches'] != 0
                ):
                    raise ValueError(f'{arm}: dispatch or tool count failed')
                if not all(
                    text in server.requests[-1]
                    for text in (b'First practice, read datum.', b'Second task follows')
                ):
                    raise ValueError(f'{arm}: practice missing from scored request')
                print(arm, 'passed same-thread history, dispatch and independent turn-usage checks')
        finally:
            server.shutdown()


if __name__ == '__main__':
    main()
