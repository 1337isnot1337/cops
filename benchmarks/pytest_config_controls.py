"""Replay pytest configuration controls on the original PyPA wheel 0.45.1 sdist."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile

import tiktoken

REPO = Path(__file__).resolve().parents[1]
SHA = '661e1abd9198507b1409a20c02106d9670b2576e916d58f520316666abca6729'
STAGE_SHA = '28bfb4756da7d081c50bd6e1dfe97c75ed45442ac22645864f495b1b718fb200'
CASES = {'pass': 'tests/test_metadata.py', 'failure': 'tests/test_audit_unpack.py',
         'skip': 'tests/test_audit_skip.py'}
# Extra environment options precede the caller's original argv.
MODES = [
    ('project', '', False), ('project_reporter', '', True),
    ('no_header', '--no-header', False), ('quiet', '-q', False), ('quiet_reporter', '-q', True),
    ('quiet_default_summary', '-q -rfE', False), ('quiet_default_summary_reporter', '-q -rfE', True),
    ('default_summary_reporter', '-rfE', True), ('operation26', '', False),
]
OBSERVER = """import json, os
from pathlib import Path
import pytest
@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_sessionstart(session):
    yield
    c = session.config
    Path(os.environ['AUDIT_ACTIVATION']).write_text(json.dumps([
        bool(getattr(c, '_cops_agent_compact', False)), c.option.verbose, c.option.reportchars]))
"""


def run(archive, stage_test, executable, python):
    if hashlib.sha256(archive.read_bytes()).hexdigest() != SHA:
        raise ValueError('wheel sdist digest mismatch')
    if hashlib.sha256(stage_test.read_bytes()).hexdigest() != STAGE_SHA:
        raise ValueError('stage-one fixture digest mismatch')
    enc = tiktoken.get_encoding('o200k_base')
    results = []
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        with tarfile.open(archive) as src:
            src.extractall(root, filter='data')
        work = root / 'wheel-0.45.1'
        mods = root / 'plugins'
        mods.mkdir()
        for mod in ('cops_pytest.py', 'cops_pytest_agent.py', 'cops_pytest_optin.py'):
            (mods/mod).write_bytes(subprocess.check_output(['git', 'show', f'v0.8.0:{mod}'], cwd=REPO))
        (mods/'observer.py').write_text(OBSERVER)
        (root/'26').symlink_to(executable)
        shutil.copyfile(stage_test, work/CASES['failure'])
        (work/CASES['skip']).write_text("import pytest\n@pytest.mark.skip(reason='audit skip reason')\ndef test_marked_skip(): pass\n")
        unpacker = work/'src/wheel/cli/unpack.py'
        source = unpacker.read_text()
        original = 'destination.joinpath(zinfo.filename).chmod(permissions)'
        assert source.count(original) == 1
        unpacker.write_text(source.replace(original, original.replace('zinfo.filename', 'zinfo.path')))
        activation = root/'activation.json'
        for name, options, enabled in MODES:
            env = dict(os.environ, PYTHONPATH=f'{work}/src:{mods}', PYTEST_DISABLE_PLUGIN_AUTOLOAD='1',
                       PYTEST_PLUGINS='observer,cops_pytest_optin', PYTEST_ADDOPTS=options,
                       COPS_PYTEST='1' if enabled else '0', AUDIT_ACTIVATION=str(activation),
                       PYTHONDONTWRITEBYTECODE='1', TMPDIR=tmp, LANG='C.UTF-8')
            for quiet in (False, True):
                for case, file in CASES.items():
                    cmd = [root/'26'] if name == 'operation26' else [python, '-m', 'pytest']
                    p = subprocess.run([*cmd, *(['-q'] if quiet else []), file],
                                       cwd=work, env=env, capture_output=True, timeout=30)
                    text = (p.stdout+p.stderr).decode()
                    assert p.returncode == int(case == 'failure')
                    compact, verbosity, chars = json.loads(activation.read_text())
                    row = dict(mode=name, quiet_argv=quiet, case=case, exit=p.returncode,
                               auto_active=compact, verbosity=verbosity, reportchars=chars,
                               tokens=len(enc.encode_ordinary(text)), inline_skip='audit skip reason' in text,
                               child_frame='cli/unpack.py:' in text, child_exception='AttributeError' in text)
                    pointer = re.search(r'(?m)^log (/[^\n]+)$', text)
                    if pointer:
                        path = Path(pointer[1])
                        if path.parent not in (root, Path('/tmp')) or not path.name.startswith('cops-pytest-'):
                            raise ValueError('unexpected report location')
                        log = path.read_text(errors='replace')
                        row.update(log_tokens=len(enc.encode_ordinary(log)),
                                   full_log_skip='audit skip reason' in log)
                        path.unlink()
                    results.append(row)
    return results


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('sdist', type=Path)
    ap.add_argument('stage_test', type=Path)
    ap.add_argument('binary', type=Path, help='native build/cops in a v0.8.0 checkout')
    ap.add_argument('--python', default='python3', help='interpreter with pytest and wheel test dependencies')
    args = ap.parse_args()
    print(json.dumps(run(args.sdist, args.stage_test, args.binary.resolve(strict=True), args.python), indent=2))
