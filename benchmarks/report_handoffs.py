"""Validate agents.py receipts and export counters only. Pass NAME REVISION RUN_DIRECTORY triples."""
import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import subprocess

if __package__:
    from .agent_report import ARMS, summary
else:
    from agent_report import ARMS, summary


RUNS = {
    'optional': ('agent_lookup_task', 'agent_adapter', 'lookup_primer.txt'),
    'prepared': ('agent_lookup_task', 'lookup_packets', 'lookup_primer.txt'),
    'edit': ('agent_maintenance_task', 'agent_maintenance_task', 'maintenance_primer.txt'),
    'checked': ('maintenance_proposals', 'maintenance_proposals', 'maintenance_primer.txt'),
    'coverage': ('maintenance_coverage', 'maintenance_coverage', 'maintenance_primer.txt'),
    'click': ('maintenance_click', 'maintenance_click', 'maintenance_primer.txt'),
}


def verify_sources(name, revision, plan):
    if name not in RUNS or not re.fullmatch('[a-f0-9]{40}', revision):
        raise ValueError('provide a known study and its full source revision')
    tasks, adapter, primer = RUNS[name]
    files = dict(runner='agents.py', tasks=tasks + '.py', adapter=adapter + '.py', primer=primer)
    hashes = {}
    for field, filename in files.items():
        data = subprocess.check_output(['git', '--no-replace-objects', 'show',
                                        f'{revision}:benchmarks/{filename}'],
                                       cwd=Path(__file__).resolve().parent, timeout=10)
        hashes[field] = sha256(data).hexdigest()
    if (hashes != {**plan['source_sha256'], 'primer': plan['primer_sha256']}
            or sha256(plan['primer'].encode()).hexdigest() != hashes['primer']):
        raise ValueError('benchmark revision does not match the recorded plan')
    return files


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


def report(name, revision, root):
    raw = (root / 'plan.json').read_bytes()
    plan = json.loads(raw)
    files = verify_sources(name, revision, plan)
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
        if prep.exists() != (name in ('prepared', 'edit') and row['arm'] == 'treatment'):
            raise ValueError('missing or unexpected separate preparation record')
        seconds = json.loads(prep.read_bytes())['seconds'] if prep.exists() else 0
        if not math.isfinite(seconds) or seconds < 0:
            raise ValueError('invalid preparation time')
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
    return dict(revision=revision, files=files, plan_sha256=sha256(raw).hexdigest(),
                model=plan['model'], effort=plan['effort'],
                order_seed=plan['order_seed'], timeout=plan['timeout'], totals=totals, rows=checked)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('runs', nargs='+')
    args = parser.parse_args()
    if len(args.runs) % 3 or len(set(args.runs[::3])) != len(args.runs[::3]):
        parser.error('expected unique NAME REVISION RUN_DIRECTORY triples')
    print(json.dumps({name: report(name, rev, Path(path)) for name, rev, path in
                      zip(args.runs[::3], args.runs[1::3], args.runs[2::3])}, indent=2))
