"""Add independent measurements of shell results carrying literal pytest commands."""

import argparse
from collections import Counter
import json
from pathlib import Path

from agent_commands import unwrapped
from agents import save_json
from attempt_usage import event_records
from report_pytest_lifecycle import pytest_args


def measure(events, parser, tokenizer):
    stats = Counter()
    for event in event_records(events):
        item = event.get('params', {}).get('item', {})
        if event.get('method') != 'item/completed' or item.get('type') != 'commandExecution':
            continue
        body = item.get('aggregatedOutput') or ''
        cost = len(tokenizer.encode(body, disallowed_special=()))
        stats['all_shell_output_tokens'] += cost
        cmd = unwrapped(item['command'])
        if '/tmp/cops-pytest-' in cmd:
            stats['recovery_shell_items'] += 1
            stats['recovery_output_tokens'] += cost
        tree = parser.parse(cmd.encode()).root_node
        if tree.has_error:
            stats['unparsed_shell_items'] += 1
            continue
        stack = [tree]
        runs = []
        while stack:
            node = stack.pop()
            if node.type == 'command':
                argv = pytest_args(node)
                if argv is not None:
                    runs.append(argv)
            stack.extend(node.named_children)
        if not runs:
            continue
        stats['pytest_shell_items'] += 1
        stats['pytest_shell_output_tokens'] += cost
        stats['pytest_commands'] += len(runs)
    return dict(stats)


def main():
    from tree_sitter import Parser, Language
    import tree_sitter_bash
    import tiktoken

    p = argparse.ArgumentParser(description=__doc__)
    for k in ('root', 'canary', 'schema', 'out'):
        p.add_argument('--' + k, type=Path, required=True)
    a = p.parse_args()
    report = json.loads((a.root / 'report.json').read_text())
    parser = Parser(Language(tree_sitter_bash.language()))
    encoding = tiktoken.get_encoding('o200k_base')
    sums = {'shell': Counter(), 'cops': Counter()}
    for r in report['attempts']:
        n = r['arm']
        detail = measure(a.root / 'submissions' / n / 'events.jsonl', parser, encoding)
        assert detail['all_shell_output_tokens'] == r['shell_output']['all_shell_output_tokens']
        r['pytest_shell_payloads'] = detail
        sums[n.split('-')[1]].update(detail)
    report['payloads'] = {k: dict(v) for k, v in sums.items()}
    report['payload_definition'] = (
        'o200k_base across complete agent tool outputs; the pytest subset includes any other output in the same shell item. A provider request can also replay previous outputs.'
    )
    report['plan'] = json.loads((a.root / 'plan.json').read_text())
    report['installation_canary'] = json.loads(a.canary.read_text())
    report['offline_initial_request'] = json.loads(a.schema.read_text())
    save_json(a.out, report)


if __name__ == '__main__':
    main()
