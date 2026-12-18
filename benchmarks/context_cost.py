"""Estimate repeated prompt and command output for complete single-turn pairs.

Assume each completed exec and the final answer see the full prompt and all
command output completed before that step. Raw output can exceed displayed
output. This proxy excludes system text, edits, calls, commentary, hidden
state, compaction and any truncation. It does not estimate billed tokens.
"""
import argparse
from collections import Counter
import json
from pathlib import Path


def estimate(lane, encoder):
    def size(text):
        return len(text) if encoder is None else len(encoder.encode_ordinary(text))

    prompt = size((lane / 'prompt.txt').read_text(encoding='utf-8'))
    output = previous = commands = calls = 0
    first = prompt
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
                    active[item['id']] = output
                elif kind == 'item.completed':
                    previous += active.pop(item['id'])
                    calls += 1
                    if calls == 1:
                        first += output
            elif kind == 'item.completed' and item.get('type') == 'command_execution':
                commands += 1
                output += size(item['aggregated_output'])
    if active or turns != 1 or receipts != 1:
        raise ValueError
    repeated = prompt * (calls + 1)
    return Counter(runs=1, commands=commands, exec_calls=calls, prompt=prompt, output=output,
                   first_context=first, repeated_prompt=repeated, repeated_output=previous + output,
                   total=repeated + previous + output)


def report(root, encoder=None):
    totals = {'shell': Counter(), 'cops': Counter()}
    for task in root.iterdir():
        if task.is_dir():
            for arm, counts in totals.items():
                counts.update(estimate(task / arm, encoder))
    if not totals['shell']:
        raise ValueError
    return totals


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('--tokens', action='store_true', help='also count with both cached tiktoken encodings')
    args = parser.parse_args()
    try:
        result = {'characters': report(args.root)}
        if args.tokens:
            from workflow_tokens import ENCODINGS, tokenizers
            encoders = tokenizers()
            if set(encoders) != set(ENCODINGS):
                parser.error('requires both cached tiktoken encodings')
            for name, encoder in encoders.items():
                result[name] = report(args.root, encoder)
        print(json.dumps(result, indent=2))
    except (OSError, ValueError, KeyError, AttributeError, TypeError):
        parser.error('expected complete single-turn pairs with prompts and event streams')
