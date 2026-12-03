"""Benchmark installed commands in fresh processes. Build with make before running."""
import argparse
import hashlib
import json
import math
import os
import random
from pathlib import Path
import statistics
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]



def compare_native(paths, count):
    binaries = [(p / 'build/cops' if p.is_dir() else p).resolve(strict=True) for p in paths]
    cases = [('8', 'fs', 'mode'), ('11', 's.py', '1', '2'), ('111', 's.py'), ('123', 's.py'),
             ('122', 's.py'), ('122', 'big.bin')]
    ids = {cmd[0] for cmd in cases}
    rng = random.Random(117064)
    cpus = sorted(os.sched_getaffinity(0))
    cpu = cpus[min(6, len(cpus) - 1)]
    os.sched_setaffinity(0, {cpu})
    samples = {cmd: [[], []] for cmd in cases}
    expected = {}
    with tempfile.TemporaryDirectory() as temp:
        base = Path(temp)
        (base / 's.py').write_text('def one():\n    return 1\n\nclass Example:\n    pass\n')
        (base / 'big.bin').write_bytes(bytes(range(256)) * 65536)
        dirs = [base / 'old', base / 'new']
        for binary, directory in zip(binaries, dirs):
            available = subprocess.check_output([binary, '--native-ids'], text=True).split()
            if ids.difference(available):
                raise ValueError(f'{binary} lacks native IDs {sorted(ids.difference(available))}')
            directory.mkdir()
            for number in ids:
                (directory / number).symlink_to(binary)
        for trial in range(count + 6):
            rng.shuffle(cases)
            for command in cases:
                for which in (trial % 2, 1 - trial % 2):
                    args = [dirs[which] / command[0], *command[1:]]
                    start = time.perf_counter_ns()
                    p = subprocess.run(args, cwd=base, capture_output=True)
                    ms = (time.perf_counter_ns() - start) / 1e6
                    result = (p.stdout, p.stderr, p.returncode)
                    if result != expected.setdefault(command, result) or p.returncode:
                        raise ValueError(f'output or exit status differs or failed: {command}')
                    if trial >= 6:
                        samples[command][which].append(ms)
        for file in ('s.py', 'big.bin'):
            with (base / file).open('rb') as contents:
                digest = hashlib.file_digest(contents, 'sha256').hexdigest()
            if expected[('122', file)][0].decode().strip() != digest:
                raise ValueError(f'wrong SHA-256 for {file}')
    summary = {}
    for command, pair in samples.items():
        summary[' '.join(command)] = {
            label: {'p50_ms': round(statistics.median(ms), 4),
                    'p95_ms': round(sorted(ms)[math.ceil(count * .95) - 1], 4)}
            for label, ms in zip(('old', 'new'), pair)
        }
    print(json.dumps({'samples_per_arm': count, 'warmups_per_arm': 6, 'cpu': cpu,
                      'binary_sha256': [hashlib.sha256(p.read_bytes()).hexdigest() for p in binaries],
                      'results': summary}, indent=2))

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('-n', type=int, help='timed runs per implementation per command (default 25, compare 120)')
    parser.add_argument('--compare', nargs=2, metavar=('OLD', 'NEW'), type=Path,
                        help='compare two built native checkouts or executables; output JSON p50/p95 in ms')
    args = parser.parse_args()
    if args.n is None:
        args.n = 120 if args.compare else 25
    if args.n < 1:
        parser.error('-n must be positive')
    if args.compare:
        try:
            return compare_native(args.compare, args.n)
        except (OSError, ValueError, subprocess.CalledProcessError) as error:
            parser.exit(2, f'{parser.prog}: {error}\n')
    with tempfile.TemporaryDirectory() as temp:
        base = Path(temp)
        dirs = [base / 'py', base / 'c']
        for dest, options in zip(dirs, ([], ['--native'])):
            subprocess.run([ROOT/'cops.py','link',dest,*options],check=True,stdout=subprocess.DEVNULL)
        (base/'log').write_text('waiting for build\n' * 4000 + 'done\n')
        (base/'fixture.json').write_text('{"status":"done"}')
        (base/'data').mkdir()
        (base/'data'/'report.json').write_text('{}')
        (base/'crash').write_text('Traceback (most recent call last):\n  File "src.py", line 9, in main\n    build()\nValueError: stale\n')
        subprocess.run(['git','init','-q','-b','main',base],check=True)
        ids = set(subprocess.check_output([ROOT/'build/cops','--native-ids'],text=True).split())
        cases = [('8','traceback'),('124','log'),('11','log','1','3'),('24','log'),('25','crash'),
                 ('10','done','log'),('21','report[.]json$','data'),
                 ('3','fixture.json','status'),('122','log'),('34',),('33',),('130',str(os.getpid()))]
        print('ID  Python p50/p95 ms   C p50/p95 ms   p50 speedup')
        for command in cases:
            if command[0] not in ids:
                continue
            samples = [[], []]
            expected = None
            for trial in range(args.n + 2):
                for which in (trial % 2, 1 - trial % 2):
                    start = time.perf_counter_ns()
                    p = subprocess.run([dirs[which]/command[0], *command[1:]],cwd=base,capture_output=True,check=True)
                    elapsed = (time.perf_counter_ns() - start) / 1e6
                    if trial >= 2:
                        samples[which].append(elapsed)
                    result = (p.stdout,p.stderr)
                    if expected is None:
                        expected = result
                    assert result == expected, command
            med = list(map(statistics.median,samples))
            p95 = [sorted(s)[math.ceil(len(s)*.95)-1] for s in samples]
            print(f'{command[0]:>3} {med[0]:8.2f}/{p95[0]:6.2f} {med[1]:8.2f}/{p95[1]:6.2f} {med[0]/med[1]:10.1f}x',flush=True)


if __name__ == '__main__':
    main()
