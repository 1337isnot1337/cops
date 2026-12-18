"""Report charged attempts for paired checked-task runs with at most one repair.

Each fresh model thread must contain one completed turn. Pair numbers follow
sorted task names. Reports contain no task labels or transcript text. Use
--partial to report only lanes with exits while a study is running. The
complete flag concerns receipts. Review counts concern final submissions.
If the original modelN.jsonl or modelN.exit files exist, require one pair
per launch and reconcile the concatenated streams with events.jsonl.
Successful lanes require a zero final model exit. Earlier attempts and
failed lanes still contribute their recorded costs.

A retry is charged to the preceding failure. With two visible checks, the
first check distinguishes test failures from other repairs. A successful
proposal lane with only one recorded, successful check implies its first
patch was rejected before checks. Missing or ambiguous evidence is unknown.
"""
import argparse
from collections import Counter
from itertools import chain, zip_longest
import json
from pathlib import Path

from call_costs import count_calls
from paired_usage import ARMS, TOKENS, completed, events, report as paired, valid_usage


def require(condition):
    if not condition:
        raise ValueError('invalid receipt')


def attempts(folder, *, success=True):
    stage = 'ready'
    rows = []
    for event in events(folder / 'events.jsonl'):
        require(isinstance(event, dict))
        kind = event.get('type')
        if kind == 'thread.started':
            require(stage == 'ready' and len(rows) < 2)
            stage, items = 'started', []
        elif kind == 'turn.started':
            require(stage == 'started')
            stage = 'active'
        elif kind in ('item.started', 'item.completed'):
            item = event.get('item')
            require(isinstance(item, dict) and isinstance(item.get('type'), str))
            require(stage == 'active' or (stage == 'started' and item['type'] == 'error'))
            if item['type'] in ('tool_call', 'command_execution', 'file_change'):
                items.append(dict(type=kind, item={k: item.get(k) for k in ('type', 'tool', 'id')}))
        elif kind == 'turn.completed':
            u = event.get('usage')
            require(completed(event))
            require(stage == 'active' and valid_usage(u) and u['input_tokens'] + u['output_tokens'])
            calls = count_calls(items)
            row = {k: u[k] for k in TOKENS}
            row.update({k: calls[k] for k in ('exec_tool_calls', 'shell_only', 'edit_only', 'other')})
            row['total_tokens'] = u['input_tokens'] + u['output_tokens']
            rows.append(row)
            stage = 'ready'
        else:
            raise ValueError('unexpected record')
    require(rows and stage == 'ready')
    originals = sorted(folder.glob('model*.jsonl'))
    statuses = sorted(folder.glob('model*.exit'))
    if originals or statuses:
        launches = range(1, len(rows) + 1)
        require(originals == [folder / f'model{i}.jsonl' for i in launches])
        require(statuses == [folder / f'model{i}.exit' for i in launches])
        try:
            codes = [int(path.read_bytes()) for path in statuses]
        except ValueError:
            raise ValueError('invalid model exit') from None
        require(not success or codes[-1] == 0)
        for path in originals:
            require(sum(e.get('type') == 'turn.completed' for e in events(path)
                        if isinstance(e, dict)) == 1)
        records = chain.from_iterable(map(events, originals))
        require(all(a == b for a, b in zip_longest(records, events(folder / 'events.jsonl'), fillvalue=object())))
    return rows


def retry_reason(folder, proposal, success):
    checks = []
    for i in (1, 2):
        path = folder / f'visible{i}' / 'checks.json'
        if not path.is_file():
            if path.parent.exists():
                return 'unknown'
            continue
        if len(checks) != i - 1:
            return 'unknown'
        check = json.loads(path.read_bytes())
        require(isinstance(check, dict))
        suites = [check.get(k, {}) for k in ('upstream', 'authored')]
        require(all(isinstance(s, dict) for s in suites))
        if any(s.get('passed') is False and type(s.get('exit')) is int and s['exit'] in (1, 2) for s in suites):
            checks.append('visible_test_failure')
        elif check.get('passed') is not False and all(s.get('passed') is True for s in suites):
            checks.append('tests_passed')
        elif check.get('passed') is False or any(s.get('passed') is False for s in suites):
            checks.append('other')
        else:
            checks.append('unknown')
    if len(checks) == 2:
        return 'other' if checks[0] == 'tests_passed' else checks[0]
    if proposal and success and checks == ['tests_passed']:
        return 'rejected_patch'
    return 'unknown'


def report(root, proposal_arms, partial=False):
    pairs = paired(root)['tasks']
    result = dict(pairs=len(pairs), proposal_arms=proposal_arms, complete=True, totals={}, attempts=[])
    for arm in ARMS:
        totals = Counter(completed_lanes=0, pending_lanes=0, model_starts=0, retries=0, retry_tokens=0)
        causes = {}
        for n, (name, pair) in enumerate(pairs.items(), 1):
            folder, lane = root / name / arm, pair[arm]
            if lane['missing']:
                require(partial and not (folder / 'exit.txt').exists())
                totals['pending_lanes'] += 1
                result['complete'] = False
                continue
            require(not lane['usage_missing'] and not lane.get('zero_usage_turns'))
            require(lane['reviewed'] or not (folder / 'ok.txt').exists())
            rows = attempts(folder, success=lane['success'])
            for key in (*TOKENS, 'total_tokens', 'exec_tool_calls'):
                require(sum(r[key] for r in rows) == lane[key])
            totals.update({k: lane[k] for k in ('failed', 'reviewed', 'correct')})
            totals['completed_lanes'] += 1
            for i, row in enumerate(rows, 1):
                totals.update(row)
                totals['model_starts'] += 1
                cause = 'initial'
                if i > 1:
                    cause = retry_reason(folder, proposal_arms in (arm, 'both'), lane['success'])
                    totals['retries'] += 1
                    totals['retry_tokens'] += row['total_tokens']
                    group = causes.setdefault(cause, Counter())
                    group.update(count=1, total_tokens=row['total_tokens'])
                result['attempts'].append(dict(pair=n, arm=arm, attempt=i, reason=cause, **row))
        result['totals'][arm] = dict(totals, retry_causes=causes)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('--proposal-arms', choices=('both', 'cops', 'neither'), required=True)
    parser.add_argument('--partial', action='store_true')
    args = parser.parse_args()
    try:
        data = report(args.root, args.proposal_arms, args.partial)
    except (OSError, ValueError, RecursionError):
        parser.error('expected paired lanes with complete, valid single-turn model receipts')
    print(json.dumps(data, sort_keys=True, indent=2))
