"""Measure three file-scoped searches on the python-dotenv v1.0.1 tree."""
import argparse
from pathlib import Path
import json
import os
import statistics
import subprocess
import tarfile
import tempfile
import time

import tiktoken


REV = 'd6c0b9638349a7dd605d60ee555ff60421c1a594'
CASES = [
    ('content', "rg -n -g '*.py' -g '!tests/**' 'def .*env' src tests",
     "10 -g '*.py' -g '!tests/**' 'def .*env' src tests"),
    ('hidden_files', "rg --files --hidden -g '*.yml' -g '!.git/**'",
     "21 --hidden -g '*.yml' -g '!.git/**'"),
    ('bounded_batch', "git status --short; rg -n -g '*.py' 'def ' src | head -n 8",
     "git status --short; 10 -n8 -g '*.py' 'def ' src"),
]


def shell(script, cwd, env):
    start = time.monotonic_ns()
    result = subprocess.run(['/bin/bash', '-c', script], cwd=cwd, env=env,
                            capture_output=True, check=True)
    return result.stdout, (time.monotonic_ns() - start) / 1e6


def measure(repo, binary, repeat):
    enc = tiktoken.get_encoding('o200k_base')
    with tempfile.TemporaryDirectory(prefix='search-filters-') as directory:
        scratch = Path(directory)
        work = scratch / 'work'
        work.mkdir()
        # The inputs are taken from a pinned Git object regardless of local edits.
        with tempfile.TemporaryFile() as archive:
            subprocess.run(['git', '-C', repo, 'archive', REV], stdout=archive, check=True)
            archive.seek(0)
            with tarfile.open(fileobj=archive) as files:
                files.extractall(work, filter='data')
        subprocess.run(['git', 'init', '-q'], cwd=work, check=True)
        subprocess.run(['git', 'add', '.'], cwd=work, check=True)
        subprocess.run(['git', '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                        'commit', '-qm', 'Fixture'], cwd=work, check=True)
        (work / 'pending.txt').write_text('pending\n')
        for alias in ('10', '21'):
            (scratch / alias).symlink_to(binary)
        env = dict(os.environ, PATH=str(scratch) + os.pathsep + os.environ['PATH'], LC_ALL='C')
        env.pop('RIPGREP_CONFIG_PATH', None)
        results = {}
        for name, old, new in CASES:
            ms = [[], []]
            bodies = [None, None]
            for iteration in range(repeat):
                calls = [(0, old), (1, new)]
                for side, script in reversed(calls) if iteration % 2 else calls:
                    body, elapsed = shell(script, work, env)
                    if bodies[side] is None:
                        bodies[side] = body
                    if body != bodies[side]:
                        raise ValueError('Run on a single CPU for repeatable ripgrep traversal order')
                    ms[side].append(elapsed)
            if name == 'hidden_files':
                assert bodies[0] == bodies[1]
            else:
                raw, compact = bodies
                if name == 'bounded_batch':
                    prefix = b'?? pending.txt\n'
                    assert raw.startswith(prefix) and compact.startswith(prefix)
                    raw, compact = raw[len(prefix):], compact[len(prefix):]
                expanded = []
                current = None
                for line in compact.splitlines():
                    number, sep, source = line.partition(b':')
                    if sep and number.isdigit():
                        expanded.append(current + b':' + number + b':' + source)
                    else:
                        current = line
                assert expanded == raw.splitlines()
            def count(s):
                return len(enc.encode_ordinary(s if isinstance(s, str) else s.decode()))
            results[name] = dict(command_tokens=[count(old), count(new)],
                                 output_tokens=[count(x) for x in bodies],
                                 elapsed_median_ms=[round(statistics.median(x), 3) for x in ms])
        return results


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('dotenv', type=Path)
    ap.add_argument('binary', type=Path)
    ap.add_argument('--repeat', type=int, default=21)
    args = ap.parse_args()
    if args.repeat < 1:
        ap.error('--repeat must be positive')
    original = os.sched_getaffinity(0)
    os.sched_setaffinity(0, {min(original)})
    print(json.dumps(measure(args.dotenv.resolve(), args.binary.resolve(strict=True), args.repeat), indent=2))
