"""Count explicit Bash command positions in private app-server benchmark traces.

Each completed shell tool item counts once. After removing Codex's literal shell
wrapper, count written simple commands in pipelines, substitutions, branches,
loops and function bodies once per occurrence. Include declaration/unset and
single-bracket test builtins. Ignore assignment-only statements, shell syntax,
quoted code passed as data, and non-shell heredoc text. Do not expand loops,
filenames, functions, or scripts. These counts describe the recorded command
text, not a minimum task requirement or a count of operating-system processes.
Usage windows count distinct provider usage updates preceded by completed tool
items in the same turn. Tool execution and usage notifications are asynchronous.
The trace reports both totals without identifying the originating request for each tool.
"""
import argparse
from collections import Counter
import json
from pathlib import Path

if __package__:
    from .agent_commands import unwrapped
else:
    from agent_commands import unwrapped


TOOLS = {'commandExecution', 'fileChange', 'mcpToolCall', 'dynamicToolCall', 'webSearch', 'imageView'}
GROUPS = ('practice', 'scored')
METRICS = ('turns', 'turns_with_tools', 'provider_requests', 'usage_windows_with_completed_tools', 'tool_calls', 'shell_calls', 'unparsed_shell_calls',
           'known_simple_commands', 'cops_dispatches', 'numeric_dispatches')


def simple_commands(script, parser):
    """Return None when a complete Bash syntax tree is unavailable."""
    if not isinstance(script, str) or not script.strip():
        return None
    tree = parser.parse(unwrapped(script).encode('utf-8')).root_node
    if tree.has_error:
        return None
    count, stack = 0, [tree]
    while stack:
        node = stack.pop()
        if node.type in ('command', 'declaration_command', 'unset_command'):
            count += 1
        elif node.type == 'test_command' and node.children[0].type == '[':
            count += 1
        stack.extend(node.named_children)
    return count


def turn_items(path, thread=None):
    turns = {}
    threads = set()
    requests = Counter()
    rounds = Counter()
    pending = set()
    previous_usage = None
    with path.open('rb') as stream:
        for line in stream:
            event = json.loads(line)
            params = event.get('params', {})
            if event.get('method') == 'thread/tokenUsage/updated':
                usage = params['tokenUsage']['total']
                if usage != previous_usage:
                    turn = params['turnId']
                    threads.add(params['threadId'])
                    requests[turn] += 1
                    if turn in pending:
                        rounds[turn] += 1
                        pending.remove(turn)
                    previous_usage = usage
                continue
            if event.get('method') != 'item/completed':
                continue
            threads.add(params['threadId'])
            item = params['item']
            if item['type'] not in TOOLS:
                continue
            items = turns.setdefault(params['turnId'], {})
            observation = (item['type'], item.get('command'))
            if item['id'] not in items:
                pending.add(params['turnId'])
            previous = items.setdefault(item['id'], observation)
            if previous != observation:
                raise ValueError('disagreeing completion records for a tool item')
    if len(threads) != 1 or (thread is not None and thread not in threads):
        raise ValueError('expected one app-server thread per attempt')
    if pending:
        raise ValueError('completed tools lack a matching usage update')
    return turns, rounds, requests


def measure_arm(private, phases, parser, thread=None):
    turns, rounds, requests = turn_items(private / 'events.jsonl', thread)
    stages = {}
    meter = private / 'dispatch-meter'
    log = meter / 'operations'
    operations = []
    if log.exists():
        for line in log.read_text().splitlines():
            operation, exit_code = line.split()
            int(exit_code)
            operations.append(operation)
    count = meter / 'count'
    if len(operations) != (count.stat().st_size if count.exists() else 0):
        raise ValueError('operations log and dispatch count disagree')
    start = 0
    for phase in phases:
        name = phase['stage']
        if name in stages or not name.startswith(GROUPS):
            raise ValueError('unexpected or duplicate phase')
        stage = Counter()
        stages[name] = stage
        items = list(turns.pop(phase['turn_id'], {}).values())
        shells = [script for kind, script in items if kind == 'commandExecution']
        if (len(items), len(shells)) != (phase['tool_calls'], phase['shell_calls']):
            raise ValueError('tool counts disagree with the completed trace')
        end = start + phase['dispatches']
        observed = Counter(operations[start:end])
        if end < start or end > len(operations) or ('operations' in phase and observed != phase['operations']):
            raise ValueError('phase dispatches disagree with the operations log')
        numeric = sum(n for op, n in observed.items() if op.isascii() and op.isdecimal())
        start = end
        stage.update(turns=1, turns_with_tools=int(bool(items)), usage_windows_with_completed_tools=rounds[phase['turn_id']],
                     tool_calls=len(items), provider_requests=requests.pop(phase['turn_id'], 0),
                     shell_calls=len(shells), cops_dispatches=phase['dispatches'], numeric_dispatches=numeric)
        for script in shells:
            count = simple_commands(script, parser)
            if count is None:
                stage['unparsed_shell_calls'] += 1
            else:
                stage['known_simple_commands'] += count
    if turns or requests or start != len(operations):
        raise ValueError('trace contains unassigned requests, tool calls or dispatches')
    return stages


