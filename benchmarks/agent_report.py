"""Compare the planned control/treatment pairs in a fresh-session benchmark directory."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
import re
from statistics import median


ARMS = ('control', 'treatment')
COUNTS = ('input_tokens', 'cached_input_tokens', 'uncached_input_tokens', 'output_tokens',
          'total_tokens', 'tool_calls', 'command_count', 'successful_shell_calls', 'cops_commands')
FLAGS = ('answer_correct', 'correct', 'baseline_leakage', 'launched', 'usage_complete')
STATUSES = {'finished', 'incomplete', 'runner_error', 'process_error', 'timeout', 'interrupted'}
METRICS = ('total_tokens', 'cached_input_tokens', 'output_tokens', 'wall_seconds', 'correct')


def public_row(plan, pair, position, raw):
    arm = pair['arms'][position - 1]
    row = dict(pair=pair['pair'], task=pair['task'], seed=pair['seed'], position=position, arm=arm)
    if raw is not None:
        if any(raw.get(k) != v or type(raw.get(k)) is not type(v) for k, v in row.items()):
            raise ValueError('result does not match its planned pair, task, seed, position and arm')
        if any(raw.get(k) != plan[k] for k in ('model', 'effort')):
            raise ValueError('result does not match its planned model and effort')
        if raw.get('status') not in STATUSES:
            raise ValueError('unknown run status')
    row['status'] = 'missing' if raw is None else raw['status']
    values = raw or {}
    for field in COUNTS:
        value = values.get(field)
        if value is not None and (type(value) is not int or value < 0):
            raise ValueError(f'invalid {field}')
        row[field] = value
    for field in FLAGS:
        value = values.get(field)
        if value is not None and type(value) is not bool:
            raise ValueError(f'invalid {field}')
        row[field] = value
    wall = values.get('wall_seconds')
    if wall is not None and (type(wall) not in (int, float) or not math.isfinite(wall) or wall < 0):
        raise ValueError('invalid wall_seconds')
    row['wall_seconds'] = wall
    inp, cached, uncached, output, total = (row[k] for k in COUNTS[:5])
    if inp is not None and cached is not None:
        if cached > inp or (uncached is not None and uncached != inp - cached):
            raise ValueError('inconsistent input token counters')
    if None not in (inp, output, total) and total != inp + output:
        raise ValueError('total tokens must equal input plus output, including cached input once')
    return row


def paired_metric(pairs, key):
    observed = [(c[key], t[key]) for c, t in pairs if c[key] is not None and t[key] is not None]
    differences = [t - c for c, t in observed]
    return dict(pairs=len(observed), control_sum=sum(c for c, _ in observed) if observed else None,
                treatment_sum=sum(t for _, t in observed) if observed else None,
                median_difference=median(differences) if observed else None,
                treatment_lower=sum(d < 0 for d in differences), tied=differences.count(0),
                treatment_higher=sum(d > 0 for d in differences))


def summary(plan, records):
    rows_by_key = {}
    for raw in records:
        key = (raw['pair'], raw['arm'])
        if key in rows_by_key:
            raise ValueError('duplicate arm record')
        rows_by_key[key] = raw
    pairs, rows = [], []
    pair_ids, task_seeds = set(), set()
    for pair in plan['pairs']:
        number, task, seed = pair['pair'], pair['task'], pair['seed']
        if (type(number) is not int or number <= 0 or type(seed) is not int or
                not isinstance(task, str) or not re.fullmatch(r'[A-Za-z0-9_-]+', task) or
                sorted(pair['arms']) != sorted(ARMS) or number in pair_ids or (task, seed) in task_seeds):
            raise ValueError('invalid or duplicate planned pair')
        pair_ids.add(number)
        task_seeds.add((task, seed))
        arms = {}
        for pos, arm in enumerate(pair['arms'], 1):
            result = public_row(plan, pair, pos, rows_by_key.pop((number, arm), None))
            arms[arm] = result
            rows.append(result)
        pairs.append((arms['control'], arms['treatment']))
    if rows_by_key:
        raise ValueError('result found outside planned cohort')
    arm_totals = {}
    for arm in ARMS:
        which = [r for r in rows if r['arm'] == arm]
        counts = [r['cops_commands'] for r in which if r['cops_commands'] is not None]
        tokens = [r['total_tokens'] for r in which if r['total_tokens'] is not None]
        successes = sum(r['correct'] is True for r in which)
        known = sum(r['correct'] is not None for r in which)
        arm_totals[arm] = dict(statuses=dict(Counter(r['status'] for r in which)),
                               successes=successes, success_observed=known,
                               token_observed=len(tokens), observed_token_sum=sum(tokens) if tokens else None,
                               tokens_per_success=(sum(tokens) / successes if successes and
                                                   len(tokens) == known == len(which) else None),
                               cops_used=sum(n > 0 for n in counts), cops_observed=len(counts),
                               leakage=sum(r['baseline_leakage'] is True for r in which),
                               leakage_observed=sum(r['baseline_leakage'] is not None for r in which))
    return dict(model=plan['model'], effort=plan['effort'], planned_pairs=len(pairs), arms=arm_totals,
                metrics={k: paired_metric(pairs, k) for k in METRICS}, rows=rows)


def number(value):
    if value is None:
        return '—'
    if type(value) is float:
        return f'{value:.2f}'.rstrip('0').rstrip('.')
    return str(value)


def print_report(report):
    count = report['planned_pairs']
    print(f"{count} planned pairs with {report['model']} at {report['effort']} effort. "
          "Differences are treatment minus control.")
    print('\nTask | Seed | First | Tokens C/T | Cached C/T | Output C/T | Seconds C/T | Outcome C/T | cops calls C/T')
    print('---|---:|---|---:|---:|---:|---:|---|---:')
    rows = report['rows']
    for i in range(0, len(rows), 2):
        first, second = rows[i:i+2]
        control, treatment = (first, second) if first['arm'] == 'control' else (second, first)
        metrics = [number(control[k]) + '/' + number(treatment[k]) for k in METRICS[:4]]
        outcomes = '/'.join(('pass' if r['correct'] else 'fail' if r['correct'] is False else 'unknown')
                            if r['status'] == 'finished' else r['status'] for r in (control, treatment))
        calls = number(control['cops_commands']) + '/' + number(treatment['cops_commands'])
        print(' | '.join((first['task'], str(first['seed']), first['arm'], *metrics, outcomes, calls)))
    print('\nMetric | Paired observations | Control sum | Treatment sum | Median difference | T lower/tied/higher')
    print('---|---:|---:|---:|---:|---:')
    for key, data in report['metrics'].items():
        values = (key, f"{data['pairs']}/{count}", number(data['control_sum']), number(data['treatment_sum']),
                  number(data['median_difference']),
                  f"{data['treatment_lower']}/{data['tied']}/{data['treatment_higher']}")
        print(' | '.join(values))
    costs = report['metrics']['total_tokens']
    print(f"\nTreatment used fewer total tokens in {costs['treatment_lower']} paired runs, "
          f"the same in {costs['tied']}, and more in {costs['treatment_higher']}. "
          'Cached input is included in total tokens. Each metric includes failed runs when both values are observed.')
    for arm, data in report['arms'].items():
        statuses = ', '.join(f'{v} {k}' for k, v in sorted(data['statuses'].items()))
        leakage = (f" Baseline leakage in {data['leakage']}/{data['leakage_observed']} measured runs."
                   if arm == 'control' else '')
        print(f"{arm.capitalize()} passed {data['successes']}/{count} assigned tasks "
              f"({data['success_observed']} outcomes recorded), used cops in "
              f"{data['cops_used']}/{data['cops_observed']} measured runs. "
              f"Tokens per success {number(data['tokens_per_success'])}. Outcomes included {statuses}.{leakage}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', type=Path, help='directory containing plan.json and results.jsonl')
    parser.add_argument('--json', action='store_true', help='emit paired metrics and allowlisted public rows')
    args = parser.parse_args()
    try:
        plan = json.loads((args.run / 'plan.json').read_text(encoding='utf-8'))
        path = args.run / 'results.jsonl'
        lines = path.read_text(encoding='utf-8').splitlines() if path.exists() else []
        result = summary(plan, (json.loads(line) for line in lines))
    except OSError as exc:
        parser.exit(2, f'Could not read benchmark inputs ({exc.strerror})\n')
    except (ValueError, KeyError, TypeError) as exc:
        parser.exit(2, f'Invalid benchmark inputs ({exc})\n')
    if args.json:
        print(json.dumps(result, ensure_ascii=False, separators=(',', ':'), allow_nan=False))
    else:
        print_report(result)


if __name__ == '__main__':
    main()
