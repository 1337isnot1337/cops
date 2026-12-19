"""Replay a complete set of maintenance runs. All deltas are (cops / stock - 1)."""
import argparse
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLAN = json.loads((HERE / 'plan.json').read_text())


def totals(rows):
    data = {k: sum(r[k] for r in rows) for k in (
        'input', 'cached', 'output', 'tool_calls', 'shell_calls', 'dispatches', 'updates',
        'pytest', 'compact', 'seconds', 'upstream', 'acceptance', 'turns')}
    data['seconds'] = round(data['seconds'], 3)
    data['both'] = sum(r['upstream'] and r['acceptance'] for r in rows)
    data['total'] = data['input'] + data['output']
    data['plain'] = data['input'] - data['cached']
    data['excluding'] = data['plain'] + data['output']
    # Keep comparisons exact in fortieths of one plain input token.
    for weight in (1, 2):
        data['weighted' + str(weight)] = 40 * (data['plain'] + 5 * data['output']) + weight * data['cached']
    return data


def validate(rows, projects):
    expected = {(p, n): policy for p in projects for n, policy in enumerate(PLAN['order'], 1)}
    for row in rows:
        if expected.pop((row['project'], row['ordinal']), None) != row['policy']:
            raise ValueError('unexpected project, order or duplicate run')
        if row['turns'] != PLAN['turns'] or not 0 <= row['cached'] <= row['input'] or row['output'] <= 0:
            raise ValueError('invalid usage or incomplete session')
        if not 0 <= row['edits'] + row['shell_calls'] <= row['tool_calls']:
            raise ValueError('inconsistent tool counts')
        if row['policy'] == 'stock' and (row['dispatches'] or row['compact']):
            raise ValueError('unexpected feature use in control')
    if expected:
        raise ValueError('missing planned runs')


def replay(rows, policy):
    # Only counters. The generated turn aggregates a complete five-request session.
    for r in rows:
        if r['policy'] != policy:
            continue
        name = r['project'] + '-' + str(r['ordinal'])
        print(json.dumps(dict(type='thread.started', thread_id=name)))
        print(json.dumps(dict(type='turn.started')))
        other = r['tool_calls'] - r['shell_calls'] - r['edits']
        for kind, count in [('command_execution', r['shell_calls']), ('file_change', r['edits']),
                            ('tool_call', other)]:
            for i in range(count):
                print(json.dumps(dict(type='item.completed', item=dict(type=kind, id=kind + str(i)))))
        usage = dict(input_tokens=r['input'], cached_input_tokens=r['cached'], output_tokens=r['output'])
        print(json.dumps(dict(type='turn.completed', usage=usage)))


def compare(rows):
    before, after = [totals([r for r in rows if r['policy'] == name]) for name in ('stock', 'cops')]
    return {k: [before[k], after[k], round(100 * (after[k] - before[k]) / before[k], 2) if before[k] else None]
            for k in before}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('results', type=Path, nargs='?', default=HERE / 'results.jsonl')
    parser.add_argument('--project', choices=PLAN['projects'])
    parser.add_argument('--replay', choices=['stock', 'cops'])
    options = parser.parse_args()
    projects = [options.project] if options.project else list(PLAN['projects'])
    rows = [json.loads(line) for line in options.results.read_text().splitlines()]
    if options.project:
        rows = [r for r in rows if r['project'] == options.project]
    validate(rows, projects)
    if options.replay:
        replay(rows, options.replay)
        return
    for p in projects:
        print(p, json.dumps(compare([r for r in rows if r['project'] == p])))
    print('pooled', json.dumps(compare(rows)))


if __name__ == '__main__':
    main()
