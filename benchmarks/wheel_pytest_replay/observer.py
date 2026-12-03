"""Record selection and outcomes without changing pytest's terminal hooks."""
import hashlib
import json
import os
from pathlib import Path
import time


def pytest_sessionstart(session):
    session._replay_start = time.monotonic()


def pytest_sessionfinish(session, exitstatus):
    nodes = sorted(item.nodeid for item in session.items)
    data = dict(selection_sha256=hashlib.sha256(json.dumps(nodes).encode()).hexdigest(),
                status=int(exitstatus), total=session.testscollected, failed=session.testsfailed,
                compact=bool(getattr(session.config, '_cops_agent_compact', False)),
                seconds=time.monotonic() - session._replay_start)
    Path('/tmp/.run-receipts', str(os.getpid())).write_text(json.dumps(data))
