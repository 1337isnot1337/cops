"""Evaluate two pytest output formats on four cold, three-stage wheel releases."""

import argparse
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import time
import traceback

from agent_adapter import shell_probe
from agents import fixture_hash, save_json
from pytest_lifecycle import context_for
from warm_session import session
from warm_workflows import file_sha, record_turn

HERE = Path(__file__).resolve().parent
SPEC = HERE / 'wheel_tuple'
UPSTREAM_SHA = '661e1abd9198507b1409a20c02106d9670b2576e916d58f520316666abca6729'
ORDER = ['1-base', '1-tuple', '2-tuple', '2-base']
REVISIONS = {
    'base': '3872e387ca93d881867cf529ade346c848f3c07b',
    'tuple': 'b5e92e42889ad49b2e7bae92a361b91e85dd135b',
}
MODULES = ('cops_pytest.py', 'cops_pytest_agent.py')
MUTANTS = {
    'unpack.py': (
        'destination.joinpath(zinfo.filename).chmod(permissions)',
        'destination.joinpath(zinfo.path).chmod(permissions)',
    ),
    'pack.py': (
        'existing_build_number = info.get("Build")',
        'existing_build_number = info.get("Build").strip()',
    ),
    'tags.py': (
        'return set(original_tags) - set(new_tags[1:].split("."))',
        'remaining = set(original_tags)\n        for tag in new_tags[1:].split("."):\n            remaining.remove(tag)\n        return remaining',
    ),
}


def prepare(archive, dest, *, upstream_options=False):
    if file_sha(archive) != UPSTREAM_SHA:
        raise ValueError('wheel 0.45.1 sdist SHA mismatch')
    dest.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as td:
        with tarfile.open(archive) as source:
            source.extractall(td, filter='data')
        shutil.copytree(Path(td) / 'wheel-0.45.1', dest, dirs_exist_ok=True)
    if not upstream_options:
        config = dest / 'pyproject.toml'
        config.write_text(config.read_text().replace('addopts = ["-rsfE",', 'pythonpath = ["src"]\naddopts = ['))
    for name, (old, new) in MUTANTS.items():
        p = dest / 'src/wheel/cli' / name
        s = p.read_text()
        if s.count(old) != 1:
            raise ValueError('unexpected upstream mutation site')
        p.write_text(s.replace(old, new))
    # All agents see the same synthetic starting commit with existing broken code.
    git = ['git', '-C', str(dest)]
    env = {
        'PATH': os.defpath,
        'GIT_CONFIG_NOSYSTEM': '1',
        'GIT_AUTHOR_NAME': 'Release fixture',
        'GIT_AUTHOR_EMAIL': 'benchmark@example.invalid',
        'GIT_COMMITTER_NAME': 'Release fixture',
        'GIT_COMMITTER_EMAIL': 'benchmark@example.invalid',
        'GIT_AUTHOR_DATE': '2000-01-01T00:00:00Z',
        'GIT_COMMITTER_DATE': '2000-01-01T00:00:00Z',
    }
    subprocess.run(git + ['init', '-q', '-b', 'main'], env=env, check=True)
    subprocess.run(git + ['add', '.'], env=env, check=True)
    subprocess.run(git + ['commit', '-qm', 'Prepare wheel release candidate'], env=env, check=True)


def blob(rev, name):
    return subprocess.check_output(['git', '-C', str(HERE), 'show', f'{rev}:{name}'])


def plan(fixture):
    return dict(
        configuration='Configured repair study: remove upstream -rsfE to enable both reporters; use src for developer pytest checkout imports. Original unmodified config is used separately for upstream compatibility grading and the raw-bypass canary.',
        order=ORDER,
        model='gpt-6.2-sol',
        effort='low',
        timeout=800,
        practice_tokens=0,
        upstream_sdist_sha256=UPSTREAM_SHA,
        source_tree=subprocess.check_output(
            ['git', '-C', str(fixture), 'rev-parse', 'HEAD^{tree}'], text=True
        ).strip(),
        fixture_sha256=fixture_hash(fixture),
        revisions=REVISIONS,
        runtime_sha256={
            g: {m: hashlib.sha256(blob(v, m)).hexdigest() for m in MODULES} for g, v in REVISIONS.items()
        },
        prompts=[(SPEC / f'{i}.txt').read_text().strip() for i in range(1, 4)],
        stage_test_sha256=[file_sha(SPEC / f'stage_{i}_case.py') for i in range(1, 4)],
        study_files_sha256={
            f: file_sha(p)
            for f, p in [
                ('runner', Path(__file__)),
                ('observer', SPEC / 'observer.py'),
                ('grader', SPEC / 'oracle.py'),
                ('report', HERE / 'report_wheel_tuple.py'),
                ('attempt_usage', HERE / 'attempt_usage.py'),
                ('summary', HERE / 'wheel_tuple_summary.py'),
                ('warm_session', HERE / 'warm_session.py'),
                ('warm_workflows', HERE / 'warm_workflows.py'),
                ('warm_commands', HERE / 'warm_commands.py'),
                ('adapter', HERE / 'agent_adapter.py'),
            ]
        },
        design='Four fresh threads and independent workspaces, fixed counterbalanced order. Three cumulative real-source release tasks in the same thread. Both arms have identically named pytest modules, environment, instructions and a selection-neutral receipt-only observer. The sole changed product file is the pytest tuple reporter. Stage tests are revealed through newly created editable files; private oracles and future prompts stay outside the agent namespace.',
        endpoint='Sum of all provider input and output tokens per independently correct complete three-stage release. Retain all attempts and any missing usage as unknown; no replacement attempts.',
        success='Each saved milestone must pass cumulative immutable independent content, API, CLI, cleanup and upstream compatibility checks, plus a user-facing dry-run example and at least one contributed regression test for every completed command.',
        secondary=[
            'Per-pair and per-stage provider requests, components, wall time, shell/tool/written commands',
            'Real pytest selections, exposed child frames, manual reruns and full diagnostic-log recoveries',
            'Correct milestones, whole-release completion and source/test hashes',
        ],
        allowed_cpu=[0, 1, 2, 3],
    )


