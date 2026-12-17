"""Cold matched Click repair sessions with ordinary tools and optional post-edit feedback."""

import argparse
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import traceback

from agent_adapter import shell_probe
from agents import fixture_hash, save_json
from warm_session import session
from warm_workflows import file_sha, record_turn

HERE = Path(__file__).resolve().parent
SPEC = HERE / 'edit_feedback'
ORDER = ['1-plain', '1-hook', '2-hook', '2-plain']
CMD = '/usr/local/lib/agent-check/cops-after-edit --root /work --glob \'src/click/*.py\' --label atomic-check -- /usr/local/lib/agent-check/hook-check'
MODEL = 'gpt-6.2-sol'
FILES = [
    'agent_adapter',
    'warm_session',
    'warm_workflows',
    'warm_commands',
    'agents',
    'edit_feedback_trial',
    'report_edit_feedback',
]


def prepare_fixture(archive, destination):
    import agent_click_task as click

    if not archive.is_file() or file_sha(archive) != click.SHA256:
        raise ValueError('supply the pinned Click 8.2.1 sdist')
    os.environ['COPS_CLICK_SDIST'] = str(archive.resolve())
    click.build('click_atomic_output', destination, 0)
    subprocess.run(
        ['git', 'apply', '--whitespace=nowarn', str(SPEC / 'click-candidate.patch')],
        cwd=destination,
        check=True,
    )
    # The upstream sdist is the only source history visible to an agent.
    return destination


def config(hook):
    basic = (
        '[features]\nhooks=true\n[hooks]\nmanaged_dir="/usr/local/lib/agent-check"\n'
    )
    block = (
        '[[hooks.PostToolUse]]\nmatcher="^apply_patch$"\n[[hooks.PostToolUse.hooks]]\ntype="command"\ncommand='
        + json.dumps(CMD)
        + '\ntimeout=20\n'
    )
    return basic + (block if hook else '')


def plan(args):
    return dict(
        order=ORDER,
        model=MODEL,
        effort='low',
        timeout=600,
        practice_tokens=0,
        fixture_sha256=fixture_hash(args.fixture),
        reader_release='v0.7.0',
        patched_release='Click 8.2.1 with conditional atomic-output release and two seeded regressions.',
        task=(SPEC / 'brief.txt').read_text().strip(),
        native_sha256=file_sha(args.hook),
        source_sha256={f: file_sha(HERE / (f + '.py')) for f in FILES},
        check_sha256={
            f: file_sha(SPEC / f)
            for f in ('atomic_check.py', 'observer.py', 'click-candidate.patch')
        },
        pytest_sha256={
            f: file_sha(HERE.parent / 'src' / f)
            for f in ('cops_pytest_agent.py', 'cops_pytest.py')
        },
        requirements_sha256={
            n: __import__('hashlib').sha256(config(n == 'hook').encode()).hexdigest()
            for n in ('plain', 'hook')
        },
        primary='All provider input and output tokens divided by independently correct completed repairs. Retain all attempts, including losses and interrupted usage bounds.',
        success='The submitted library passes the immutable 11-case external behavior oracle, 28-case visible regression suite and original 8.2.1 upstream suite with its platform skips/xfail.',
        secondary=[
            'Provider requests, cached/uncached input, output, active time, shell and file edits',
            'Post-edit activations, automatic and manual check timings and same-revision duplicate coverage',
            'Completed source edit methods, pytest calls and terminal receipts',
        ],
        design='Two fresh counterbalanced pairs, same prompt, tools, visible targeted check and opt-in pytest v0.7.0 in all runs. Agent chooses its editor and tests. Only the managed PostToolUse hook configuration differs. Serial durable supervision on identical CPU affinity. Independent grading after model sessions.',
    )


