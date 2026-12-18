"""Measure whole shell calls on Linux after make. Requires Git, cc, Bash and rg."""
from itertools import islice
import json
import os
from pathlib import Path
import shlex
from statistics import median
import subprocess
import sys
import tempfile

from keyword_samples import ROOT, REV, cases, comparisons


def make_log(root):
    path = root / 'sync.log'
    with path.open('wb') as stream:
        for i in range(300000):
            row = b'2026-11-02 15:17:01.032 INFO fetching worker payload 7/9\n'
            if i % 3000 == 0:
                row = b'WARN repeated download\n' if i % 9000 else b'ERROR rejected: missing\n'
            if i == 299999:
                row = b'FAILED missing upload'
            stream.write(row)
    return path.read_text().splitlines()


def search(root, group):
    commands = {key: [] for key in ('match', 'hits', 'rg_pair')}
    for case in group:
        for key, call, expected in islice(comparisons(*case), 4):
            if key in commands:
                commands[key].append((call, expected.encode()))
    return measure(root, commands)


def wide(root):
    prefix = '{"name":"unit-tests","state":"failed","task":"compile","stdout":"'
    block = ('123:test_util ok 0.01s; ' * 48000)[:1048576]
    with (root / 'job.jsonl').open('w') as stream:
        stream.write(prefix)
        for _ in range(16):
            stream.write(block)
        stream.write('"}\n{"name":"smoke","state":"ok"}\n')
    first = prefix + block[:24]
    python = shlex.join([sys.executable, '-S', str(ROOT / 'cops.py')])
    commands = {}
    for label, terms in [('one', ['failed']), ('three', ['failed', 'compile', 'unit-tests'])]:
        samples = []
        for term in terms:
            i = first.index(term)
            start = ('…' if i > 24 else '') + first[max(0, i - 24):i + 24]
            samples.append(f'1 match\n1:{i + 1}:{start}…\n')
        call = '10 -cn1 -W24 failed job.jsonl'
        if len(terms) > 1:
            call = f"for q in {' '.join(terms)};do 10 -cn1 -W24 $q job.jsonl;done"
        commands[label + '_match'] = [(call, ''.join(samples).encode())]
        left = min(first.index(term) for term in terms) - 24
        right = max(first.index(term) + len(term) for term in terms) + 24
        sample = ('…' if left > 0 else '') + first[max(left, 0):right] + '…'
        counts = ' '.join(term + '=1' for term in terms)
        call = f"54 -W24 {','.join(terms)} job.jsonl"
        for key, launcher in [('hits', ''), ('python', python + ' ')]:
            commands[label + '_' + key] = [(launcher + call, f'{counts}\n1:{sample}\n'.encode())]
    return measure(root, commands)


def measure(root, commands):
    env = dict(PATH=str(root) + os.pathsep + os.environ['PATH'], HOME=str(root),
               LC_ALL='C', RIPGREP_CONFIG_PATH=os.devnull)
    runs = {key: [] for key in commands}
    for i in range(8):  # Warm up each arm once. Alternate order on the measured rounds.
        for key in reversed(commands) if i % 2 else commands:
            wall = cpu = peak = 0
            for call, expected in commands[key]:
                result = subprocess.run(['./measure', 'bash', '-eo', 'pipefail', '-c', call],
                                        cwd=root, env=env, capture_output=True, check=True, timeout=30)
                if result.stdout != expected or not result.stderr.startswith(b'\nCOPS-MEASURE '):
                    raise ValueError(f'unexpected result from {call}')
                elapsed, used, rss = map(int, result.stderr.split()[1:])
                wall += elapsed
                cpu += used
                peak = max(peak, rss)
            if i:
                runs[key].append((wall, cpu, peak))
    return {key: dict(zip(('wall_us', 'cpu_us', 'max_rss_kib'), map(median, zip(*rows))))
            for key, rows in runs.items()}


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        for command in ('10', '54'):
            (root / command).symlink_to(ROOT / 'build/cops')
        subprocess.run(['cc', '-O2', ROOT / 'benchmarks/resource_run.c', '-o', root / 'measure'], check=True)
        source = search(root, cases(root))
        lines = make_log(root)
        terms = ['WARN', 'ERROR', 'FAILED', 'missing']
        sparse = search(root, [('sync.log', terms, lines)])
        dense = search(root, [('sync.log', [*terms, 'INFO'], lines)])
        print(json.dumps(dict(inputs=REV, rounds=7, source=source, sparse=sparse, dense=dense, wide=wide(root)),
                         indent=2))
