"""Measure one sustained python-dotenv release lifecycle in each trained arm."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import time
import traceback

from agents import fixture_hash, save_json
from warm_session import session
from warm_tasks import IDS, practice, read_answer
from warm_workflows import record_turn

ROOT = Path(__file__).resolve().parent
CASES = ROOT / 'dotenv_lifecycle'
ROUTE = (
    'Use the source-inspection commands you practiced for substantive reads where they fit. '
    'Batch or script freely, and use your usual editing and test tools.'
)


def measure(arm, args, plan):
    private = args.out / arm
    work = private / 'work'
    work.mkdir(parents=True)
    result = dict(arm=arm, status='starting', practice_passed=False, turns=[])
    started = time.monotonic()
    try:
        with session(arm, work, private, args.model, args.effort) as (agent, startup):
            result.update(startup_seconds=startup, thread_id=agent.thread)
            scenario = getattr(args, 'practice_scenario', 'inventory')
            prompt, expected = practice(work, scenario, args.seed, arm)
            for index in (1, 2):
                metrics, final = record_turn(agent, prompt, f'practice{index}', arm, result, private, 180)
                try:
                    ok = read_answer(final) == expected
                except (TypeError, ValueError):
                    ok = False
                metrics['correct'] = (
                    metrics['status'] == 'completed'
                    and metrics['successful_shell_calls'] > 0
                    and ok
                    and (arm == 'control' or IDS[scenario] <= set(metrics['passed_operations']))
                )
                if metrics['correct']:
                    result['practice_passed'] = True
                    break
                prompt = 'Please repeat the complete practice exercise. ' + prompt
            if not result['practice_passed']:
                result['status'] = 'practice_failed'
                return
            for item in work.iterdir():
                if item.is_dir() and not item.is_symlink():
                    shutil.rmtree(item)
                else:
                    item.unlink()
            shutil.copytree(args.fixture, work, dirs_exist_ok=True, symlinks=True)
            if fixture_hash(work) != plan['fixture_sha256']:
                raise RuntimeError('paired starting workspace differs')
            for i, prompt in enumerate(plan['briefs'], 1):
                metrics, _ = record_turn(agent, prompt, f'scored{i}', arm, result, private, args.timeout)
                if metrics['status'] != 'completed':
                    result['status'] = 'turn_failed'
                    return
                # Snapshot the candidate before revealing the next brief. Hidden
                # tests run outside the model's timer and writable workspace.
                snap = private / f'milestone-{i}'
                shutil.copytree(
                    work,
                    snap,
                    symlinks=True,
                    ignore=shutil.ignore_patterns('.git', '__pycache__', '.pytest_cache'),
                )
                metrics['submission_sha256'] = fixture_hash(snap)
                save_json(private / 'progress.json', result)
            result['status'] = 'completed'
    except TimeoutError:
        result['status'] = 'timeout'
    except Exception:
        result['status'] = 'infrastructure_error'
        (private / 'error.log').write_text(traceback.format_exc())
    finally:
        result['process_seconds'] = time.monotonic() - started
        save_json(private / 'row.json', result)
        print(arm, result['status'], flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fixture', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--seed', type=int, default=5301)
    parser.add_argument('--timeout', type=int, default=900)
    parser.add_argument('--model', default='gpt-6.2-sol')
    parser.add_argument('--effort', default='low')
    args = parser.parse_args()
    os.umask(0o077)
    args.fixture = args.fixture.resolve(strict=True)
    args.out = args.out.resolve()
    args.out.mkdir(parents=True)
    files = sorted(CASES.glob('*.txt'))
    assert len(files) == 3
    sources = [
        Path(__file__),
        ROOT / 'warm_session.py',
        ROOT / 'warm_workflows.py',
        ROOT / 'warm_tasks.py',
        ROOT / 'agent_adapter.py',
        ROOT / 'agents.py',
        *CASES.glob('*.py'),
    ]
    plan = dict(
        model=args.model,
        effort=args.effort,
        timeout=args.timeout,
        practice_seed=args.seed,
        arms=['control', 'treatment'],
        fixture_sha256=fixture_hash(args.fixture),
        briefs=[p.read_text().strip() + '\n\n' + ROUTE for p in files],
        source_sha256={p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sources},
        runtime_sha256=hashlib.sha256(
            (Path(os.environ['COPS_BENCH_SOURCE']) / 'build/cops').read_bytes()
        ).hexdigest(),
    )
    save_json(args.out / 'plan.json', plan)
    for arm in plan['arms']:
        measure(arm, args, plan)


if __name__ == '__main__':
    main()
