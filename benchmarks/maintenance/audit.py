"""Derive session counts without exporting commands, arguments or replies."""
import json
from pathlib import Path
import re
import sys

PLAN = json.loads(Path(__file__).with_name('plan.json').read_text())

USAGE = ('inputTokens', 'cachedInputTokens', 'outputTokens')
TOOLS = {'commandExecution', 'fileChange', 'mcpToolCall', 'dynamicToolCall', 'webSearch', 'imageView'}


def totals(data, keys):
    return {key: sum(row[key] for row in data) for key in keys}


def shortcut_counts(meter, expected):
    """The launcher records one alias and exit status per completed call."""
    if meter.parent.is_symlink() or meter.is_symlink():
        raise ValueError('invalid dispatch receipt path')
    if not expected and not meter.exists():
        return {}
    # The longest possible line is b'cops 255\n'.
    if not meter.is_file() or meter.stat().st_size > 9 * expected:
        raise ValueError('missing or oversized dispatch receipts')
    counts = {}
    with meter.open('rb') as stream:
        for line in stream:
            match = re.fullmatch(rb'(g|c|cops|[1-9][0-9]{0,2}) (0|[1-9][0-9]{0,2})\n', line)
            if not match or int(match[2]) > 255:
                raise ValueError('invalid dispatch receipt')
            item = counts.setdefault(match[1].decode('ascii'), dict(calls=0, nonzero=0))
            item['calls'] += 1
            item['nonzero'] += int(match[2] != b'0')
    if sum(item['calls'] for item in counts.values()) != expected:
        raise ValueError('incomplete dispatch receipts')
    return counts


def audit(folder):
    record = json.loads((folder / 'record.json').read_text())
    rows = record['turns']
    inputs = record.get('inputs', {})
    opening = inputs.get('opening', False)
    if opening and (record['project'] != 'dotenv' or 'profile_source' not in inputs):
        raise ValueError('invalid opening trial')
    if record['status'] != 'completed' or len(rows) != (1 if opening else PLAN['turns']):
        raise ValueError('incomplete trial')
    actual = {row['turn_id']: [] for row in rows}
    if len(actual) != len(rows):
        raise ValueError('repeated turn id')
    items = {key: {} for key in actual}
    pending = {}
    late = {key: [] for key in actual}
    total = dict.fromkeys(USAGE, 0)
    retries = 0
    finished = []
    with (folder / 'events.jsonl').open() as stream:
        for line in stream:
            event = json.loads(line)
            method = event.get('method')
            params = event.get('params', {})
            turn = params.get('turnId')
            if method == 'thread/tokenUsage/updated':
                usage = params['tokenUsage']
                current = {key: usage['total'][key] for key in USAGE}
                if current == total:
                    continue
                if (not 0 <= current['cachedInputTokens'] <= current['inputTokens']
                        or any(current[key] < total[key] or current[key] - total[key] != usage['last'][key]
                               for key in USAGE)):
                    raise ValueError('usage increments disagree')
                actual[turn].append(usage['last'])
                total = current
            elif method == 'item/started' and params['item']['type'] == 'commandExecution':
                item = params['item']
                key = (turn, item['id'])
                if turn not in items or turn in finished or key in pending or item['id'] in items[turn]:
                    raise ValueError('unexpected command start')
                pending[key] = (params.get('threadId'), item.get('command'))
            elif method == 'item/completed':
                item = params['item']
                if item['type'] in TOOLS:
                    start = pending.pop((turn, item['id']), None) if item['type'] == 'commandExecution' else None
                    if turn in finished:
                        # The live counters were saved before this command exited.
                        if (not start or not start[0] or not start[1]
                                or start != (params.get('threadId'), item.get('command'))
                                or item.get('status') not in ('completed', 'failed')
                                or type(item.get('exitCode')) is not int):
                            raise ValueError('unmatched late command')
                        late[turn].append(item)
                        continue
                    if item['id'] in items[turn]:
                        raise ValueError('duplicate tool completion')
                    items[turn][item['id']] = item
            elif method == 'error':
                retries += int(params.get('willRetry', False))
            elif method == 'turn/completed':
                if params['turn']['status'] != 'completed':
                    raise ValueError('failed turn')
                finished.append(params['turn']['id'])
    if finished != list(actual):
        raise ValueError('turn mismatch')
    requests = []
    for row in rows:
        turn = row['turn_id']
        if row['status'] != 'completed' or not actual[turn]:
            raise ValueError('missing completed turn or usage')
        if totals(actual[turn], USAGE) != {key: row[key] for key in USAGE}:
            raise ValueError('recorded turn disagrees with incremental usage')
        commands = [v for v in items[turn].values() if v['type'] == 'commandExecution']
        passed = sum(item.get('exitCode') == 0 for item in commands)
        if (len(items[turn]), len(commands), passed) != (
                row['tool_calls'], row['shell_calls'], row['successful_shell_calls']):
            raise ValueError('tool item counts disagree')
        requests.append(dict(input=row['inputTokens'], cached=row['cachedInputTokens'], output=row['outputTokens'],
                             tool_calls=row['tool_calls'] + len(late[turn]), shell_calls=len(commands) + len(late[turn]),
                             dispatches=row['dispatches'],
                             edits=sum(v['type'] == 'fileChange' for v in items[turn].values()),
                             updates=len(actual[turn])))
    edits = sum(r['edits'] for r in requests)
    dispatches = sum(r['dispatches'] for r in rows)
    shortcuts = shortcut_counts(folder / 'dispatch-meter/operations', dispatches)
    pytest = []
    for path in (folder / 'pytest-results').iterdir():
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 1024:
            raise ValueError('invalid pytest receipt')
        pytest.append(json.loads(path.read_text()))
    scores = json.loads((folder / 'scores.json').read_text())
    contract = scores['acceptance']
    if contract.get('opening', False) is not opening:
        raise ValueError('acceptance scope mismatch')
    extra = {}
    if opening or record['policy'] in PLAN['batch_order']:
        first = actual[rows[0]['turn_id']][0]
        extra.update(first_input=first['inputTokens'], first_cached=first['cachedInputTokens'],
                     first_output=first['outputTokens'])
    if 'profile_source' in inputs:
        source = inputs['profile_source']
        if not isinstance(source, str) or not re.fullmatch(r'[0-9a-f]{40}', source):
            raise ValueError('invalid profile source')
        extra['profile_source'] = source
    if shortcuts:
        extra['shortcuts'] = shortcuts
    if pending:
        extra['unfinished_commands'] = len(pending)
    delayed = [item for group in late.values() for item in group]
    if delayed:
        extra['late_commands'] = len(delayed)
    passed = sum(row['successful_shell_calls'] for row in rows) + sum(i['exitCode'] == 0 for i in delayed)
    return dict(project=record['project'], ordinal=record['ordinal'], policy=record['policy'],
                turns=len(rows), updates=sum(map(len, actual.values())), retries=retries,
                input=total['inputTokens'], cached=total['cachedInputTokens'], output=total['outputTokens'],
                seconds=round(sum(row['seconds'] for row in rows), 3),
                startup=round(record['startup'], 3), **totals(requests, ['tool_calls', 'shell_calls']),
                successful_shell_calls=passed,
                edits=edits, dispatches=dispatches, pytest=len(pytest), compact=sum(t['compact'] for t in pytest),
                pytest_ok=sum(t['status'] == 0 for t in pytest), upstream=scores['upstream']['status'] == 0,
                acceptance=contract['status'] == 0, requests=requests, **extra)


if __name__ == '__main__':
    for name in sys.argv[1:]:
        print(json.dumps(audit(Path(name))))
