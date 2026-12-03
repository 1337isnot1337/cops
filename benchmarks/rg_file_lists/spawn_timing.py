"""Compare formatter builds on identical output. Pass BEFORE AFTER [--repeat 151]."""
import argparse
import json
import os
from pathlib import Path
import random
import statistics
import subprocess
import tempfile
import time


def measure(before, after, repeats, seed):
    os.sched_setaffinity(0, {min(os.sched_getaffinity(0))})
    order = random.Random(seed)
    cases = {'empty': ['--exec', 'true'], 'filename': ['--paths', '--sort', 'path', 'names'],
             'text': ['--exec', 'printf', 'hi']}
    results = {}
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp, 'names', 'a-long-prefix')
        directory.mkdir(parents=True)
        for i in range(64):
            (directory / f'file-{i:02d}.txt').touch()
        for case, args in cases.items():
            times = {'before': [], 'after': []}
            commands = [('before', before), ('after', after)]
            expected = None
            for i in range(repeats + 4):
                order.shuffle(commands)
                for name, command in commands:
                    start = time.perf_counter_ns()
                    p = subprocess.run([command, *args], cwd=tmp, capture_output=True, check=True)
                    elapsed = (time.perf_counter_ns() - start) / 1e6
                    if expected is None:
                        expected = (p.stdout, p.stderr)
                    if expected != (p.stdout, p.stderr):
                        raise ValueError(f'formatter results differed in {case}')
                    if i >= 4:
                        times[name].append(elapsed)
            results[case] = {k: round(statistics.median(v), 4) for k, v in times.items()}
    return results


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('before', type=Path)
    parser.add_argument('after', type=Path)
    parser.add_argument('--repeat', type=int, default=151)
    parser.add_argument('--seed', type=int, default=811)
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error('--repeat must be positive')
    print(json.dumps(measure(args.before.resolve(), args.after.resolve(), args.repeat, args.seed)))
