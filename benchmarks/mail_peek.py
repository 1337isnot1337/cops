"""Compare read-only inbox polls in a bound session. Print aggregate costs only."""
import argparse
import json
import shlex
import statistics
import subprocess
import time

import tiktoken


def peek(binary, args):
    start = time.perf_counter_ns()
    out = subprocess.run([binary, *args], capture_output=True, check=True).stdout
    return out, (time.perf_counter_ns() - start) / 1e6


def measure(args, initial, cutoff, encoders):
    cmds = {'full': ['170', str(args.limit)], 'incremental': ['170', f'@{cutoff}', str(args.limit)]}
    samples = {arm: [] for arm in cmds}
    for i in range(args.samples):
        pair = {}
        for arm in (list(cmds) if i % 2 == 0 else reversed(cmds)):
            pair[arm] = peek(args.binary, cmds[arm])
        full, subset = (pair[arm][0] for arm in cmds)
        expected = b''.join(line for line in full.splitlines(keepends=True)
                            if int(line.split(b'\t', 1)[0]) > cutoff)
        if subset != expected or full != initial:
            raise ValueError('inbox changed during comparison; repeat with a stable page')
        for arm, (out, ms) in pair.items():
            tokens = {n: [len(enc.encode_ordinary(shlex.join(cmds[arm]))),
                          len(enc.encode_ordinary(out.decode()))] for n, enc in encoders.items()}
            samples[arm].append((len(out.splitlines()), ms, tokens))
    result = {}
    for arm, runs in samples.items():
        result[arm] = {'headers': runs[0][0], 'median_ms': round(statistics.median(x[1] for x in runs), 2),
                       'command_and_stdout_tokens': runs[0][2]}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--binary', default='cops')
    parser.add_argument('--limit', default=10, type=int)
    parser.add_argument('--samples', default=9, type=int)
    args = parser.parse_args()
    if args.limit < 3 or args.samples < 1:
        parser.error('need limit >= 3 and samples >= 1')
    initial, _ = peek(args.binary, ['170', str(args.limit)])
    ids = sorted((int(line.split(b'\t', 1)[0]) for line in initial.splitlines()), reverse=True)
    if len(set(ids)) < 3:
        parser.error('need three recent unread headers to measure partial and unchanged pages')
    encoders = {n: tiktoken.get_encoding(n) for n in ('o200k_base', 'cl100k_base')}
    result = {label: measure(args, initial, mark, encoders)
              for label, mark in [('unchanged', ids[0]), ('one_new', ids[1]), ('two_new', ids[2])]}
    print(json.dumps({'limit': args.limit, 'samples_per_arm': args.samples, 'cases': result}, indent=2))


if __name__ == '__main__':
    main()
