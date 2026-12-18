"""Replay source ranges from six paired coding tasks, including failed reads.

Count the first display and, separately, a full recovery of every omitted row.
The benchmark runs only this CLI on literal public checkout paths.
"""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from workflow_tokens import measure, tokenizers

ROOT = Path(__file__).resolve().parents[1]
# Literal 114 ranges over files in abed89c. Keep out-of-range requests.
QUERIES = """
benchmarks/tokens.py:1-100 benchmarks/warm_workflows.py:1-75
cops.py:1-32 benchmarks/source_ranges.py:1-56
tests/test_benchmark_attempt_usage.py:1-46
cops.py:1090-1115
pyproject.toml:1-44
cops_reads.py:1-44,71-86,107-219 cops_lookup.py:1-53,141-211,284-401
cops_tables.py:1-165 tests/test_tables.py:1-165
native/passages.inc:1-110,209-325 tests/test_passages.py:1-127
native/cops.c:1-53,126-144,200-217,416-428,528-546 native/fs_scan.inc:87-135 cops.py:891-903
native/lookup.inc:1-64,151-159 native/cops.c:511-527,922-953 cops.py:892-903
native/cops.c:54-84,1178-1206 native/save.inc:1-99
benchmarks/agent_adapter.py:270-308 benchmarks/agent_report.py:1-69 tests/test_benchmark_attempt_usage.py:1-29
benchmarks/AGENT_TRIALS.md:101-110 benchmarks/agent_report.py:71-117
""".strip().splitlines()


def invoke(root, env, args, steps=None):
    result = subprocess.run([sys.executable, ROOT / 'cops.py', *args], cwd=root, env=env,
                            capture_output=True, timeout=30)
    if result.returncode not in (0, 2) or b'Traceback' in result.stderr:
        raise RuntimeError((args, result.stderr))
    if steps is not None:
        steps.append(dict(command=' '.join(args), stdout=result.stdout.decode(), stderr=result.stderr.decode()))
    return result


def recover(root, env, args):
    result = invoke(root, env, ['614', '-p3', *args])
    blocks = json.loads(result.stdout)['blocks']
    missing = {}
    visible = {}
    for block in blocks:
        path = block['path']
        for n, line in enumerate(block['lines'], block['first']):
            visible[path, n] = line
        if 'omitted' in block:
            start, stop = block['omitted']
            missing.setdefault(path, []).append(f'{start}-{stop}')
    extra = [f'{name}:{",".join(spans)}' for name, spans in missing.items()]
    if extra:
        for block in json.loads(invoke(root, env, ['614', '-C0', *extra]).stdout)['blocks']:
            for n, line in enumerate(block['lines'], block['first']):
                visible[block['path'], n] = line
    full = json.loads(invoke(root, env, ['614', '-C0', *args]).stdout)['blocks']
    expected = {(b['path'], n): line for b in full for n, line in enumerate(b['lines'], b['first'])}
    if expected != visible:
        raise ValueError(f'incomplete recovery for {args}')
    return extra


def spill_reads(steps):
    """Charge the advertised tail command and every byte beyond the preview."""
    reads = []
    for step in steps:
        match = re.search(r'Rest: tail -c\+(\d+) FILE\]\nFull text: (.+)\n\Z', step['stdout'])
        if not match:
            continue
        offset, path = match.groups()
        data = Path(path).read_bytes()
        if not step['stdout'].encode().startswith(data[:int(offset) - 1]):
            raise ValueError('unexpected artifact boundary')
        # Keep temporary path randomness out of token counts.
        label = '/tmp/run/cops/output/text-00000000.txt'
        step['stdout'] = step['stdout'][:match.start(2)] + label + '\n'
        reads.append(dict(command=f'tail -c+{offset} {label}',
                          stdout=data[int(offset) - 1:].decode(), stderr=''))
    return reads


def replay(root, tmp):
    env = dict(os.environ, XDG_STATE_HOME=tmp, PYTHONDONTWRITEBYTECODE='1', NO_COLOR='1')
    encoders = tokenizers()
    if len(encoders) != 2:
        raise SystemExit('install tiktoken and cache both vocabularies first')
    runs = {}
    for mode in ('-C0', '-p3'):
        steps, recoveries = [], []
        for query in QUERIES:
            args = query.split()
            result = invoke(root, env, ['114', mode, *args], steps)
            if mode == '-p3':
                extra = recover(root, env, args)
                if extra:
                    invoke(root, env, ['114', '-C0', *extra], recoveries)
            elif not result.stdout:
                raise ValueError(query)
        initial = spill_reads(steps)
        tails = initial + spill_reads(recoveries)
        runs[mode] = dict(first=measure(steps, encoders), followups=measure(recoveries, encoders),
                          all_reads=measure(steps + recoveries + tails, encoders),
                          requests=len(steps), followup_requests=len(recoveries),
                          spills=len(initial), tail_requests=len(tails))
    return runs


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('checkout', type=Path, help='public COPS source at abed89c')
    options = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        print(json.dumps(replay(options.checkout.resolve(), tmp), indent=2))
