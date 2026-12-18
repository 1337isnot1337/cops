"""Estimate repeated prompt and command output characters for complete single-turn pairs.

Assume each completed exec and the final answer see the full prompt and all
command output completed before that step. Raw output can exceed displayed
output. This proxy excludes system text, edits, calls, commentary, hidden
state, compaction and any truncation. It does not estimate billed tokens.
"""
import argparse
from collections import Counter
import json
from pathlib import Path


def estimate(lane):
    prompt = len((lane / 'prompt.txt').read_text(encoding='utf-8'))
    counts = Counter(runs=1, prompt_chars=prompt, output_chars=0, exec_calls=0,
                     commands=0, output_echo_chars=0, first_context_chars=prompt)
    active = {}
    turns = receipts = 0
    with (lane / 'events.jsonl').open(encoding='utf-8') as stream:
        for line in stream:
            event = json.loads(line)
            kind, item = event['type'], event.get('item', {})
            turns += kind == 'turn.started'
            receipts += kind == 'turn.completed'
            if item.get('type') == 'tool_call' and item.get('tool') == 'exec':
                if kind == 'item.started':
                    active[item['id']] = counts['output_chars']
                elif kind == 'item.completed':
                    counts['output_echo_chars'] += active.pop(item['id'])
                    counts['exec_calls'] += 1
                    if counts['exec_calls'] == 1:
                        counts['first_context_chars'] += counts['output_chars']
            elif kind == 'item.completed' and item.get('type') == 'command_execution':
                counts['commands'] += 1
                counts['output_chars'] += len(item['aggregated_output'])
    if active or turns != 1 or receipts != 1:
        raise ValueError
    counts['output_echo_chars'] += counts['output_chars']
    counts['prompt_echo_chars'] = prompt * (counts['exec_calls'] + 1)
    counts['total_echo_chars'] = counts['prompt_echo_chars'] + counts['output_echo_chars']
    return counts


def report(root):
    totals = {'shell': Counter(), 'cops': Counter()}
    for task in root.iterdir():
        if task.is_dir():
            for arm, counts in totals.items():
                counts.update(estimate(task / arm))
    if not totals['shell']:
        raise ValueError
    return totals


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    try:
        print(json.dumps(report(parser.parse_args().root), indent=2))
    except (OSError, ValueError, KeyError, AttributeError, TypeError):
        parser.error('expected complete single-turn pairs with prompts and event streams')
