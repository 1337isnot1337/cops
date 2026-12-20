"""Report offline codex exec --json costs for ROOT/<task>/{shell,cops}.

Each task directory enrolls both arms. success/failed/missing count zero,
nonzero and unknown process exits. reviewed and correct count independent
ok.txt grades. Commands are observed command_execution items, including
starts without finishes. exec_tool_calls counts completed tool_call items
with tool "exec" separately. Token sums cover valid completed turns only and
are partial when usage_missing is positive. Cached input is already included.

The comparison is COPS minus shell over all attempts, including failures.
It is null without complete receipts. Equal correctness requires matching
reviews on every task. Task directory names are the only public identifiers.
"""
import argparse
from collections import Counter
import json
from pathlib import Path


ARMS = ('shell', 'cops')
TOKENS = ('input_tokens', 'cached_input_tokens', 'output_tokens')


def marker(path):
    try:
        return path.read_bytes().strip()
    except OSError:
        return b''


def events(path):
    """Yield a gap for unreadable records so later receipts still count."""
    try:
        with path.open('rb') as stream:
            for line in stream:
                if not line.strip():
                    continue
                try:
                    yield json.loads(line)
                except (ValueError, RecursionError):
                    yield None
    except OSError:
        yield None


def valid_usage(usage):
    if not isinstance(usage, dict):
        return False
    for key in TOKENS + ('cache_write_input_tokens', 'total_tokens'):
        if key not in TOKENS and key not in usage:
            continue
        n = usage.get(key)
        if type(n) is not int or not 0 <= n < 2**63:
            return False
    total = usage['input_tokens'] + usage['output_tokens']
    return (usage['cached_input_tokens'] + usage.get('cache_write_input_tokens', 0) <= usage['input_tokens']
            and usage.get('total_tokens', total) == total)


def completed(event):
    return event.get('status', 'completed') == 'completed' and event.get('error') is None


def attempt(folder):
    try:
        code = int(marker(folder / 'exit.txt'))
    except ValueError:
        code = None
    grade = marker(folder / 'ok.txt')
    counts = Counter(success=int(code == 0), failed=int(code is not None and code != 0),
                     missing=int(code is None), reviewed=int(grade in (b'0', b'1')),
                     correct=int(code == 0 and grade == b'1'), command_count=0, exec_tool_calls=0,
                     turns=0, reported_turns=0)
    commands = set()
    incomplete = pending = thread_started = False
    for event in events(folder / 'events.jsonl'):
        kind = event.get('type') if isinstance(event, dict) else None
        if not isinstance(kind, str) or kind == 'turn.failed':
            incomplete = True
        elif kind == 'thread.started':
            incomplete |= pending or thread_started
            thread_started = True
        elif kind == 'turn.started':
            incomplete |= pending
            thread_started = False
            pending = True
        elif kind == 'turn.completed':
            incomplete |= not completed(event)
            pending = thread_started = False
            commands.clear()
            counts['turns'] += 1
            usage = event.get('usage')
            if valid_usage(usage):
                counts.update({k: usage[k] for k in TOKENS})
                counts['reported_turns'] += 1
                if not usage['input_tokens'] and not usage['output_tokens']:
                    counts['zero_usage_turns'] += 1
        elif kind in ('item.started', 'item.completed'):
            item = event.get('item')
            if not isinstance(item, dict):
                continue
            if (kind == 'item.completed' and item.get('type') == 'tool_call'
                    and item.get('tool') == 'exec'):
                counts['exec_tool_calls'] += 1
            if item.get('type') != 'command_execution':
                continue
            key = item.get('id')
            if isinstance(key, (str, int)):
                if key not in commands:
                    counts['command_count'] += 1
                    commands.add(key)
            elif kind == 'item.completed':
                counts['command_count'] += 1
    counts['usage_missing'] = int(incomplete or pending or thread_started or not counts['turns']
                                  or counts['turns'] != counts['reported_turns'])
    return counts


def metrics(counts):
    row = dict(counts)
    if counts['reported_turns']:
        row['total_tokens'] = counts['input_tokens'] + counts['output_tokens']
        row['uncached_input_tokens'] = counts['input_tokens'] - counts['cached_input_tokens']
    else:
        row.update(dict.fromkeys((*TOKENS, 'total_tokens', 'uncached_input_tokens')))
    return row


def report(root):
    tasks = {}
    pooled = {arm: Counter() for arm in ARMS}
    for task in sorted(root.iterdir()):
        if not task.is_dir():
            continue
        tasks[task.name] = {}
        for arm in ARMS:
            counts = attempt(task / arm)
            pooled[arm].update(counts)
            tasks[task.name][arm] = metrics(counts)
    if not tasks:
        raise ValueError('no task directories')

    totals = {arm: metrics(counts) for arm, counts in pooled.items()}
    complete = not any(row['usage_missing'] or row['missing'] for row in totals.values())
    reviewed = all(row['reviewed'] == len(tasks) for row in totals.values())
    for row in totals.values():
        row['tokens_per_correct'] = (row['total_tokens'] / row['correct']
                                     if complete and reviewed and row['correct'] else None)
    comparison = None
    if complete:
        baseline = totals['shell']['total_tokens']
        delta = totals['cops']['total_tokens'] - baseline
        equal = all(pair['shell']['correct'] == pair['cops']['correct'] for pair in tasks.values())
        comparison = dict(token_delta=delta, token_change_pct=100 * delta / baseline if baseline else None,
                          equal_correctness=equal if reviewed else None)
    return dict(tasks=tasks, totals=totals, comparison=comparison)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    args = parser.parse_args()
    try:
        result = report(args.root)
    except (OSError, ValueError):
        parser.error('expected a readable root with task directories')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
