"""Record selected pytest coverage and a source fingerprint without altering terminal reporting."""

from hashlib import sha256
import json
import os
from pathlib import Path
import time


def pytest_sessionstart(session):
    session._edit_measure_started = time.monotonic_ns()
    root = Path('/work/src')
    h = sha256()
    for p in sorted(root.rglob('*.py')):
        if p.is_file() and not p.is_symlink():
            h.update(
                str(p.relative_to(root)).encode()
                + b'\0'
                + sha256(p.read_bytes()).digest()
            )
    session._edit_source_digest = h.hexdigest()


def pytest_sessionfinish(session, exitstatus):
    end = time.monotonic_ns()
    target = 'test_atomic_if_changed.py'
    cases = sorted(
        item.nodeid.split('::', 1)[1]
        for item in session.items
        if Path(item.nodeid.split('::', 1)[0]).name == target and '::' in item.nodeid
    )
    tests = Path('/usr/local/lib/agent-check/tests')
    local = Path('/work/tests')
    origin = os.environ.get('CHECK_ORIGIN', 'ordinary-pytest')
    deployed = tests if origin in ('manual', 'hook') else local
    files = [deployed / target, deployed / 'conftest.py']
    source = (
        sha256(b''.join(sha256(f.read_bytes()).digest() for f in files)).hexdigest()
        if all(f.is_file() for f in files)
        else None
    )
    r = dict(
        kind='pytest',
        origin=origin,
        start=session._edit_measure_started,
        end=end,
        status=int(exitstatus),
        collected=int(session.testscollected),
        failed=int(session.testsfailed),
        targeted_cases=len(cases),
        targeted_cases_sha256=sha256(json.dumps(cases).encode()).hexdigest(),
        suite_sha256=source,
        code_sha256=session._edit_source_digest,
    )
    Path('/tmp/.run-receipts', f'pytest-{os.getpid()}-{end}').write_text(json.dumps(r))
