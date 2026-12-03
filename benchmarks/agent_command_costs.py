"""Compare fixed local commands on seeded batch_status and crash_trace workspaces.

Run make first. Requires tiktoken, awk, jq, cat and uniq. Supply --strace to count
all child processes in an untimed replay. The timed children execute argv directly.
Token counts cover shell-quoted command text and the two output streams.
Timing includes subprocess startup and output collection, excluding response
interpretation, grading, and model or tool-service latency.
"""
import argparse
import json
import math
import os
from pathlib import Path
import re
import shlex
import statistics
import subprocess
import tempfile
import time

import tiktoken

from agent_tasks import build, grade

ROOT = Path(__file__).resolve().parents[1]
FIELDS = ('run', 'status', 'ledger.committed.partition', 'rows.attempted')
ROUTES = {'crash_trace': ('uniq', 'awk', 'cops'), 'batch_status': ('cat', 'jq', 'cops')}


def batch(route, run):
    # All routes see the same snapshot rules and the active ID before selecting a file.
    discovery = run('cat', 'OPERATIONS.md', 'dispatch.json')
    dispatch = json.loads(discovery[discovery.index('\n{') + 1:])
    path = f"runs/{dispatch['active']}/result.json"
    if route == 'cops':
        selected = run('3', path, *FIELDS)
        fields = [json.loads(line.split(': ', 1)[1]) for line in selected.splitlines()]
    elif route == 'jq':
        fields = json.loads(run('jq', '-c', '[' + ','.join('.' + k for k in FIELDS) + ']', path))
    else:
        value = json.loads(run('cat', path))
        fields = [value['run'], value['status'], value['ledger']['committed']['partition'],
                  value['rows']['attempted']]
    return dict(zip(('run', 'status', 'last_committed', 'attempted_rows'), fields, strict=True))


def frame_answer(frame, headline, retries):
    location = re.fullmatch(r'  File "(.*)", line (\d+), in (.*)', frame)
    if not location:
        raise ValueError('missing traceback frame')
    return dict(file=location[1], line=int(location[2]), function=location[3],
                exception=headline, retries=retries)


def crash(route, run):
    if route == 'awk':
        script = ('/^Traceback/{n=(p~/^WARN retry/?c:0)} /^  File /{f=$0} '
                  '/^[[:alnum:]_.]+:/{e=$0} {c=($0==p?c+1:1);p=$0} END{print n;print f;print e}')
        count, frame, headline = run('awk', script, 'logs/worker.log').splitlines()
        return frame_answer(frame, headline, int(count))
    rows = []
    if route == 'cops':
        for line in run('24', 'logs/worker.log').splitlines():
            span, text = line.split('\t', 1)
            first, sep, last = span.partition('-')
            rows.append((int(last) - int(first) + 1 if sep else 1, text))
    else:
        for line in run('uniq', '-c', 'logs/worker.log').splitlines():
            parts = re.fullmatch(r'\s*(\d+) (.*)', line)
            rows.append((int(parts[1]), parts[2]))
    header = max(i for i, (_, text) in enumerate(rows) if text == 'Traceback (most recent call last):')
    retries, notice = rows[header - 1]
    if not notice.startswith('WARN retry '):
        raise ValueError('expected retry notices immediately before traceback')
    frame = None
    for _, text in rows[header + 1:]:
        if text.startswith('  File "'):
            frame = text
        elif frame and text and not text[0].isspace():
            return frame_answer(frame, text, retries)
    raise ValueError('missing traceback frame or headline')


