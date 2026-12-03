"""Run four cold, counterbalanced agent sessions with ordinary pytest commands."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
import traceback

import agent_adapter
from agents import fixture_hash, save_json
from warm_session import session
from warm_workflows import file_sha, record_turn


HERE = Path(__file__).resolve().parent
ORDER = ['1-plain', '1-auto', '2-auto', '2-plain']
MODULES = ('cops_pytest.py', 'cops_pytest_agent.py')
SOURCES = ('pytest_lifecycle', 'pytest_observer', 'agents', 'agent_adapter', 'warm_session',
           'warm_workflows', 'warm_commands', 'agent_commands')
PROBE = """
set -eu
cd "$(mktemp -d)"
mkdir src
printf 'def test_ok(): assert True\\n' > test_sample.py
PYTHONPATH=src pytest -q test_sample.py
PYTHONPATH=src python -m pytest -q test_sample.py
"""


def make_plan(args):
    return dict(
        order=ORDER, model=args.model, effort=args.effort, timeout=args.timeout,
        fixture_sha256=fixture_hash(args.fixture),
        prompts=[p.read_text().strip() for p in sorted((HERE/'dotenv_lifecycle').glob('*.txt'))],
        harness_sha256={name: file_sha(HERE/(name + '.py')) for name in SOURCES},
        module_sha256={name: file_sha(args.candidate/name) for name in MODULES},
        primary='Provider input and output tokens per correct three-stage lifecycle. Retain every attempt.',
    )


def context_for(private, modules, enabled):
    receipts = private / 'observations'
    receipts.mkdir()
    return dict(kind='pytest-output', enabled=enabled, overlay=modules, receipts=receipts)


def preflight(work, private, context):
    command, env = agent_adapter.shell_probe('control', work, private, PROBE, context=context)
    # Pty-less agent shell tools deliver stdout through a pipe. A regular-file
    # redirection explicitly requests full output and bypasses compact rendering.
    proc = subprocess.run(command, env=env, capture_output=True, timeout=40)
    (private/'preflight.log').write_bytes(proc.stdout + proc.stderr)
    proc.check_returncode()
    files = list(context['receipts'].iterdir())
    checks = [json.loads(p.read_text()) for p in files]
    if len(checks) != 2 or any(row['status'] or row['compact'] != context['enabled'] for row in checks):
        raise RuntimeError('pytest entry-point preflight failed')
    for p in files:
        p.unlink()


def measure(name, args, plan, modules, setup=None):
    private = args.out/'submissions'/name
    private.mkdir()
    work = private/'work'
    row = dict(arm=name, status='starting', turns=[])
    started = time.monotonic()
    try:
        shutil.copytree(args.fixture, work, symlinks=True)
        if fixture_hash(work) != plan['fixture_sha256']:
            raise RuntimeError('starting workspace changed')
        if setup is None:
            context = context_for(private, modules, name.endswith('-auto'))
            preflight(work, private, context)
        else:
            context = setup(work, private, modules, name)
        with session('control', work, private, plan['model'], plan['effort'], context=context) as (agent, startup):
            row.update(thread_id=agent.thread, startup_seconds=startup)
            seen = set()
            for index, prompt in enumerate(plan['prompts'], 1):
                phase, _ = record_turn(agent, prompt, f'scored{index}', 'control', row, private, plan['timeout'])
                files = set(context['receipts'].iterdir())
                phase['pytest'] = [json.loads(f.read_text()) for f in sorted(files - seen)]
                seen = files
                if phase['status'] != 'completed':
                    row['status'] = 'turn_failed'
                    break
                snapshot = private/f'milestone-{index}'
                shutil.copytree(work, snapshot, symlinks=True,
                                ignore=shutil.ignore_patterns('.git', '__pycache__', '.pytest_cache'))
                phase['submission_sha256'] = fixture_hash(snapshot)
                save_json(private/'progress.json', row)
            else:
                row['status'] = 'completed'
    except Exception:
        row['status'] = 'infrastructure_error'
        (private/'error.log').write_text(traceback.format_exc())
    finally:
        row['process_seconds'] = time.monotonic() - started
        save_json(private/'row.json', row)
    return row['status']


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('plan', 'check', 'run'))
    for name in ('out', 'fixture', 'candidate'):
        parser.add_argument('--'+name, required=True, type=Path)
    parser.add_argument('--model', default='gpt-6.2-sol')
    parser.add_argument('--effort', default='low')
    parser.add_argument('--timeout', type=int, default=900)
    args = parser.parse_args(argv)
    if args.timeout < 1:
        parser.error('timeout must be positive')
    os.umask(0o077)
    args.fixture = args.fixture.resolve(strict=True)
    args.candidate = args.candidate.resolve(strict=True)
    args.out = args.out.resolve()
    try:
        plan = make_plan(args)
        record = args.out/'plan.json'
        if args.action == 'plan':
            args.out.mkdir(mode=0o700, parents=True, exist_ok=False)
            save_json(record, plan)
            print(record)
            return 0
        if json.loads(record.read_text()) != plan:
            raise ValueError('inputs differ from the registered plan')
        if args.action == 'check':
            print('Plan verified')
            return 0
        (args.out/'submissions').mkdir()
        modules = args.out/'modules'
        modules.mkdir()
        shutil.copyfile(HERE/'pytest_observer.py', modules/'_run_observer.py')
        for name, digest in plan['module_sha256'].items():
            shutil.copyfile(args.candidate/name, modules/name)
            if file_sha(modules/name) != digest:
                raise ValueError('candidate changed during setup')
        statuses = []
        for arm in plan['order']:
            status = measure(arm, args, plan, modules)
            print(arm, status, flush=True)
            statuses.append(status)
        return 0 if all(s == 'completed' for s in statuses) else 1
    except (OSError, ValueError) as error:
        parser.exit(2, f'{parser.prog}: {error}\n')


if __name__ == '__main__':
    raise SystemExit(main())
