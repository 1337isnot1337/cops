"""Run both trained arms on one real repository and one sustained maintenance brief."""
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
from warm_tasks import practice, read_answer

ROUTING = (
    "Use the source-inspection commands you practiced for substantive reads where they fit. "
    "Batch or script freely, and use your usual editing and test tools."
)


def measure(arm, args, digest, prompt):
    private = args.out / arm
    work = private / 'work'
    work.mkdir(parents=True)
    result = {'arm': arm, 'practice_passed': False, 'status': 'starting'}
    wall_start = time.monotonic()
    try:
        with session(arm, work, private, args.model, args.effort) as (agent, startup):
            result['startup_seconds'] = startup
            training, expected = practice(work, 'inventory', args.seed, arm)
            metrics, final = agent.turn(training, 180)
            (private / 'practice-answer.txt').write_text(final)
            try:
                result['practice_passed'] = read_answer(final) == expected
            except (TypeError, ValueError):
                pass
            result['practice'] = metrics
            save_json(private / 'row.json', result)
            if metrics['status'] != 'completed':
                result['status'] = 'practice_incomplete'
                return
            # The sandbox mounts this temporary directory by inode across both turns.
            for path in work.iterdir():
                if path.is_dir() and not path.is_symlink():
                    shutil.rmtree(path)
                else:
                    path.unlink()
            shutil.copytree(args.fixture, work, dirs_exist_ok=True, symlinks=True)
            if fixture_hash(work) != digest:
                raise RuntimeError("paired workspace differs from the frozen fixture")
            metrics, final = agent.turn(prompt, args.timeout)
            result['scored'] = metrics
            result['status'] = metrics['status']
            (private / 'answer.txt').write_text(final)
    except TimeoutError:
        result['status'] = 'timeout'
    except Exception:
        result['status'] = 'runner_error'
        (private / 'error.log').write_text(traceback.format_exc())
    finally:
        result['process_seconds'] = time.monotonic() - wall_start
        save_json(private / 'row.json', result)
        print(arm, result['status'], flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fixture', required=True, type=Path)
    parser.add_argument('--brief', required=True, type=Path)
    parser.add_argument('--first', required=True, choices=('control', 'treatment'))
    parser.add_argument('--seed', required=True, type=int, help='practice fixture seed')
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--model', default='gpt-6.2-sol')
    parser.add_argument('--effort', default='low')
    parser.add_argument('--timeout', type=int, default=900)
    args = parser.parse_args()
    os.umask(0o077)
    args.out.mkdir(parents=True)
    prompt = args.brief.read_text().strip() + '\n\n' + ROUTING
    digest = fixture_hash(args.fixture)
    arms = [args.first, 'treatment' if args.first == 'control' else 'control']
    source = Path(__file__).resolve().parent
    hashes = {p: hashlib.sha256((source / p).read_bytes()).hexdigest() for p in
              ('sustained_workflows.py', 'warm_session.py', 'warm_tasks.py', 'agents.py', 'agent_adapter.py')}
    runtime = Path(os.environ['COPS_BENCH_SOURCE']) / 'build' / 'cops'
    save_json(args.out / 'plan.json', dict(
        fixture_sha256=digest, prompt=prompt, arms=arms, model=args.model, effort=args.effort,
        timeout=args.timeout, practice_seed=args.seed, source_sha256=hashes,
        runtime_sha256=hashlib.sha256(runtime.read_bytes()).hexdigest(),
    ))
    for arm in arms:
        measure(arm, args, digest, prompt)


if __name__ == '__main__':
    main()
