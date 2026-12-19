"""Derive per-session counts from the private event stream. Emit only numeric metrics."""
import json
from pathlib import Path
import sys

PLAN = json.loads(Path(__file__).with_name('plan.json').read_text())

USAGE = ('inputTokens', 'cachedInputTokens', 'outputTokens')
TOOLS = {'commandExecution', 'fileChange', 'mcpToolCall', 'dynamicToolCall', 'webSearch', 'imageView'}


def totals(data, keys):
    return {key: sum(row[key] for row in data) for key in keys}


def audit(folder):
    record = json.loads((folder / 'record.json').read_text())
    rows = record['turns']
    if record['status'] != 'completed' or len(rows) != PLAN['turns']:
        raise ValueError('incomplete trial')
    actual = {row['turn_id']: [] for row in rows}
    if len(actual) != len(rows):
        raise ValueError('repeated turn id')
    items = {key: {} for key in actual}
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
            elif method == 'item/completed':
                item = params['item']
                if item['type'] in TOOLS:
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
                             tool_calls=row['tool_calls'], shell_calls=len(commands), dispatches=row['dispatches'],
                             edits=sum(v['type'] == 'fileChange' for v in items[turn].values()),
                             updates=len(actual[turn])))
    edits = sum(r['edits'] for r in requests)
    dispatches = sum(r['dispatches'] for r in rows)
    meter = folder / 'dispatch-meter/operations'
    ops = [line.split()[0] for line in meter.read_text().splitlines()] if meter.is_file() else []
    if len(ops) != dispatches:
        raise ValueError('incomplete dispatch receipts')
    pytest = []
    for path in (folder / 'pytest-results').iterdir():
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 1024:
            raise ValueError('invalid pytest receipt')
        pytest.append(json.loads(path.read_text()))
    scores = json.loads((folder / 'scores.json').read_text())
    contract = scores['acceptance']
    return dict(project=record['project'], ordinal=record['ordinal'], policy=record['policy'],
                turns=len(rows), updates=sum(map(len, actual.values())), retries=retries,
                input=total['inputTokens'], cached=total['cachedInputTokens'], output=total['outputTokens'],
                seconds=round(sum(row['seconds'] for row in rows), 3),
                startup=round(record['startup'], 3), **totals(rows, ['tool_calls', 'shell_calls', 'successful_shell_calls']),
                edits=edits, dispatches=dispatches, pytest=len(pytest), compact=sum(t['compact'] for t in pytest),
                pytest_ok=sum(t['status'] == 0 for t in pytest), upstream=scores['upstream']['status'] == 0,
                acceptance=contract['status'] == 0, requests=requests)


if __name__ == '__main__':
    for name in sys.argv[1:]:
        print(json.dumps(audit(Path(name))))
