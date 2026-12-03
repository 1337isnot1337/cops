"""Cold wheel releases with plain pytest versus the installed, opt-in COPS reporter."""

import argparse
import fcntl
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
from zipfile import ZipFile

from agents import save_json
from pytest_lifecycle import context_for
from warm_workflows import file_sha
from wheel_tuple_trial import HERE, SPEC, arm, blob, plan as wheel_plan, prepare

REVISION = 'b9b20faeb4e5dff79726ab12af4ad25f50a2b479'
SOURCES = ('pyproject.toml', 'cops_pytest.py', 'cops_pytest_optin.py', 'cops_pytest_agent.py')
ORDER = ['1-shell', '1-cops', '2-cops', '2-shell']


def installed_context(private, modules, enabled):
    ctx = context_for(private, modules, modules.name == 'cops')
    ctx['installed_pytest_entrypoint'] = True
    return ctx


def digests(folder):
    return {str(p.relative_to(folder)): file_sha(p) for p in sorted(folder.rglob('*')) if p.is_file()}


def install(root):
    dest = root / 'runtime'
    dest.mkdir()
    for g in ('shell', 'cops'):
        overlay = dest / g
        overlay.mkdir()
        shutil.copyfile(SPEC / 'observer.py', overlay / '_run_observer.py')
    with tempfile.TemporaryDirectory() as d:
        pkg = Path(d) / 'source'
        pkg.mkdir()
        archive = subprocess.check_output(['git', '-C', str(HERE.parent), 'archive', REVISION])
        with tarfile.open(fileobj=io.BytesIO(archive)) as tree:
            tree.extractall(pkg, filter='data')
        for name in SOURCES:
            (pkg / name).chmod(0o644)
        wheels = root / 'wheels'
        wheels.mkdir()
        # No build-time downloads, no site mutation, deterministic ZIP timestamps.
        env = {
            **os.environ,
            'PIP_NO_INDEX': '1',
            'PIP_DISABLE_PIP_VERSION_CHECK': '1',
            'SOURCE_DATE_EPOCH': '946684800',
        }
        pip = ['/usr/bin/python', '-I', '-m', 'pip']
        subprocess.run(
            pip + ['wheel', '--no-build-isolation', '--no-deps', '--wheel-dir', str(wheels), str(pkg)],
            check=True,
            env=env,
            umask=0o022,
            stdout=subprocess.DEVNULL,
        )
        (wheel,) = wheels.glob('*.whl')
        subprocess.run(
            pip
            + [
                'install',
                '--no-deps',
                '--no-compile',
                '--target',
                str(dest / 'cops'),
                '--no-index',
                '--find-links',
                str(wheels),
                'cops-pytest-agent',
            ],
            check=True,
            env=env,
            umask=0o022,
            stdout=subprocess.DEVNULL,
        )
        with ZipFile(wheel) as archive:
            for name in SOURCES[1:]:
                expected = blob(REVISION, name)
                if (dest / 'cops' / name).read_bytes() != expected or archive.read(name) != expected:
                    raise ValueError('installed module differs from revision')
        return wheel


def plan(fixture, root):
    reg = wheel_plan(fixture)
    (wheel,) = (root / 'wheels').glob('*.whl')
    reg.update(
        order=ORDER,
        revisions={'shell': None, 'cops': REVISION},
        configuration='Original upstream pyproject.toml unchanged in both workspaces. PYTHONPATH=/work/src resolves checkout. Control has ordinary pytest. Treatment uses pip-installed pytest11 entry point with COPS_PYTEST=1.',
        design='Two counterbalanced pairs; three original matched wheel briefs and unchanged independently graded cumulative milestones. No practice, no optimization hints, no forced checks. Both shells run the same neutral observation plugin. Only treatment contains the COPS pytest distribution and its opt-in environment switch.',
        runtime_sha256={g: digests(root / 'runtime' / g) for g in ('shell', 'cops')},
        wheel_name=wheel.name,
        wheel_sha256=file_sha(wheel),
        upstream_config_sha256=file_sha(fixture / 'pyproject.toml'),
    )
    reg['study_files_sha256'].update(
        ordinary_runner=file_sha(Path(__file__)),
        ordinary_probe=file_sha(HERE / 'wheel_ordinary_probe.py'),
        ordinary_report=file_sha(HERE / 'wheel_ordinary_report.py'),
    )
    return reg


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=['prepare', 'plan', 'check', 'run'])
    p.add_argument('--fixture', type=Path, required=True)
    p.add_argument('--out', type=Path)
    p.add_argument('--archive', type=Path)
    a = p.parse_args()
    os.umask(0o077)
    f = a.fixture.resolve()
    if a.action == 'prepare':
        return prepare(a.archive.resolve(), f, upstream_options=True)
    out = a.out.resolve()
    if a.action == 'plan':
        out.mkdir(parents=True)
        install(out)
        save_json(out / 'plan.json', plan(f, out))
        return
    reg = plan(f, out)
    if reg != json.loads((out / 'plan.json').read_text()):
        raise ValueError('registered assets differ')
    if a.action == 'check':
        print('plan verified')
        return
    if sorted(os.sched_getaffinity(0)) != reg['allowed_cpu']:
        raise ValueError('wrong CPU affinity')
    with (out / 'enroll.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        (out / 'submissions').mkdir(exist_ok=True)
        for n in ORDER:
            if not (out / 'submissions' / n).exists():
                print(n, arm(n, out, f, reg, session_context=installed_context), flush=True)


if __name__ == '__main__':
    main()