def install(root, reg):
    for group, revision in REVISIONS.items():
        dst = root / 'runtime' / group
        dst.mkdir(parents=True)
        for m in MODULES:
            (dst / m).write_bytes(blob(revision, m))
            if file_sha(dst / m) != reg['runtime_sha256'][group][m]:
                raise ValueError('unexpected module')
        shutil.copyfile(SPEC / 'observer.py', dst / '_run_observer.py')


def reveal(work, stage):
    path = work / 'tests' / f'test_release_stage{stage}.py'
    with path.open('xb') as f:
        f.write((SPEC / f'stage_{stage}_case.py').read_bytes())


def arm(name, out, fixture, reg, *, session_context=None):
    private = out / 'submissions' / name
    private.mkdir()
    start = time.monotonic()
    row = dict(arm=name, status='starting', turns=[])
    try:
        work = private / 'work'
        shutil.copytree(fixture, work, symlinks=True)
        if fixture_hash(work) != reg['fixture_sha256']:
            raise ValueError('workspace differs at enrollment')
        make_context = session_context or context_for
        ctx = make_context(private, out / 'runtime' / name.split('-')[1], True)
        ctx['durable_events'] = True
        seen = set()
        with session('control', work, private, reg['model'], reg['effort'], context=ctx) as (agent, seconds):
            row.update(thread_id=agent.thread, startup_seconds=seconds)
            save_json(private / 'progress.json', row)
            for i, prompt in enumerate(reg['prompts'], 1):
                reveal(work, i)
                phase, _ = record_turn(agent, prompt, f'scored{i}', 'control', row, private, reg['timeout'])
                now = set(ctx['receipts'].iterdir())
                phase['pytest'] = [json.loads(f.read_text()) for f in sorted(now - seen)]
                seen = now
                if phase['status'] != 'completed':
                    row['status'] = phase['status']
                    break
                snap = private / f'milestone-{i}'
                shutil.copytree(
                    work,
                    snap,
                    symlinks=True,
                    ignore=shutil.ignore_patterns('.git', '__pycache__', '.pytest_cache'),
                )
                phase['submission_sha256'] = fixture_hash(snap)
                save_json(private / 'progress.json', row)
            else:
                row['status'] = 'completed'
    except Exception as error:
        row['status'] = 'timeout' if isinstance(error, TimeoutError) else 'infrastructure_error'
        (private / 'error.log').write_text(traceback.format_exc())
    finally:
        row['process_seconds'] = time.monotonic() - start
        save_json(private / 'row.json', row)
    return row['status']


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=('prepare', 'plan', 'check', 'run'))
    p.add_argument('--fixture', type=Path, required=True)
    p.add_argument('--archive', type=Path)
    p.add_argument('--out', type=Path)
    a = p.parse_args()
    if a.action == 'prepare':
        if not a.archive:
            p.error('supply --archive')
        return prepare(a.archive.resolve(), a.fixture.resolve())
    os.umask(0o077)
    if not a.out:
        p.error('supply --out')
    out = a.out.resolve()
    candidate = a.fixture.resolve()
    reg = plan(candidate)
    if a.action == 'plan':
        out.mkdir(parents=True)
        save_json(out / 'plan.json', reg)
        print(out / 'plan.json')
        return
    if json.loads((out / 'plan.json').read_text()) != reg:
        raise ValueError('inputs differ from preregistration')
    if a.action == 'check':
        print('plan verified')
        return
    if sorted(os.sched_getaffinity(0)) != reg['allowed_cpu']:
        raise ValueError('different resources from registration')
    with (out / 'enroll.lock').open('a') as guard:
        fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        (out / 'submissions').mkdir(exist_ok=True)
        if not (out / 'runtime').exists():
            install(out, reg)
        for group in REVISIONS:
            for name, digest in {
                **reg['runtime_sha256'][group],
                '_run_observer.py': reg['study_files_sha256']['observer'],
            }.items():
                if file_sha(out / 'runtime' / group / name) != digest:
                    raise ValueError('installed run-time hash mismatch')
        for n in reg['order']:
            if not (out / 'submissions' / n).exists():
                print(n, arm(n, out, candidate, reg), flush=True)


if __name__ == '__main__':
    main()