def render(counts):
    result = {k: counts[k] for k in METRICS}
    if counts['turns'] and not counts['unparsed_shell_calls']:
        result['simple_commands'] = counts['known_simple_commands']
    else:
        result['simple_commands'] = None
    return result


def planned_attempts(root, plan):
    if 'pairs' not in plan:
        if sorted(plan['arms']) != ['control', 'treatment']:
            raise ValueError('expected a paired plan')
        for position, arm in enumerate(plan['arms'], 1):
            private = root / arm
            raw = json.loads((private / 'row.json').read_text())
            if raw['arm'] != arm:
                raise ValueError('arm record does not match plan')
            row = dict(seed=plan['practice_seed'], position=position, arm=arm, status=raw['status'])
            phases = raw['turns'] if 'turns' in raw else [dict(raw[name], stage=name) for name in GROUPS]
            yield private, row, phases, raw.get('thread_id')
        return
    for pair in plan['pairs']:
        if sorted(pair['arms']) != ['control', 'treatment']:
            raise ValueError('expected a paired plan')
        for position, arm in enumerate(pair['arms'], 1):
            private = root / f"pair-{pair['pair']}" / arm
            raw = json.loads((private / 'row.json').read_text())
            if (raw['pair'], raw['scenario'], raw['seed'], raw['position'], raw['arm']) != (
                    pair['pair'], pair['scenario'], pair['seed'], position, arm):
                raise ValueError('arm record does not match plan')
            row = {k: raw[k] for k in ('pair', 'scenario', 'seed', 'position', 'arm', 'status')}
            yield private, row, raw['turns'], raw['thread_id']


def report(root, parser):
    plan = json.loads((root / 'plan.json').read_text())
    totals = {arm: {g: Counter() for g in GROUPS} for arm in ('control', 'treatment')}
    attempts = []
    for private, row, phases, thread in planned_attempts(root, plan):
        stages = measure_arm(private, phases, parser, thread)
        row['stages'] = {name: render(counts) for name, counts in stages.items()}
        groups = {name: Counter() for name in GROUPS}
        for stage, counts in stages.items():
            group = 'practice' if stage.startswith('practice') else 'scored'
            groups[group].update(counts)
        for name, counts in groups.items():
            totals[row['arm']][name].update(counts)
            row[name] = render(counts)
        n = row['scored']['simple_commands']
        row['scored_at_least_24'] = n >= 24 if n is not None else None
        attempts.append(row)
    by_arm = {arm: {name: render(c) for name, c in groups.items()} for arm, groups in totals.items()}
    return dict(attempts=attempts, by_arm=by_arm)


def main():
    cli = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    cli.add_argument('cohort', type=Path, help='sealed multi-turn workflow directory')
    args = cli.parse_args()
    try:
        import tree_sitter_bash
        from tree_sitter import Language, Parser
    except ImportError:
        cli.exit(2, 'Install tree-sitter and tree-sitter-bash for command analysis.\n')
    try:
        result = report(args.cohort, Parser(Language(tree_sitter_bash.language())))
    except (OSError, KeyError, TypeError, ValueError):
        cli.exit(2, 'Could not reconcile the sealed plan, per-arm rows and private command traces.\n')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
