"""Measure completed pytest sessions without registering a terminal reporter."""
import json
import os
from pathlib import Path
import time


def pytest_sessionfinish(session, exitstatus):
    result = dict(status=int(exitstatus), collected=int(session.testscollected),
                  failed=int(session.testsfailed),
                  compact=bool(getattr(session.config, '_cops_agent_compact', False)),
                  plugin_loaded=session.config.pluginmanager.hasplugin('cops_pytest_agent'))
    file = Path('/tmp/.run-receipts') / f'{os.getpid()}-{time.time_ns()}'
    file.write_text(json.dumps(result))
