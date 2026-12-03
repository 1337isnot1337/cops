"""Benchmark four equivalent argv forms for ordered, disjoint physical line ranges.

Pass --tomlkit with a checkout of python-poetry/tomlkit at
29c31d2d08f6e6070345e07c8e0a0b9bb8a2ed85 for three public source examples.
Synthetic cases run independently. --tokens also prices complete shell spellings.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import random
import shlex
import shutil
import statistics
import subprocess
import tempfile
import time

PINNED = (
    ('tomlkit/items.py', 'badacf61430f529868c84ded8de3225a07afc703430884aba8b55d106ea9ad66', ((116, 205), (1680, 1720))),
    ('tests/test_items.py', 'a0846ad61d2d8365849c78a4f235e4e87b94babeb963973db243a539bf6f1e8e', ((1, 38), (150, 190))),
    ('tomlkit/container.py', '274497db9b4be5d1f92fc0272eef7188079eca3b4eebe09a2e2922fdc5988497', ((660, 715), (815, 845))),
)


def commands(name, spans):
    expr = ';'.join(f'{a},{b}p' for a, b in spans)
    return {
        'sed': ['sed', '-n', expr, name],
        'sed_q': ['sed', '-n', expr + f';{spans[-1][1]}q', name],
        'repeated': ['r', *(v for a, b in spans for v in (name, str(a), str(b)))],
        'same_file': ['r', name, *(f'{a}-{b}' for a, b in spans)],
    }


def oracle(path, spans):
    with path.open('rb') as source:
        return b''.join(line for i, line in enumerate(source, 1) if any(a <= i <= b for a, b in spans))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reader', type=Path, required=True)
    parser.add_argument('--tomlkit', type=Path)
    parser.add_argument('--rounds', type=int, default=24, help='positive multiple of four per method')
    parser.add_argument('--tokens', action='store_true', help='include o200k_base command tokens (tiktoken)')
    opt = parser.parse_args()
    if opt.rounds < 4 or opt.rounds % 4:
        parser.error('--rounds must be a positive multiple of four')
    bins = {'r': str(opt.reader.resolve(strict=True)), 'sed': shutil.which('sed')}
    env = {k: v for k, v in os.environ.items() if k != 'COPS_READ_SESSION'}
    env['LC_ALL'] = 'C'
    version = subprocess.check_output([bins['sed'], '--version'], env=env, text=True).splitlines()[0]
    if 'GNU sed' not in version:
        parser.error('GNU sed is required')
    command_text = {}
    results = {}
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        cases = []
        if opt.tomlkit:
            for name, digest, spans in PINNED:
                data = (opt.tomlkit / name).read_bytes()
                if hashlib.sha256(data).hexdigest() != digest:
                    raise ValueError(f'wrong public baseline file: {name}')
                (work / name).parent.mkdir(parents=True, exist_ok=True)
                (work / name).write_bytes(data)
                cases.append((name, name, spans))
        (work/'edge').write_bytes(b'one\r\n\x00\xff\n\n' + b'x'*70000 + b'\nunterminated')
        # Fixed width and distinct line numbers expose wrong offsets and let the OS warm its file cache.
        with (work/'large').open('wb') as out:
            for i in range(200000):
                out.write(f'{i:06} '.encode() + b'abcdefghijklmnopqrstuvwxyz0123456789' * 2 + b'\n')
        cases.extend([('byte_edges', 'edge', ((1, 2), (4, 9))),
                      ('large_early', 'large', ((10, 25), (70, 90))),
                      ('large_late', 'large', ((10500, 10619), (99000, 99085), (198000, 198040)))])
        def run(args, **kwargs):
            return subprocess.run([bins[args[0]], *args[1:]], cwd=work, env=env,
                                  capture_output=True, **kwargs)
        for label, name, spans in cases:
            expected = oracle(work/name, spans)
            cmds = commands(name, spans)
            timings = {key: [] for key in cmds}
            def sample(key, timeout=None):
                before = time.perf_counter_ns()
                result = run(cmds[key], timeout=timeout)
                elapsed = time.perf_counter_ns() - before
                if (result.returncode, result.stdout, result.stderr) != (0, expected, b''):
                    raise ValueError(f'{label}/{key}: exit or byte mismatch')
                return elapsed / 1000
            for key in cmds:
                sample(key, timeout=20)
            # A balanced Latin square places each method in each position once per block.
            keys = list(cmds)
            rng = random.Random(42)
            for _ in range(opt.rounds // 4):
                orders = [[keys[(i + j) % 4] for j in (0, 1, 3, 2)] for i in range(4)]
                rng.shuffle(orders)
                for order in orders:
                    for key in order:
                        timings[key].append(sample(key))
            summary = {'source_bytes': (work/name).stat().st_size, 'stdout_bytes': len(expected),
                       'stdout_sha256': hashlib.sha256(expected).hexdigest(),
                       'median_us': {k: round(statistics.median(v), 1) for k, v in timings.items()}}
            command_text[label] = {k: shlex.join(v) for k, v in cmds.items()}
            results[label] = summary
        pipe = commands('/dev/stdin', ((1, 2), (4, 9)))
        for key in ('sed', 'sed_q', 'same_file'):
            result = run(pipe[key], timeout=20, input=(work/'edge').read_bytes())
            if (result.returncode, result.stdout, result.stderr) != (0, oracle(work/'edge', ((1,2), (4,9))), b''):
                raise ValueError('finite pipe parity failed: ' + key)
        # sed without q consumes through EOF. Reopening the same pipe cannot replay its bytes.
        live = commands('/dev/stdin', ((1, 1), (3, 3)))
        for key in ('sed_q', 'same_file'):
            recv, send = os.pipe()
            try:
                os.write(send, b'one\ntwo\nthree\n')
                args = live[key]
                with subprocess.Popen([bins[args[0]], *args[1:]], stdin=recv, stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE, cwd=work, env=env) as child:
                    try:
                        out, err = child.communicate(timeout=3)
                    except subprocess.TimeoutExpired:
                        child.kill()
                        child.communicate()
                        raise ValueError(f'bounded read waited for EOF: {key}') from None
                    if (child.returncode, out, err) != (0, b'one\nthree\n', b''):
                        raise ValueError('held-open pipe parity failed: ' + key)
            finally:
                os.close(recv)
                os.close(send)
        missing = {key: run(args, timeout=20).returncode for key, args in commands('missing', ((1,2),(4,9))).items()}
        if missing != {'sed': 2, 'sed_q': 2, 'repeated': 1, 'same_file': 1}:
            raise ValueError(f'unexpected missing-file statuses: {missing}')
    if opt.tokens:
        # Loading the vocabulary before timing increases the cost of forking this process.
        import tiktoken
        enc = tiktoken.get_encoding('o200k_base')
        for label, spellings in command_text.items():
            results[label]['command_o200k'] = {k: len(enc.encode_ordinary(v)) for k, v in spellings.items()}
    print(json.dumps({'sed':version, 'rounds_per_method':opt.rounds, 'statistic':'warm-cache launch to captured exit/stdout/stderr, microseconds',
                      'subjects':results, 'finite_and_held_open_pipe_checked':True, 'missing_file_exit':missing}, indent=2))


if __name__ == '__main__':
    main()