def replay(task, route, root, seed, env, tracer=None):
    records = []
    elapsed_ns = processes = 0

    def run(*argv):
        nonlocal elapsed_ns, processes
        command = argv
        if tracer:
            exe, log = tracer
            command = (exe, '-f', '-qq', '-e', 'trace=%process', '-o', log, '--', *argv)
        start = time.perf_counter_ns()
        proc = subprocess.run(command, cwd=root, env=env, capture_output=True, timeout=10, check=True)
        elapsed_ns += time.perf_counter_ns() - start
        records.append((shlex.join(argv), proc.stdout.decode(), proc.stderr.decode()))
        if tracer:
            # Count each directly started program plus successful descendant process creations.
            processes += 1 + sum(1 for line in log.read_text().splitlines()
                                 if re.search(r'\b(?:clone3?|fork|vfork)\(', line)
                                 and 'CLONE_THREAD' not in line and re.search(r'= [1-9]\d*$', line))
        return records[-1][1]

    answer = (batch if task == 'batch_status' else crash)(route, run)
    passed, reason = grade(task, root, json.dumps(answer), seed=seed)
    if not passed:
        raise ValueError(f'{task}/{seed}/{route}: {reason}')
    return records, answer, elapsed_ns / 1e6, processes


def benchmark(task, seed, root, env, args, encoder):
    build(task, root, seed)
    routes = ROUTES[task]
    samples = {route: [] for route in routes}
    baseline = {}
    for i in range(args.runs + len(routes)):
        # One untimed cycle in every start position. Rotate positions throughout timing.
        offset = i % len(routes)
        for route in routes[offset:] + routes[:offset]:
            records, answer, ms, _ = replay(task, route, root, seed, env)
            if route not in baseline:
                baseline[route] = (records, answer)
            if baseline[route] != (records, answer):
                raise ValueError(f'{task}/{seed}/{route}: transcript changed')
            if i >= len(routes):
                samples[route].append(ms)
    print(f'{task}/{seed} answer={json.dumps(answer, sort_keys=True, separators=(",", ":"))}')
    for route in routes:
        records, answer = baseline[route]
        processes = '?'
        if args.strace:
            traced, traced_answer, _, processes = replay(task, route, root, seed, env,
                                                         (args.strace, root.parent / 'process.trace'))
            if (traced, traced_answer) != (records, answer):
                raise ValueError('traced transcript changed')
        counts = [sum(len(encoder.encode(text, disallowed_special=())) for text in stream)
                  for stream in zip(*records)]
        costs = sorted(samples[route])
        p95 = costs[math.ceil(.95 * len(costs)) - 1]
        print(f'  {route:4} {len(records):>5} {str(processes):>9} {counts[0]:>7} {sum(counts[1:]):>8}'
              f' {statistics.median(costs):>8.3f} {p95:>8.3f}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seeds', nargs='+', type=int, default=[17, 41])
    parser.add_argument('--runs', type=int, default=15, help='timed runs per route per seed')
    parser.add_argument('--encoding', default='o200k_base')
    parser.add_argument('--strace', metavar='EXE', help='trace process counts separately, outside timing')
    args = parser.parse_args()
    if args.runs < 1 or len(set(args.seeds)) != len(args.seeds):
        parser.error('use at least one run and distinct seeds')
    encoder = tiktoken.get_encoding(args.encoding)
    binary = ROOT / 'build/cops'
    native = subprocess.check_output([binary, '--native-ids'], text=True).split()
    if not {'3', '24'} <= set(native):
        parser.error('build native command IDs 3 and 24 with make and Jansson')
    with tempfile.TemporaryDirectory() as temp:
        base = Path(temp)
        tools = base / 'tools'
        tools.mkdir()
        for name in ('3', '24'):
            (tools / name).symlink_to(binary)
        env = {**os.environ, 'PATH': str(tools) + os.pathsep + os.defpath, 'LC_ALL': 'C'}
        print(f'{args.runs} timed runs per route and seed; command and output tokens use {args.encoding}.')
        print('  arm  calls processes cmd-tok  out-tok   p50-ms   p95-ms')
        for task in ROUTES:
            for seed in args.seeds:
                benchmark(task, seed, base / f'{task}-{seed}', env, args, encoder)


if __name__ == '__main__':
    main()
