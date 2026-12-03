"""Exercise normal pytest entry-point discovery in the exact benchmark namespace."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from unittest.mock import patch
from agent_adapter import shell_probe
from agents import save_json
from warm_workflows import file_sha
from wheel_ordinary import installed_context
from wheel_tuple_trial import reveal

IMPORTS = """python - <<'PYTHON'
import importlib.metadata as m, importlib.util, json, os, shutil, wheel
print(json.dumps(dict(wheel=wheel.__file__,version=wheel.__version__,
    eps=sorted(e.value for e in m.entry_points(group='pytest11') if e.name.startswith('cops')),
    installed=importlib.util.find_spec('cops_pytest_agent') is not None,
    tools=[shutil.which(x) for x in ('cops','26','502')],
    direct_plugins=os.getenv('PYTEST_PLUGINS'),optin=os.getenv('COPS_PYTEST'))))
PYTHON"""

CASES = [
    ('passing', 'python -m pytest tests/test_grade_probe.py::test_ok', 0),
    ('quiet', 'pytest -q tests/test_grade_probe.py::test_ok', 0),
    ('failure', 'python -m pytest tests/test_release_stage1.py', 1),
    ('skip', 'python -m pytest tests/test_grade_probe.py::test_skip', 0),
    ('explicit_skip_summary', 'python -m pytest -rs tests/test_grade_probe.py::test_skip', 0),
]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for k in ('root', 'fixture', 'original', 'out'):
        p.add_argument('--' + k, type=Path, required=True)
    a = p.parse_args()
    a.out.mkdir(parents=True)
    rows = {}
    original = file_sha(a.original / 'pyproject.toml')
    if original != file_sha(a.fixture / 'pyproject.toml'):
        raise ValueError('modified upstream pytest options')
    with tempfile.TemporaryDirectory() as td:
        profile = Path(td) / 'empty'
        profile.mkdir()
        with patch.dict(os.environ, CODEX_HOME=str(profile)):
            for g in ('shell', 'cops'):
                priv = a.out / g
                priv.mkdir()
                work = priv / 'work'
                shutil.copytree(a.fixture, work)
                reveal(work, 1)
                (work / 'tests/test_grade_probe.py').write_text(
                    "import pytest\ndef test_ok(): assert True\ndef test_skip(): pytest.skip('specific release skip reason')\n"
                )
                context = installed_context(priv, a.root / 'runtime' / g, True)

                def run(cmd):
                    argv, env = shell_probe('control', work, priv, cmd, context=context)
                    return subprocess.run(argv, env=env, capture_output=True, text=True, timeout=30)

                imp = run(IMPORTS)
                imp.check_returncode()
                vals = json.loads(imp.stdout)
                cops = g == 'cops'
                assert vals == dict(
                    wheel='/work/src/wheel/__init__.py',
                    version='0.45.1',
                    eps=['cops_pytest_optin'] if cops else [],
                    installed=cops,
                    tools=[None] * 3,
                    direct_plugins='_run_observer',
                    optin='1' if cops else None,
                )
                tested = {}
                for case, cmd, exitcode in CASES:
                    prev = set(context['receipts'].iterdir())
                    proc = run(cmd)
                    (receipt,) = set(context['receipts'].iterdir()) - prev
                    obs = json.loads(receipt.read_text())
                    (priv / (case + '.txt')).write_text(proc.stdout + proc.stderr)
                    raw = 'in ' in proc.stdout.splitlines()[-1] and 's' in proc.stdout.splitlines()[-1]
                    skip = 'specific release skip reason' in proc.stdout
                    assert proc.returncode == exitcode and (
                        not skip if case not in ('skip', 'explicit_skip_summary') else skip
                    )
                    compact_pass = proc.stdout.strip() == '1 passed'
                    project_failure = 'compared traceback: src/wheel/cli/unpack.py:' in proc.stdout
                    assert obs['compact'] == (cops and case != 'explicit_skip_summary')
                    assert compact_pass == (cops and case in ('passing', 'quiet'))
                    assert project_failure == (cops and case == 'failure')
                    assert bool(raw) == (not cops or case in ('skip', 'explicit_skip_summary'))
                    tested[case] = dict(
                        exit=proc.returncode,
                        reporter_eligible=obs['compact'],
                        compact_pass=compact_pass,
                        child_frame=project_failure,
                        skip_reason=skip,
                        ordinary_output=bool(raw),
                    )
                rows[g] = {'imports': vals, 'tests': tested}
    save_json(a.out / 'summary.json', dict(upstream_config_sha256=original, arms=rows))


if __name__ == '__main__':
    main()