def assets(out, source, hook):
    dest = out / 'assets'
    dest.mkdir()
    dirs = dest / 'tests'
    dirs.mkdir()
    for n in ('test_atomic_if_changed.py', 'conftest.py'):
        shutil.copyfile(source / 'tests' / n, dirs / n)
    shutil.copyfile(SPEC / 'atomic_check.py', dest / 'atomic_check.py')
    (dest / 'atomic_check.py').chmod(0o500)
    (dest / 'hook-check').symlink_to('atomic_check.py')
    shutil.copyfile(hook, dest / 'cops-after-edit')
    (dest / 'cops-after-edit').chmod(0o500)
    for b in ('plain', 'hook'):
        (dest / (b + '.toml')).write_text(config(b == 'hook'))
    modules = out / 'modules'
    modules.mkdir()
    for n in ('cops_pytest.py', 'cops_pytest_agent.py'):
        shutil.copyfile(HERE.parent / 'src' / n, modules / n)
    shutil.copyfile(SPEC / 'observer.py', modules / '_run_observer.py')


def ctx_for(out, private, group):
    receipts = private / 'observations'
    receipts.mkdir()
    return dict(
        kind='pytest-output',
        enabled=True,
        overlay=out / 'modules',
        receipts=receipts,
        edit_feedback=dict(
            assets=out / 'assets', requirements=out / 'assets' / (group + '.toml')
        ),
    )


def one(name, args, reg):
    private = args.out / 'submissions' / name
    private.mkdir()
    row = dict(arm=name, status='starting', turns=[])
    start = time.monotonic()
    try:
        work = private / 'work'
        shutil.copytree(args.fixture, work, symlinks=True)
        if fixture_hash(work) != reg['fixture_sha256']:
            raise ValueError('workspace changed')
        ctx = ctx_for(args.out, private, name.split('-')[1])
        with session(
            'control', work, private, reg['model'], reg['effort'], context=ctx
        ) as (agent, startup):
            row.update(thread_id=agent.thread, startup_seconds=startup)
            phase, _ = record_turn(
                agent, reg['task'], 'scored', 'control', row, private, reg['timeout']
            )
            row['status'] = phase['status']
            if phase['status'] == 'completed':
                snap = private / 'submission'
                shutil.copytree(
                    work,
                    snap,
                    symlinks=True,
                    ignore=shutil.ignore_patterns(
                        '.git', '__pycache__', '.pytest_cache'
                    ),
                )
                phase['submission_sha256'] = fixture_hash(snap)
    except Exception:
        row['status'] = 'infrastructure_error'
        (private / 'error.log').write_text(traceback.format_exc())
    finally:
        row['process_seconds'] = time.monotonic() - start
        save_json(private / 'row.json', row)
    return row['status']


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=['prepare', 'plan', 'check', 'run'])
    p.add_argument('--fixture', required=True, type=Path)
    p.add_argument('--archive', type=Path)
    p.add_argument('--out', type=Path)
    p.add_argument('--hook', type=Path)
    args = p.parse_args()
    if args.action == 'prepare':
        if not args.archive:
            p.error('--archive is required')
        prepare_fixture(args.archive, args.fixture)
        return 0
    if not args.out or not args.hook:
        p.error('--out and --hook are required')
    os.umask(0o077)
    args.out = args.out.resolve()
    args.hook = args.hook.resolve(strict=True)
    args.fixture = args.fixture.resolve(strict=True)
    reg = plan(args)
    path = args.out / 'plan.json'
    if args.action == 'plan':
        args.out.mkdir(mode=0o700, parents=True)
        save_json(path, reg)
        print(path)
        return 0
    if reg != json.loads(path.read_text()):
        raise ValueError('registered inputs changed')
    if args.action == 'check':
        print('Plan verified')
        return 0
    with (args.out / 'enrollment.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        subs = args.out / 'submissions'
        if not subs.exists():
            subs.mkdir()
            assets(args.out, args.fixture, args.hook)
        saved = args.out / 'assets'
        if file_sha(saved / 'cops-after-edit') != reg['native_sha256'] or any(
            file_sha(args.out / 'modules' / f) != h
            for f, h in reg['pytest_sha256'].items()
        ):
            raise ValueError('frozen runtime changed')
        if (saved / 'hook.toml').read_text() != config(True) or (
            saved / 'plain.toml'
        ).read_text() != config(False):
            raise ValueError('hook requirements changed')
        for name in reg['order']:
            if not (subs / name).exists():
                print(name, one(name, args, reg), flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
