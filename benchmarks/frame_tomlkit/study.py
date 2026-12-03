"""Freeze a new cohort, run offline checks, or enroll one explicitly requested arm."""

import argparse
import fcntl
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
import traceback

from fixture import BENCH, HERE, SHARED, fixture_hash, save_json, sha
from measure import measure
from review import ORDER, key
from workspace import context, host, probe, workspace
from warm_session import session

sys.path.insert(0, str(BENCH / 'packaging_ordinary'))
from budget import BudgetSession, ReceiptLimit


def manifest(prepared, client, commit):
    f = json.loads((prepared / 'fixture.json').read_text())
    trees = {
        'base': f['base_files'],
        'runtime': f['runtime'],
        **{f'reference-{i+1}': d for i, d in enumerate(f['references'])},
    }
    if any(fixture_hash(prepared / name) != digest for name, digest in trees.items()):
        raise ValueError('fixture tree differs from preflight')
    if any(sha(prepared / k) != v for k, v in f['recipe'].items()):
        raise ValueError('guide changed')
    sources = [BENCH / p for p in SHARED] + [BENCH.parent / 'cops_frame.py']
    sources += [BENCH / 'dispatcher_cost/probe.py', BENCH.parent / 'tests/test_edit_feedback_clients.py']
    sources += [p for p in HERE.iterdir() if p.suffix in ('.py', '.txt', '.md', '.json')]
    return {
        'name': 'tomlkit-frame-1',
        'max_fresh_sessions': 4,
        'replacements': 0,
        'arm_order': list(ORDER),
        'model': 'gpt-6.2-sol',
        'effort': 'low',
        'cpu_affinity': [0, 1, 2, 3],
        'seconds_per_stage': 600,
        'max_observed_tokens': 1_000_000,
        'max_observed_responses': 64,
        'stages_per_session': 3,
        'baseline_repository': commit,
        'fixture_sha256': sha(prepared / 'fixture.json'),
        'fixture': f,
        'client_sha256': sha(client),
        'client_package_sha256': fixture_hash(client.parent.parent),
        'authentication': 'original same-host store',
        'files': {p.relative_to(BENCH.parent).as_posix(): sha(p) for p in sorted(sources)},
    }


def freeze(prepared, trial):
    trial.mkdir(mode=0o700)
    local = host()
    fixture = json.loads((prepared / 'fixture.json').read_text())
    layouts = []
    commits = []
    from agent_adapter import launch

    for label in ('plain', 'frame'):
        with tempfile.TemporaryDirectory(dir=trial) as temp:
            private = Path(temp)
            work = private / 'work'
            commit = workspace(prepared / 'base', work, fixture['base_files'])
            commits.append(commit)
            preflight = probe(prepared, work, private, commit)
            args, env = launch('control', work, private, '', 'gpt-6.2-sol', 'low', context=context(prepared))
            if json.loads((private / 'baseline-leakage.json').read_text()) is not False:
                raise RuntimeError('credential isolation check failed')
            layouts.append(([s.replace(str(private), '<fresh>') for s in args], env))
    if layouts[0] != layouts[1] or commits[0] != commits[1]:
        raise RuntimeError('arm mounts, environment, tool settings or initial repository differ')
    preflight['normalized_launches_equal'] = True
    save_json(trial / 'preflight.json', preflight)
    save_json(trial / 'host.json', local)
    key(trial / 'key.json')
    save_json(trial / 'plan.json', manifest(prepared, Path(local['client']), commit))


def verify(prepared, trial):
    saved = json.loads((trial / 'plan.json').read_text())
    local = json.loads((trial / 'host.json').read_text())
    if host() != local or saved != manifest(prepared, Path(local['client']), saved['baseline_repository']):
        raise ValueError('host or registration drift')
    return saved


def run(prepared, trial, arm):
    reg = verify(prepared, trial)
    if sorted(os.sched_getaffinity(0)) != reg['cpu_affinity']:
        raise ValueError('CPU affinity differs from registration')
    attempts = trial / 'submissions'
    attempts.mkdir(mode=0o700, exist_ok=True)
    with (attempts / '.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        taken = [name for name in ORDER if (attempts / name).exists()]
        if tuple(taken) != ORDER[: len(taken)] or len(taken) >= len(ORDER) or arm != ORDER[len(taken)]:
            raise ValueError('wrong next attempt or cohort full')
        dest = attempts / arm
        dest.mkdir(mode=0o700)
        work = dest / 'work'
        started = time.monotonic()
        row = {'arm': arm, 'turns': [], 'status': 'enrolled'}
        save_json(
            dest / 'attempt.json',
            {'arm': arm, 'enrolled_unix': time.time(), 'plan_sha256': sha(trial / 'plan.json')},
        )
        try:
            base = workspace(prepared / 'base', work, reg['fixture']['base_files'])
            if base != reg['baseline_repository']:
                raise ValueError('baseline Git identity mismatch')
            save_json(dest / 'preflight.json', probe(prepared, work, dest, base))
            with session('control', work, dest, reg['model'], reg['effort'], context=context(prepared)) as (
                active,
                startup,
            ):
                row['startup_seconds'] = startup
                agent = BudgetSession(active, reg, dest)
                for i in (1, 2, 3):
                    row['active_stage'] = i
                    save_json(dest / 'progress.json', row)
                    prompt = (HERE / f'{i}.txt').read_text().strip()
                    if i == 1 and arm.endswith('-frame'):
                        prompt += '\n\n' + (prepared / 'guide').read_text()
                    turn, answer = agent.turn(prompt, reg['seconds_per_stage'])
                    row['turns'].append(turn)
                    (dest / f'answer-{i}.txt').write_text(answer)
                    if turn['status'] != 'completed':
                        row['status'] = turn['status']
                        break
                    snapshot = dest / f'milestone-{i}'
                    shutil.copytree(
                        work,
                        snapshot,
                        symlinks=True,
                        ignore=shutil.ignore_patterns('.git', '__pycache__', '.pytest_cache', '.coverage'),
                    )
                    turn['submission_sha256'] = fixture_hash(snapshot)
                    save_json(dest / 'progress.json', row)
                else:
                    row['status'] = 'completed'
        except ReceiptLimit:
            row['status'] = 'budget_stopped'
        except TimeoutError:
            row['status'] = 'timeout'
        except Exception:
            row['status'] = 'infrastructure_error'
            (dest / 'error.log').write_text(traceback.format_exc())
        finally:
            row['elapsed_seconds'] = time.monotonic() - started
            save_json(dest / 'row.json', row)
            row['observed'] = measure(dest / 'events.jsonl')
            save_json(dest / 'row.json', row)
        return row['status']


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=('freeze', 'check', 'run'))
    p.add_argument('--prepared', type=Path, required=True)
    p.add_argument('--trial', type=Path, required=True)
    p.add_argument('--arm', choices=ORDER)
    args = p.parse_args()
    prepared, trial = args.prepared.resolve(), args.trial.resolve()
    if args.action == 'freeze':
        freeze(prepared, trial)
    elif args.action == 'check':
        verify(prepared, trial)
        print(sha(trial / 'plan.json'))
    else:
        if not args.arm:
            p.error('run requires a single --arm')
        status = run(prepared, trial, args.arm)
        print(status)
        raise SystemExit(status != 'completed')
