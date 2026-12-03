"""Receipt-only pytest observer for completed model-invoked tests."""

import hashlib
import json
import os
from pathlib import Path
import time


def pytest_sessionstart(session):
    session._tuple_start = time.monotonic_ns()


def pytest_sessionfinish(session, exitstatus):
    end = time.monotonic_ns()
    cases = sorted(item.nodeid for item in session.items)
    result = dict(
        status=int(exitstatus),
        total=int(session.testscollected),
        failed=int(session.testsfailed),
        seconds=(end - session._tuple_start) / 1e9,
        selection_sha256=hashlib.sha256(json.dumps(cases).encode()).hexdigest(),
        stage_cases=[sum(f'test_release_stage{i}.py' in c for c in cases) for i in range(1, 4)],
        compact=bool(getattr(session.config, '_cops_agent_compact', False)),
    )
    Path('/tmp/.run-receipts', f'{os.getpid()}-{end}').write_text(json.dumps(result))
