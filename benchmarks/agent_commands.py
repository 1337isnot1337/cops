"""Summarize logged shell items from a private paired-cohort directory.

Run locally with tiktoken, tree-sitter and tree-sitter-bash installed. Only read
durable runner rows and their Codex exec stdout.jsonl. Print aggregate counters
for the public synthetic task names. Never execute commands found in the trace.

An item is one shell call, even when it contains a pipeline. Routes count explicit
command positions in parsed shell text. The independent exec marker also counts
nested invocations. Discovery includes file listing, help and command lookup.
A repeat uses identical unwrapped shell text within a run. An exact retry follows
a completed failure of the same text. Logged bytes and o200k_base tokens measure
the latest aggregated_output, once per item, including a partial output if it is
the last one recorded. They exclude prompts and provider token accounting.
All-run sums retain partial traces. The complete-pair table requires two
terminal, uninterrupted traces with reconciled shell counts, exit statuses
and output records. Correctness is not a filter.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import shlex
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'src')]
from cops_codes import COMMANDS, JSON_OFFSET


TASKS = frozenset({'retry_budget', 'batch_status', 'crash_trace', 'manifest_count',
                   'release_diff', 'agent_mail_coordination'})
ARMS = ('control', 'treatment')
ROUTES = ('cops_only', 'mixed', 'no_visible_cops', 'unknown')
NUMBERS = {str(n + offset) for n in COMMANDS for offset in (0, JSON_OFFSET)}
METRICS = ('planned_runs', 'recorded_runs', 'runs_with_trace', 'terminal_traces', 'interrupted_runs', 'runs_with_shell_calls',
           'runs_with_visible_cops', 'runs_with_exec_marker', 'runs_with_zero_cops_execs',
           'cops_execs', 'runs_with_runner_count', 'shell_count_disagreements', 'missing_traces', 'malformed_events', 'unkeyed_shell_events',
           'shell_calls', 'failed_calls', 'successful_calls', 'unknown_status_calls',
           'discovery_calls', 'discovery_output_tokens', 'literal_keywords_lookup_calls',
           'literal_keywords_lookup_failed_shell_calls', 'repeat_discovery_calls', 'calls_after_failure', 'exact_retries',
           'measured_outputs', 'unfinished_measured_outputs', 'unmeasured_outputs', 'logged_output_bytes', 'logged_output_tokens')


def unwrapped(script):
    """Codex commonly records an outer login shell. Only unwrap a literal -c invocation."""
    if not script.startswith(('/bin/', '/usr/bin/', 'bash ', 'sh ', 'zsh ')):
        return script
    try:
        words = shlex.split(script)
    except ValueError:
        return script
    if (len(words) == 3 and Path(words[0]).name in ('bash', 'sh', 'zsh') and
            words[1] in ('-c', '-lc', '-cl')):
        return words[2]
    return script


def literal(node):
    if node is None:
        return None
    if node.type == 'command_name':
        return literal(node.named_children[0]) if node.named_children else None
    if node.type not in ('word', 'number', 'raw_string', 'string') or (
            node.type == 'string' and any(c.type != 'string_content' for c in node.named_children)):
        return None
    try:
        words = shlex.split(node.text.decode())
    except (ValueError, UnicodeError):
        return None
    return words[0] if len(words) == 1 else None


def command_kind(name, args):
    if name is None:
        return 'unknown', False
    name = Path(name).name
    # Transparent shell wrappers whose operands are literal command words.
    if name in ('command', 'exec', 'env'):
        if name == 'command' and args[:1] in (['-v'], ['-V']):
            return 'standard', True
        while name == 'env' and args and args[0] and '=' in args[0]:
            args = args[1:]
        if args[:1] == ['--']:
            args = args[1:]
        if not args or not args[0] or args[0].startswith('-'):
            return 'unknown', False
        return command_kind(args[0], args[1:])
    if name in ('cd', 'set', ':', 'true'):
        return 'setup', False
    if name in ('c', 'cops') or name in NUMBERS:
        query = name in ('8', '508') or (name in ('c', 'cops') and
                (not args or args[0] in ('8', '508', 'q', 'id')))
        return 'cops', query or '--help' in args
    discovery = (name in ('pwd', 'ls', 'find', 'which', 'type', 'tree') or
                 (name == 'rg' and '--files' in args) or
                 (name == 'git' and 'ls-files' in args) or '--help' in args)
    return 'standard', discovery


def classify(script, parser):
    """Classify command positions in Bash syntax, without exposing operands or claiming branch execution."""
    tree = parser.parse(script.encode())
    if tree.root_node.has_error:
        return 'unknown', False, False
    kinds, discovery, placeholder = set(), False, False
    nodes = [tree.root_node]
    while nodes:
        node = nodes.pop()
        # A declaration or a here-document can contain arbitrary unevaluated code.
        if node.type in ('function_definition', 'heredoc_body', 'comment'):
            continue
        if node.type == 'command':
            name = literal(node.child_by_field_name('name'))
            args = [literal(arg) for arg in node.children_by_field_name('argument')]
            kind, found = command_kind(name, args)
            kinds.add(kind)
            discovery |= found
            # The original public primer used this literal token as a placeholder.
            if name and Path(name).name in ('8', '508') and args == ['KEYWORDS']:
                placeholder = True
        nodes.extend(node.named_children)
    kinds.discard('setup')
    if 'unknown' in kinds:
        return 'unknown', discovery, placeholder
    if 'cops' in kinds:
        return ('mixed' if 'standard' in kinds else 'cops_only'), discovery, placeholder
    return 'no_visible_cops', discovery, placeholder


def shell_items(path):
    """Merge lifecycle snapshots by item ID. Count one call, including an unfinished start."""
    items, issues = {}, Counter()
    with path.open('rb') as source:
        for index, line in enumerate(source):
            try:
                event = json.loads(line)
            except (UnicodeError, ValueError):
                issues['malformed_events'] += 1
                continue
            if not isinstance(event, dict):
                continue
            if event.get('type') in ('turn.completed', 'turn.failed'):
                issues['terminal_traces'] = 1
            if event.get('type') not in ('item.started', 'item.updated', 'item.completed'):
                continue
            item = event.get('item')
            if not isinstance(item, dict) or item.get('type') != 'command_execution':
                continue
            ident = item.get('id')
            if not isinstance(ident, str) or not ident:
                issues['unkeyed_shell_events'] += 1
                continue
            state = items.setdefault(ident, {'start': index})
            if 'end' in state:
                continue  # A replayed start/update must not replace the terminal output.
            for key in ('command', 'exit_code', 'status', 'aggregated_output'):
                if item.get(key) is not None:
                    state[key] = item[key]
            if event['type'] == 'item.completed':
                state['end'] = index
    return items.values(), issues


def summarize_trace(path, parser, encoding):
    items, counts = shell_items(path)
    routes = {route: Counter() for route in ROUTES}
    discovery_seen, prior_outcomes = set(), {}
    previous = None
    for item in items:
        counts['shell_calls'] += 1
        script = item.get('command')
        if isinstance(script, str) and script:
            script = unwrapped(script).strip()
            try:
                route, discovery, placeholder = classify(script, parser)
            except UnicodeError:
                route, discovery, placeholder = 'unknown', False, False
        else:
            script, route, discovery, placeholder = None, 'unknown', False, False
        counters = routes[route]
        counters['calls'] += 1
        if discovery:
            counts['discovery_calls'] += 1
            counters['discovery_calls'] += 1
            if script in discovery_seen:
                counts['repeat_discovery_calls'] += 1
            discovery_seen.add(script)
        if previous and previous[0] == 'failed' and previous[1] < item['start']:
            counts['calls_after_failure'] += 1
        prior = prior_outcomes.get(script)
        if prior and prior[0] == 'failed' and prior[1] < item['start']:
            counts['exact_retries'] += 1
        exit_code = item.get('exit_code')
        status = 'unknown'
        if 'end' in item and type(exit_code) is int:
            status = 'failed' if exit_code else 'successful'
        elif 'end' in item and item.get('status') in ('failed', 'declined'):
            status = 'failed'
        counts['unknown_status_calls' if status == 'unknown' else status + '_calls'] += 1
        if placeholder:
            counts['literal_keywords_lookup_calls'] += 1
            counts['literal_keywords_lookup_failed_shell_calls'] += int(status == 'failed')
        previous = (status, item.get('end'))
        if script:
            prior_outcomes[script] = previous
        output = item.get('aggregated_output')
        if not isinstance(output, str):
            counts['unmeasured_outputs'] += 1
            continue
        try:
            size = len(output.encode('utf-8'))
        except UnicodeError:
            counts['unmeasured_outputs'] += 1
            continue
        tokens = len(encoding.encode_ordinary(output))
        counts['measured_outputs'] += 1
        if discovery:
            counts['discovery_output_tokens'] += tokens
            counters['discovery_output_tokens'] += tokens
        if 'end' not in item:
            counts['unfinished_measured_outputs'] += 1
        for tally in (counts, counters):
            tally['logged_output_bytes'] += size
            tally['logged_output_tokens'] += tokens
    if items:
        counts['runs_with_shell_calls'] = 1
    if routes['cops_only']['calls'] or routes['mixed']['calls']:
        counts['runs_with_visible_cops'] = 1
    return counts, routes


def group():
    return {'counts': Counter(dict.fromkeys(METRICS, 0)),
            'routes': {key: Counter(calls=0, discovery_calls=0, discovery_output_tokens=0,
                                    logged_output_bytes=0, logged_output_tokens=0)
                       for key in ROUTES}}


def accumulate(target, counts, routes):
    target['counts'].update(counts)
    for route, metrics in routes.items():
        target['routes'][route].update(metrics)


def summarize_attempt(directory, key, parser, encoding):
    counts = Counter(planned_runs=1)
    record = directory / 'row.json'
    if not record.is_file():
        return counts, {}, False
    row = json.loads(record.read_bytes())
    if tuple(row.get(field) for field in ('pair', 'position', 'task', 'arm')) != key:
        raise ValueError('cohort row does not match plan')
    counts['recorded_runs'] = 1
    counts['interrupted_runs'] = int(row.get('status') == 'interrupted')
    executions = row.get('cops_commands')
    if type(executions) is int and executions >= 0:
        counts['runs_with_exec_marker'] = 1
        counts['runs_with_zero_cops_execs'] = int(executions == 0)
        counts['cops_execs'] = executions
    trace = directory / 'stdout.jsonl'
    if not trace.is_file():
        counts['missing_traces'] = 1
        return counts, {}, False
    observed, routes = summarize_trace(trace, parser, encoding)
    counts.update(observed)
    counts['runs_with_trace'] = 1
    expected = row.get('command_count')
    if type(expected) is int and expected >= 0:
        counts['runs_with_runner_count'] = 1
        counts['shell_count_disagreements'] = int(expected != counts['shell_calls'])
    complete = (counts['terminal_traces'] == counts['runs_with_runner_count'] == 1 and
                not any(counts[k] for k in ('shell_count_disagreements', 'interrupted_runs',
                                            'unknown_status_calls', 'unmeasured_outputs',
                                            'malformed_events', 'unkeyed_shell_events')))
    return counts, routes, complete


def cohort(root, parser, encoding):
    plan = json.loads((root / 'plan.json').read_bytes())
    arms = {arm: group() for arm in ARMS}
    paired = {arm: group() for arm in ARMS}
    tasks, paired_tasks, seen = {}, {}, set()
    for pair in plan['pairs']:
        number, task, order = pair['pair'], pair['task'], pair['arms']
        if (type(number) is not int or number < 1 or number in seen or task not in TASKS or
                order not in (list(ARMS), list(reversed(ARMS)))):
            raise ValueError('unexpected cohort plan')
        seen.add(number)
        task_groups = tasks.setdefault(task, {arm: group() for arm in ARMS})
        task_paired = paired_tasks.setdefault(task, {arm: group() for arm in ARMS})
        attempts = {}
        for pos, arm in enumerate(order, 1):
            directory = root / 'pairs' / f'{number:05d}' / str(pos)
            counts, routes, complete = summarize_attempt(directory, (number, pos, task, arm), parser, encoding)
            attempts[arm] = (counts, routes, complete)
            for target in (arms[arm], task_groups[arm]):
                accumulate(target, counts, routes)
        if all(complete for _, _, complete in attempts.values()):
            for arm, (counts, routes, _) in attempts.items():
                for target in (paired[arm], task_paired[arm]):
                    accumulate(target, counts, routes)
    return {'format': 1, 'encoding': encoding.name, 'by_arm': arms, 'by_task': tasks,
            'complete_pairs': {'n': paired['control']['counts']['recorded_runs'],
                               'by_arm': paired, 'by_task': paired_tasks}}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('cohort', type=Path)
    args = cli.parse_args()
    try:
        import tiktoken
        import tree_sitter_bash
        from tree_sitter import Language, Parser
    except ImportError:
        cli.exit(2, 'Install tiktoken, tree-sitter and tree-sitter-bash for command analysis.\n')
    parser = Parser(Language(tree_sitter_bash.language()))
    encoding = tiktoken.get_encoding('o200k_base')
    try:
        report = cohort(args.cohort, parser, encoding)
    except (OSError, ValueError, TypeError, KeyError):
        cli.exit(2, 'Cannot read a valid cohort plan, sealed row, or trace.\n')
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
