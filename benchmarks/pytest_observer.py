"""Measure completed pytest sessions without registering a terminal reporter."""
import json
import os
from pathlib import Path
import time

RECEIPTS = Path('/tmp/.run-receipts')


def pytest_sessionfinish(session, exitstatus):
    config = session.config
    result = dict(status=int(exitstatus), collected=int(session.testscollected),
                  failed=int(session.testsfailed),
                  plugin_loaded=config.pluginmanager.hasplugin('cops_pytest_agent'))

    def save():
        # The reporter can still restore the full log after this hook returns.
        result['compact'] = bool(getattr(config, '_cops_agent_compacted', False))
        file = RECEIPTS / f'{os.getpid()}-{time.time_ns()}'
        file.write_text(json.dumps(result))

    config.add_cleanup(save)
