"""Benchmark installed commands in fresh processes. Build with make before running."""
import argparse
import math
import os
from pathlib import Path
import statistics
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('-n', type=int, default=25, help='timed runs per implementation per command')
    args = parser.parse_args()
    if args.n < 1:
        parser.error('-n must be positive')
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
