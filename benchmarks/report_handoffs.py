"""Validate agents.py receipts and export counters only. Pass NAME REVISION RUN_DIRECTORY triples."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re

from agent_report import ARMS, summary


def attempts(folder):
    nested = [folder / name for name in ('first', 'second') if (folder / name).is_dir()]
    if nested and nested[0].name != 'first':
        raise ValueError('missing first attempt')
    for attempt in nested or [folder]:
        events = [json.loads(line) for line in (attempt / 'stdout.jsonl').read_bytes().splitlines()]
        if [e['type'] for e in events if e['type'].startswith('turn.')] != ['turn.started', 'turn.completed']:
            raise ValueError('expected one complete turn per attempt')
        usage, = [e['usage'] for e in events if e['type'] == 'turn.completed']
        yield {key: usage[key] for key in ('input_tokens', 'cached_input_tokens', 'output_tokens')}


def report(revision, root):
    if not re.fullmatch('[a-f0-9]{40}', revision):
        raise ValueError('provide the full source revision')
    raw = (root / 'plan.json').read_bytes()
    plan = json.loads(raw)
    records = [json.loads(line) for line in (root / 'results.jsonl').read_bytes().splitlines()]
    rows = summary(plan, records)['rows']
    checked = []
    for row in rows:
        folder = root / 'pairs' / f"{row['pair']:05d}" / str(row['position'])
        if not row['launched'] or not row['usage_complete'] or row['baseline_leakage']:
            raise ValueError('missing run, incomplete usage or control leakage')
        if row['arm'] == 'control' and row['baseline_leakage'] is not False:
            raise ValueError('unverified control isolation')
        starts = list(attempts(folder))
        usage = {key: sum(a[key] for a in starts) for key in starts[0]}
        if (any(row[k] != v for k, v in usage.items()) or not usage['input_tokens']
                or usage['input_tokens'] < usage['cached_input_tokens']
                or row['total_tokens'] != usage['input_tokens'] + usage['output_tokens']):
            raise ValueError('usage differs from recorded provider totals')
        prep = folder / 'preparation.json'
        seconds = json.loads(prep.read_bytes())['seconds'] if prep.exists() else 0
        checked.append(dict(pair=row['pair'], task=row['task'], seed=row['seed'], position=row['position'],
                            arm=row['arm'], status=row['status'], correct=row['correct'], attempts=len(starts),
                            **usage, total_tokens=row['total_tokens'], tool_calls=row['tool_calls'],
                            cops_commands=row['cops_commands'], run_seconds=round(row['wall_seconds'], 6),
                            separate_prep_seconds=round(seconds, 6)))
    totals = {}
    for arm in ARMS:
        group = [r for r in checked if r['arm'] == arm]
        summed = {k: sum(r[k] for r in group) for k in ('correct', 'attempts', *usage, 'total_tokens',
                                                        'tool_calls', 'cops_commands')}
        summed['uncached_plus_output'] = summed['total_tokens'] - summed['cached_input_tokens']
        summed['seconds'] = round(sum(r['run_seconds'] + r['separate_prep_seconds'] for r in group), 6)
        totals[arm] = summed
    return dict(revision=revision, plan_sha256=sha256(raw).hexdigest(), model=plan['model'], effort=plan['effort'],
                order_seed=plan['order_seed'], timeout=plan['timeout'], totals=totals, rows=checked)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('runs', nargs='+')
    args = parser.parse_args()
    if len(args.runs) % 3 or len(set(args.runs[::3])) != len(args.runs[::3]):
        parser.error('expected unique NAME REVISION RUN_DIRECTORY triples')
    print(json.dumps({name: report(rev, Path(path)) for name, rev, path in
                      zip(args.runs[::3], args.runs[1::3], args.runs[2::3])}, indent=2))
