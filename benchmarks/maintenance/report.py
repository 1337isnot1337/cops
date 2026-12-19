"""Replay a complete set of maintenance runs. Compare stock to cops or the usual rule to batching."""
import argparse
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
PLAN = json.loads((HERE / 'plan.json').read_text())
COUNTERS = ('input', 'cached', 'output', 'tool_calls', 'shell_calls', 'dispatches', 'updates')
FIRST = ('first_input', 'first_cached', 'first_output')


def totals(rows):
    data = {k: sum(r[k] for r in rows) for k in COUNTERS}
    if 'turns' in rows[0]:
        for k in ('pytest', 'compact', 'seconds', 'upstream', 'acceptance', 'turns'):
            data[k] = sum(r[k] for r in rows)
        data['seconds'] = round(data['seconds'], 3)
        data['both'] = sum(r['upstream'] and r['acceptance'] for r in rows)
    data['total'] = data['input'] + data['output']
    data['plain'] = data['input'] - data['cached']
    data['excluding'] = data['plain'] + data['output']
    if 'first_input' in rows[0]:
        for key in FIRST:
            data[key] = sum(r[key] for r in rows)
        data['first_excluding'] = data['first_input'] - data['first_cached'] + data['first_output']
        data['later_excluding'] = data['excluding'] - data['first_excluding']
    # Keep comparisons exact in fortieths of one plain input token.
    for weight in (1, 2):
        data['weighted' + str(weight)] = 40 * (data['plain'] + 5 * data['output']) + weight * data['cached']
    return data


def validate(rows, projects, *, opening=False, batching=False):
    order = PLAN['batch_order'] if batching else PLAN['order'] * (4 if opening else 1)
    turns = 1 if opening else PLAN['turns']
    expected = {(p, n): policy for p in projects for n, policy in enumerate(order, 1)}
    first_calls = any(k in row for row in rows for k in FIRST)
    for row in rows:
        source = row.get('profile_source')
        if batching and (opening or source is None or not first_calls or 'requests' not in row):
            raise ValueError('batching requires a saved profile and first call counts for five requests')
        if opening and (row['project'] != 'dotenv' or source is None):
            raise ValueError('invalid opening trial')
        if 'profile_source' in row and (not isinstance(source, str) or not re.fullmatch(r'[0-9a-f]{40}', source)):
            raise ValueError('invalid profile source')
        if source != rows[0].get('profile_source'):
            raise ValueError('mixed profile sources or instruction placements')
        key = row['project'], row['ordinal']
        if type(row['ordinal']) is not int or key not in expected or expected.pop(key) != row['policy']:
            raise ValueError('unexpected project, order or duplicate run')
        if (type(row['turns']) is not int or row['turns'] != turns
                or not 0 <= row['cached'] <= row['input'] or row['output'] <= 0):
            raise ValueError('invalid usage or incomplete session')
        if first_calls:
            if (any(type(row.get(k)) is not int for k in FIRST)
                    or not 0 <= row['first_cached'] <= row['cached']
                    or not 0 <= row['first_input'] - row['first_cached'] <= row['input'] - row['cached']
                    or not 0 <= row['first_output'] <= row['output']):
                raise ValueError('missing or inconsistent first call')
        if not 0 <= row['edits'] + row['shell_calls'] <= row['tool_calls']:
            raise ValueError('inconsistent tool counts')
        if (any(type(row.get(k, 0)) is not int or row.get(k, 0) < 0
                for k in ('late_commands', 'unfinished_commands'))
                or row.get('late_commands', 0) > row['shell_calls']):
            raise ValueError('invalid command counts')
        if row['policy'] == 'stock' and (row['dispatches'] or row['compact']):
            raise ValueError('unexpected feature use in control')
        if 'shortcuts' in row:
            counts = row['shortcuts']
            if (not isinstance(counts, dict)
                    or any(not re.fullmatch(r'g|c|cops|[1-9][0-9]{0,2}', name)
                           or not isinstance(c, dict) or set(c) != {'calls', 'nonzero'}
                           or any(type(n) is not int for n in c.values())
                           or c['calls'] < 1 or not 0 <= c['nonzero'] <= c['calls']
                           for name, c in counts.items())
                    or sum(c['calls'] for c in counts.values()) != row['dispatches']):
                raise ValueError('invalid or inconsistent shortcut counts')
        if 'requests' in row:
            parts = row['requests']
            keys = (*COUNTERS, 'edits')
            if (not isinstance(parts, list) or len(parts) != row['turns']
                    or any(not isinstance(r, dict) or set(r) != set(keys) for r in parts)
                    or any(type(v) is not int or v < 0 for r in parts for v in r.values())
                    or any(r['cached'] > r['input'] or r['edits'] + r['shell_calls'] > r['tool_calls']
                           or not r['updates'] for r in parts)
                    or any(sum(r[k] for r in parts) != row[k] for k in keys)):
                raise ValueError('invalid or inconsistent request counts')
            if first_calls and (row['first_cached'] > parts[0]['cached']
                                or row['first_input'] - row['first_cached'] > parts[0]['input'] - parts[0]['cached']
                                or row['first_output'] > parts[0]['output']):
                raise ValueError('first call exceeds opening request')
    if expected:
        raise ValueError('missing planned runs')


def select_request(rows, number):
    if any('requests' not in r for r in rows):
        raise ValueError('request counts unavailable in this report')
    return [dict(r['requests'][number - 1], project=r['project'], ordinal=r['ordinal'], policy=r['policy'])
            for r in rows]


def replay(rows, policy):
    # One anonymous turn per session or selected request.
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


def compare(rows, policies=('stock', 'cops')):
    before, after = [totals([r for r in rows if r['policy'] == name]) for name in policies]
    return {k: [before[k], after[k], round(100 * (after[k] - before[k]) / before[k], 2) if before[k] else None]
            for k in before}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('results', type=Path, nargs='?', default=HERE / 'results.jsonl')
    parser.add_argument('--project', choices=PLAN['projects'])
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument('--opening', action='store_true', help='check the 16 opening dotenv sessions')
    scope.add_argument('--batching', action='store_true', help='compare the usual rule to the batching rule')
    parser.add_argument('--request', type=int, choices=range(1, PLAN['turns'] + 1),
                        help='compare just this request in each session')
    parser.add_argument('--replay', metavar='POLICY')
    options = parser.parse_args()
    policies = PLAN['batch_order' if options.batching else 'order'][:2]
    if options.replay is not None and options.replay not in policies:
        parser.error('--replay requires ' + ' or '.join(policies))
    projects = [options.project] if options.project else list(PLAN['projects'])
    if options.opening:
        if options.project or options.request:
            parser.error('--opening covers only the first dotenv request')
        projects = ['dotenv']
    rows = [json.loads(line) for line in options.results.read_text().splitlines()]
    if options.project:
        rows = [r for r in rows if r['project'] == options.project]
    validate(rows, projects, opening=options.opening, batching=options.batching)
    if options.request:
        rows = select_request(rows, options.request)
    if options.replay:
        replay(rows, options.replay)
        return
    for p in projects:
        print(p, json.dumps(compare([r for r in rows if r['project'] == p], policies)))
    print('pooled', json.dumps(compare(rows, policies)))


if __name__ == '__main__':
    main()
