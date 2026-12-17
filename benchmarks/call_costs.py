"""Partition completed exec calls in ROOT/<task>/{shell,cops}/events.jsonl.

edit_only, shell_only and other sum to exec_tool_calls. The other_* fields
subdivide other. A command still running at entry suggests a possible poll,
but does not prove one. Only nested item starts are attributed to a call.
Shell scripts may also write files without emitting a file_change item.
Counts describe observed events, including partial runs, not per-call tokens.
"""
import argparse
from collections import Counter
import json
from pathlib import Path

from paired_usage import ARMS, events


def category(starts):
    if starts is None:
        return 'other_ambiguous'
    if 'file_change' in starts:
        return 'other_mixed' if 'command_execution' in starts else 'edit_only'
    if 'command_execution' in starts:
        return 'shell_only'
    return 'other_pending' if 'pending' in starts else 'other_empty'


def count_calls(stream):
    counts = Counter(edit_only=0, shell_only=0, other=0, exec_tool_calls=0,
                     other_mixed=0, other_pending=0, other_empty=0, other_ambiguous=0)
    active = {}
    pending = set()
    for event in stream:
        kind = event.get('type') if isinstance(event, dict) else None
        if kind in (None, 'turn.started', 'turn.completed', 'turn.failed'):
            active.clear()
            pending.clear()
        if kind not in ('item.started', 'item.completed'):
            continue
        item = event.get('item')
        if not isinstance(item, dict):
            continue
        key = item.get('id')
        if not isinstance(key, (int, str)):
            key = None
        action = item.get('type')
        if action == 'tool_call':
            if kind == 'item.started':
                # Overlapping wrappers have no parent IDs for their inner items.
                if active or key is None:
                    active = dict.fromkeys(active)
                    active[key] = None
                else:
                    active[key] = {'pending'} if pending else set()
            else:
                starts = active.pop(key, None)
                if item.get('tool') == 'exec':
                    group = category(starts)
                    counts[group] += 1
                    counts['other'] += group.startswith('other_')
                    counts['exec_tool_calls'] += 1
        elif action in ('command_execution', 'file_change'):
            if kind == 'item.started':
                for starts in active.values():
                    if starts is not None:
                        starts.add(action)
            if action == 'command_execution' and key is not None:
                if kind == 'item.started':
                    pending.add(key)
                else:
                    pending.discard(key)
    return counts


def report(root):
    tasks = [path for path in root.iterdir() if path.is_dir()]
    if not tasks:
        raise ValueError('no task directories')
    totals = {}
    for arm in ARMS:
        counts = Counter(attempts=len(tasks), without_exit=0)
        for task in tasks:
            folder = task / arm
            counts['without_exit'] += not (folder / 'exit.txt').is_file()
            counts.update(count_calls(events(folder / 'events.jsonl')))
        totals[arm] = dict(counts)
    return totals


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(report(args.root), indent=2))
    except (OSError, ValueError):
        parser.error('expected a readable root with task directories')
