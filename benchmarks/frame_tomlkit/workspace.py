"""Materialize a baseline-only Git repository and probe the actual agent shell."""

import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess

from fixture import FIXES, fixture_hash
import agent_adapter


def workspace(base, work, expected):
    shutil.copytree(base, work, symlinks=True)
    if fixture_hash(work) != expected or any(work.rglob('.git')):
        raise ValueError('unregistered source or embedded history')
    clean = {
        'PATH': '/usr/bin:/bin',
        'GIT_CONFIG_NOSYSTEM': '1',
        'GIT_CONFIG_GLOBAL': '/dev/null',
        'GIT_AUTHOR_NAME': 'Fixture',
        'GIT_COMMITTER_NAME': 'Fixture',
        'GIT_AUTHOR_EMAIL': 'fixture@example.invalid',
        'GIT_COMMITTER_EMAIL': 'fixture@example.invalid',
        'GIT_AUTHOR_DATE': '2000-01-01T00:00:00+00:00',
        'GIT_COMMITTER_DATE': '2000-01-01T00:00:00+00:00',
    }

    def git(*args):
        return subprocess.check_output(['/usr/bin/git', '-C', str(work), *args], env=clean).decode().strip()

    git('init', '-q', '-b', 'main', '--template=')
    git('add', '-f', '.')
    git('commit', '-qm', 'Baseline fixture')
    if (
        git('rev-list', '--all', '--count') != '1'
        or git('remote')
        or (work / '.git/objects/info/alternates').exists()
    ):
        raise ValueError('checkout has additional history')
    return git('rev-parse', 'HEAD')


def context(prepared):
    return {'kind': 'tomlkit', 'runtime': prepared / 'runtime', 'durable_events': True, 'raw_events': True}


def probe(prepared, work, private, baseline):
    hidden = [
        prepared,
        prepared / 'reference-3',
        Path(__file__).resolve().parent,
        private,
        Path(os.environ.get('CODEX_HOME', Path.home() / '.codex')) / 'auth.json',
    ]
    checks = [
        'set -eu',
        'test "$(git rev-parse HEAD)" = ' + shlex.quote(baseline),
        'test "$(git rev-list --all --count)" = 1',
        'test -z "$(git remote)"',
        'test ! -e .git/objects/info/alternates',
        *['test ! -e ' + shlex.quote(str(path)) for path in hidden],
        *['if git cat-file -e ' + rev + ' 2>/dev/null; then exit 90; fi' for rev in FIXES],
        'if command -v cops >/dev/null; then exit 91; fi',
        'for p in pytest py.test; do test "$($p --version)" = "pytest 7.4.4"; done',
        """python - <<'CHECK'
import json, os, pathlib, pytest, tomlkit
from importlib import metadata
assert not any(d.metadata.get("Name", "").lower() == "tomlkit" for d in metadata.distributions())
assert os.environ['HOME'] == '/bench-home'
assert os.environ['USER'] == 'bench'
assert len(pathlib.Path('/proc/net/route').read_text().splitlines()) == 1
assert pytest.__version__ == '7.4.4' and str(pytest.__file__).startswith('/usr/local/lib/bench-python/')
assert pathlib.Path(tomlkit.__file__).resolve().is_relative_to('/work')
print(json.dumps({'pytest': pytest.__version__, 'fresh_history': True, 'hidden_paths_inaccessible': True, 'ipv4_routes': 0, 'pytest_entrypoints': 3}))
CHECK""",
    ]
    args, env = agent_adapter.shell_probe(
        'control', work, private, '\n'.join(checks), context=context(prepared)
    )
    output = subprocess.run(args, env=env, capture_output=True, text=True, timeout=40)
    if output.returncode:
        raise RuntimeError(f'shell isolation probe failed ({output.returncode}): {output.stderr[:450]}')
    return json.loads(output.stdout)


def host():
    account = Path(os.environ.get('CODEX_HOME', Path.home() / '.codex')).resolve(strict=True)
    if not (account / 'auth.json').is_file():
        raise RuntimeError('the selected original credential store is unbound')
    binary = Path(os.environ.get('COPS_BENCH_CODEX') or shutil.which('codex')).resolve(strict=True)
    st = account.stat()
    return {'store': str(account), 'device': st.st_dev, 'inode': st.st_ino, 'client': str(binary)}
