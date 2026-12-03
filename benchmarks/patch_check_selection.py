"""Count pre-existing validation recipes in private app-server sessions, emitting aggregates only."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import re

from tree_sitter import Language, Parser
import tree_sitter_bash

from agent_commands import literal, unwrapped
from warm_commands import TOOLS


def success_follows_exit(node):
    """The whole script's success proves this step succeeded."""
    while node.parent is not None:
        parent = node.parent
        if parent.type == 'program':
            executable = [n for n in parent.named_children if n.type != 'comment']
            return bool(executable) and executable[-1] == node
        if parent.type != 'list' or any(
                not c.is_named and c.type != '&&' for c in parent.children):
            return False
        node = parent
    return False


def command_list(parser, script):
    root = parser.parse(unwrapped(script).encode()).root_node
    if root.has_error:
        return []
    stack = [root]
    nodes = []
    while stack:
        node = stack.pop()
        if node.type in ('function_definition', 'heredoc_body', 'comment'):
            continue
        if node.type == 'command':
            name = literal(node.child_by_field_name('name'))
            args = [literal(x) for x in node.children_by_field_name('argument')]
            if name in ('cd', 'pushd', 'popd', 'source', '.'):
                return []
            family = None
            if ((name == 'pytest' and args == ['-q']) or
                    (name in ('python', 'python3') and args == ['-m', 'pytest', '-q'])):
                family = 'suite'
            if name == 'git' and args == ['diff', '--check']:
                family = 'whitespace'
            nodes.append((node.start_byte, family, node.text, success_follows_exit(node)))
        else:
            stack.extend(node.named_children)
    return sorted(nodes)


def inspect_shell(parser, item):
    commands = command_list(parser, item['command'])
    if not commands:
        return None, [], [None]
    scope = item.get('cwd')
    first = (commands[0][1], scope, commands[0][2]) if commands[0][1] else None
    confirmed = []
    text = item.get('aggregatedOutput') or ''
    passing = re.search(r'(?m)^\d+ passed(?:[ ,]|$)', text) is not None
    suites = sum(kind == 'suite' for _, kind, _, _ in commands)
    for _, kind, cmd, proven in commands:
        if kind == 'suite' and suites == 1 and passing:
            confirmed.append((kind, scope, cmd))
        if kind == 'whitespace' and proven and item.get('exitCode') == 0:
            confirmed.append((kind, scope, cmd))
    return first, confirmed, [(kind, scope, cmd) if kind else None for _, kind, cmd, _ in commands]


def window_stream(path, phases, thread):
    pending = defaultdict(list)
    last = None
    with path.open('rb') as events:
        for line in events:
            event = json.loads(line)
            p = event.get('params', {})
            turn = p.get('turnId')
            if turn not in phases or p.get('threadId') != thread:
                continue
            if event.get('method') == 'item/completed' and p['item']['type'] in TOOLS:
                pending[turn].append(p['item'])
            if event.get('method') == 'thread/tokenUsage/updated' and p['tokenUsage']['total'] != last:
                last = p['tokenUsage']['total']
                yield turn, pending.pop(turn, [])


def patch_windows(directory):
    row = json.loads((directory / 'row.json').read_text())
    if row['status'] != 'completed':
        raise ValueError('session must have completed')
    parser = Parser(Language(tree_sitter_bash.language()))
    phases = {r['turn_id']: r['stage'] for r in row['turns']}
    known = set()
    prev = None
    ordinal = Counter()
    windows = []
    for turn, items in window_stream(directory / 'events.jsonl', phases, row['thread_id']):
        ordinal[turn] += 1
        checks, new, all_steps = [], [], []
        pure = bool(items) and all(i['type'] == 'fileChange' and i['status'] == 'completed' for i in items)
        for item in items:
            if item['type'] == 'commandExecution':
                first, successes, steps = inspect_shell(parser, item)
                checks.append(first)
                new.extend(successes)
                all_steps.extend(steps)
            else:
                checks.append(None)
        first_checks = bool(checks) and all(checks)
        if prev and prev[0] == turn:
            _, evidence, record = prev
            if first_checks:
                families = {(k, scope) for k, scope, _ in evidence}
                record['next_check'] = True
                record['matched_families'] = all((k, scope) in families for k, scope, _ in checks)
                record['matched_exact'] = all(check in evidence for check in checks)
                record['next_suite'] = any(k == 'suite' for k, _, _ in checks)
                has_suite = any(step and step[0] == 'suite' for step in all_steps)
                previous_suite = any(step and step[0] == 'suite' and step[:2] in families for step in all_steps)
                record['suite_anywhere'] = has_suite
                record['suite_and_precedent'] = previous_suite
                record['first_suite_and_precedent'] = record['next_suite'] and previous_suite
                record['whole_window_exact'] = all(step in evidence for step in all_steps)
            if pure:
                record['next_patch'] = True
        if pure:
            record = dict(patch_only=True, known_suite=any(k == 'suite' for k, _, _ in known),
                          known_check=bool(known), patches=len(items))
            windows.append((phases[turn], ordinal[turn], record))
            prev = turn, known.copy(), record
        else:
            prev = None
        known.update(new)
    return windows


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('sessions', type=Path, nargs='+')
    args = p.parse_args()
    totals = Counter()
    for directory in args.sessions:
        for _, _, counts in patch_windows(directory):
            totals.update(counts)
    print(json.dumps(dict(sessions=len(args.sessions), counts=dict(totals)), indent=2))
