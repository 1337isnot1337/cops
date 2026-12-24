"""Sum recorded usage without returning any transcript text."""
from collections import Counter
from contextlib import nullcontext
import json
import math
import os
from pathlib import Path
import sys

from cops import CopsError, MAX_JSON_BYTES, check_search_output, emit, open_input, output_flags, page_number


def token_weights(value):
    from argparse import ArgumentTypeError
    from fractions import Fraction
    import re
    parts = value.split(',')
    if len(parts) not in (2, 3) or not all(re.fullmatch(r'(?:[0-9]+|[0-9]*\.[0-9]+)', s)
                                          and len(s) <= 18 for s in parts):
        raise ArgumentTypeError('expected nonnegative decimal READ,OUTPUT[,WRITE] weights')
    return tuple(map(Fraction, parts if len(parts) == 3 else [*parts, '1']))


def add_tokens(commands):
    p = commands.add_parser('tokens', help='compare saved runs',
                            usage='%(prog)s [-dp] [--usd | -w READ,OUTPUT[,WRITE]] [-m PERCENT] FILE... [:: FILE...]')
    p.add_argument('-p', '--paired', action='store_true',
                   help='pair files in order across :: and count how often usage fell')
    p.add_argument('-d', '--detail', action='store_true',
                   help='show calls, cache reads/writes and Claude CLI turns/cost. JSON adds tool and command counts')
    basis = p.add_mutually_exclusive_group()
    basis.add_argument('--usd', action='store_true', help='report and check Claude CLI cost estimates in USD')
    basis.add_argument('-w', '--weights', type=token_weights, metavar='READ,OUTPUT[,WRITE]',
                       help='weight cache reads, output and cache writes relative to plain input (write defaults to 1)')
    p.add_argument('-m', '--min-saved', type=page_number, metavar='PERCENT',
                   help='exit 1 below this saving in total tokens, -w units or --usd (whole percent from 0 to 100)')
    p.add_argument('files', nargs='+', metavar='FILE',
                   help='CLI JSON or JSONL, optionally gzipped. Use - for stdin, :: between groups')
    output_flags(p)
    p.set_defaults(handler=tokens)


def unique(pairs):
    record = dict(pairs)
    if len(record) != len(pairs):
        raise ValueError
    return record


def token_count(n):
    if type(n) is not int or not 0 <= n < 2**63:
        raise ValueError
    return n


def usage(data, claude=False):
    def count(key):
        return token_count(data[key])

    incoming, outgoing = count('input_tokens'), count('output_tokens')
    writes = 0
    if claude:
        cached = count('cache_read_input_tokens')
        writes = count('cache_creation_input_tokens')
        incoming += cached + writes
    else:
        cached = count('cached_input_tokens')
        if 'cache_write_input_tokens' in data:
            writes = count('cache_write_input_tokens')
    if cached + writes > incoming or incoming + outgoing == 0:
        raise ValueError
    if 'total_tokens' in data and count('total_tokens') != incoming + outgoing:
        raise ValueError
    return incoming, cached, outgoing, writes


def google_tool_key(name):
    # Keep the per-file counters flat. Never copy a custom tool name into the report.
    known = ('read_file', 'read_many_files', 'run_shell_command', 'run_command', 'glob',
             'grep_search', 'list_directory', 'write_file', 'replace')
    return 'tool:' + (name if name in known else 'other')


def agy_usage(data):
    # A step can read more cached tokens than its entire reported input.
    plain, cached, output, thoughts, total = (
        token_count(data[k]) for k in ('input_tokens', 'cache_read_tokens', 'output_tokens',
                                       'thinking_tokens', 'total_tokens'))
    if plain + output != total or thoughts > output:
        raise ValueError
    return plain, cached, output, thoughts


def agy_log(init, rows, seen):
    session = init['conversation_id']
    key = 'antigravity-cli', session
    if not isinstance(session, str) or not session.strip() or key in seen:
        raise ValueError
    seen.add(key)
    totals = (0, 0, 0, 0)
    steps = {}  # Active steps keep their type. A completed index cannot be reused.
    counts = Counter()
    for _, row in rows:
        event = row['event']
        if event not in ('result', 'step_update'):
            raise ValueError
        record = row[event]
        if record['conversation_id'] != session:
            raise ValueError
        if event == 'result':
            if next(rows, None) is not None or any(steps.values()):
                raise ValueError
            if agy_usage(record['usage']) != totals or not any(totals):
                raise ValueError
            plain, cached, output, thoughts = totals
            counts['thoughts'] = thoughts
            incomplete = record['status'] != 'SUCCESS' or record.get('response') is None
            return 'antigravity-cli', (plain + cached, cached, output, 0), incomplete, counts
        index = token_count(record['step_index'])
        kind = record['step_type']
        if not isinstance(kind, str) or not kind or steps.get(index, kind) != kind:
            raise ValueError
        if record['state'] == 'ACTIVE':
            steps[index] = kind
            continue
        if record['state'] != 'DONE':
            raise ValueError
        steps[index] = None
        if kind == 'tool':
            counts['calls'] += 1
            counts[google_tool_key(record.get('tool_name'))] += 1
        if 'usage' in record:
            values = agy_usage(record['usage'])
            totals = tuple(a + b for a, b in zip(totals, values))
    raise ValueError


def gemini_log(row, rows, seen):
    # Gemini CLI's full JSON report includes per-role copies of the model
    # counters. Only the per-model totals partition the session.
    session = row['session_id']
    key = 'gemini-cli', session
    if not isinstance(session, str) or not session.strip() or key in seen or next(rows, None) is not None:
        raise ValueError
    seen.add(key)
    stats = row['stats']
    tools = stats['tools']
    counts = Counter(calls=token_count(tools['totalCalls']))
    remaining = counts['calls']
    for name, item in tools.get('byName', {}).items():
        n = token_count(item['count'])
        counts[google_tool_key(name)] += n
        remaining -= n
    if remaining < 0:
        raise ValueError
    if remaining:
        counts['tool:other'] += remaining
    incoming = cached = outgoing = 0
    for model in stats['models'].values():
        t = model['tokens']
        prompt, read, plain, answer, thoughts, tool, total = (
            token_count(t[k]) for k in ('prompt', 'cached', 'input', 'candidates', 'thoughts', 'tool', 'total'))
        if plain + read != prompt or prompt + tool + answer + thoughts != total:
            raise ValueError
        incoming += prompt + tool
        cached += read
        outgoing += answer + thoughts
        counts['thoughts'] += thoughts
        counts['tool_input'] += tool
    if not incoming + outgoing:
        raise ValueError
    incomplete = 'error' in row or not isinstance(row.get('response'), str)
    return 'gemini-cli', (incoming, cached, outgoing, 0), incomplete, counts


def claude_details(data, counts):
    """Read optional parts of the final usage, never add them to the totals."""
    creation = data.get('cache_creation')
    if isinstance(creation, dict):
        short = creation.get('ephemeral_5m_input_tokens')
        long = creation.get('ephemeral_1h_input_tokens')
        if (all(type(n) is int and n >= 0 for n in (short, long))
                and short + long == data['cache_creation_input_tokens']):
            counts['writes_5m'] += short
            counts['writes_1h'] += long

    output = data.get('output_tokens_details')
    thoughts = output.get('thinking_tokens') if isinstance(output, dict) else None
    if type(thoughts) is int and 0 <= thoughts <= data['output_tokens']:
        counts['thoughts'] += thoughts
    elif data['output_tokens']:
        counts['missing_thoughts'] += 1


def claude_counters(models):
    if not isinstance(models, dict) or not models:
        return None
    counters = {}
    fields = ('inputTokens', 'cacheReadInputTokens', 'outputTokens', 'cacheCreationInputTokens')
    for name, model in models.items():
        if not isinstance(model, dict):
            return None
        counts = tuple(model.get(key) for key in fields)
        if any(type(n) is not int or n < 0 for n in counts):
            return None
        counters[name] = counts
    return counters


def claude_cost(row, values):
    # On resume, modelUsage and total_cost_usd can include previous invocations.
    recent = row.get('model_usage_since_last_result')
    models = recent if 'model_usage_since_last_result' in row else row.get('modelUsage')
    incoming, cached, outgoing, writes = values
    counts = claude_counters(models)
    if not counts:
        return None, None
    totals = tuple(sum(column) for column in zip(*counts.values()))
    expected = incoming - cached - writes, cached, outgoing, writes
    if totals != expected:
        if not recent:
            return None, None
        fields = ('input_tokens', 'cache_read_input_tokens', 'output_tokens', 'cache_creation_input_tokens')
        return None, {k: n - m for k, n, m in zip(fields, totals, expected) if n != m}
    costs = [m.get('costUSD') for m in models.values()]
    if any(type(c) not in (int, float) or not 0 <= c < 2**63 for c in costs):
        return None, None
    # Keep decimal sums exact for thresholds, e.g. 0.1 + 0.2 versus 0.3.
    from fractions import Fraction
    return sum(Fraction(str(c)) for c in costs), None


def mismatch_text(gap):
    delta = ', '.join(f'{key} {value:+}' for key, value in gap['delta'].items())
    return f"input {gap['input']}, line {gap['line']} (model increment minus usage, {delta})"


def claude_balance(counters):
    # Exports can differ in whether idle models are listed.
    return frozenset((name, values) for name, values in counters.items() if any(values))


def claude_repeated_charge(row, values, seen):
    """Require a matching earlier balance in the supplied results, in either file order."""
    cumulative = claude_counters(row.get('modelUsage'))
    if not cumulative:
        return False
    session = row['session_id']
    balance = claude_balance(cumulative)
    seen.add(('claude-balance', session, balance))
    if ('claude-prefix', session, balance) in seen:
        return True
    recent = claude_counters(row.get('model_usage_since_last_result'))
    if not recent or any(name not in cumulative and any(v) for name, v in recent.items()):
        return False
    # A mismatch alone can reflect auxiliary work. Require usage to equal the
    # cumulative totals, with the difference accounted for model by model.
    incoming, cached, outgoing, writes = values
    if tuple(map(sum, zip(*cumulative.values()))) != (incoming - cached - writes, cached, outgoing, writes):
        return False
    prior = set()
    for name, counts in cumulative.items():
        delta = recent.get(name, (0, 0, 0, 0))
        if counts != delta:
            remainder = tuple(a - b for a, b in zip(counts, delta))
            if min(remainder) < 0:
                return False
            prior.add((name, remainder))
    # An omitted helper may be new or idle. Require evidence on an explicit
    # model, then check for the exact earlier balance with or without helpers.
    explicit = frozenset((name, v) for name, v in prior if name in recent)
    if not explicit:
        return False
    for prefix in {explicit, frozenset(prior)}:
        seen.add(('claude-prefix', session, prefix))
        if ('claude-balance', session, prefix) in seen:
            return True
    return False


def check_claude_overlap(row, cli, seen):
    session = row.get('session_id' if cli else 'sessionId')
    if not isinstance(session, str) or not session.strip():
        return
    if row['type'] == 'assistant':
        event = row.get('uuid')
        if not isinstance(event, str) or not event.strip():
            return
        marker = ('event', event)
    else:
        # Result-only JSON has no assistant events. Match the session's
        # cumulative cost-state using API time and counters for each model.
        elapsed = row.get('duration_api_ms' if cli else 'totalAPIDuration')
        if type(elapsed) is not int or elapsed <= 0:
            return
        balance = claude_balance(claude_counters(row.get('modelUsage')) or {})
        if not balance:
            return
        marker = (elapsed, balance)
    if ('claude-export', session, marker, not cli) in seen:
        raise CopsError('Claude session overlaps a CLI export')
    seen.add(('claude-export', session, marker, cli))


def log_rows(stream, number):
    """Read JSONL or a pretty-printed Claude array or Gemini object."""
    decode = json.JSONDecoder(object_pairs_hook=unique).decode  # json.loads would build a decoder for every line.
    for line, raw in enumerate(iter(lambda: stream.readline(MAX_JSON_BYTES + 1), b''), 1):
        if raw.strip() in (b'[', b'{'):
            raw += stream.read(MAX_JSON_BYTES + 1 - len(raw))
        if len(raw) > MAX_JSON_BYTES:
            raise CopsError(f'input {number}, line {line}: exceeds 32 MiB')
        if raw.isspace():
            continue
        try:
            record = decode(raw.decode('utf-8'))
            if not isinstance(record, list):
                yield line, record
                continue
            if not record or record[-1]['type'] != 'result':
                raise ValueError
            session = record[-1]['session_id']
            for event in record:
                if event['session_id'] != session or (event['type'] == 'result' and event is not record[-1]):
                    raise ValueError
                yield line, event
        except (KeyError, TypeError, ValueError, RecursionError):
            raise CopsError(f'input {number}, line {line}: invalid or conflicting usage record') from None


def leading_id(command):
    """None for missing text, '' for other commands. Never retain operands."""
    if isinstance(command, list) and all(isinstance(arg, str) for arg in command):
        from shlex import join
        command = join(command)
    if not isinstance(command, str) or not command.strip():
        return None
    import re
    # Codex often records the login shell around a literal command.
    text = command.strip()
    shell = re.fullmatch(r'''(?:/(?:usr/)?bin/)?(?:bash|sh|zsh|fish) +-(?:lc|cl|c) +(?:(["'])(.*)\1|(\S+))''',
                         text, re.S)
    if shell:
        text = (shell[3] or shell[2]).lstrip()
    # Skip simple shell assignments only. Never cross a separator or guess at quoted values.
    match = re.match(r'(?:[A-Za-z_][A-Za-z0-9_]*=[A-Za-z0-9_./+@%:,=-]*[ \t]+)*'
                     r'(?:(?:command|exec)[ \t]+)?(?:cops[ \t]+)?([1-9][0-9]{0,2})(?=\s|$)', text)
    if match:
        from cops_codes import COMMANDS, JSON_OFFSET
        if int(match[1]) % JSON_OFFSET in COMMANDS:
            return match[1]
    return ''


def count_command(counts, code):
    if code is not None:
        counts['commands_with_text'] += 1
        if code:
            counts[code] += 1


def tool_label(name):
    # Only expose fixed built-in labels, never custom tool or server names.
    builtins = ('Bash', 'Read', 'Grep', 'Glob', 'Edit', 'MultiEdit', 'Write', 'NotebookEdit')
    return name if name in builtins else 'other'


def claude_denials(row):
    items = row.get('permission_denials')
    if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
        return None
    return Counter(tool_label(item.get('tool_name')) for item in items)


def claude_tool(tools, block):
    key, name, data = block['id'], tool_label(block.get('name')), block.get('input')
    code = leading_id(data.get('command')) if name == 'Bash' and isinstance(data, dict) else None
    previous = tools.get(key)
    if not previous or previous[0] == 'other' or (previous == ('Bash', None) and name == 'Bash'):
        tools[key] = name, code


def exec_item(row, counts, wrappers, nested):
    """Count a Codex exec wrapper once, or the standalone action when there is none."""
    item = row.get('item')
    if not isinstance(item, dict):
        return
    kind, key = item.get('type'), item.get('id')
    started = row['type'] == 'item.started'
    if kind == 'tool_call':
        if started:
            if item.get('tool') == 'exec':
                wrappers.add(key)
        else:
            wrappers.discard(key)
            counts['calls'] += 1
            counts['exec_tool_calls'] += item.get('tool') == 'exec'
    elif kind in ('command_execution', 'file_change'):
        key = (kind, key) if type(key) in (str, int) and key != '' else None
        code = leading_id(item.get('command')) if kind == 'command_execution' else None
        if started:
            # A command can outlive the wrapper that launched it.
            nested[key] = bool(wrappers), code
        else:
            counts[kind] += 1
            wrapped, first = nested.pop(key, (bool(wrappers), None))
            if kind == 'command_execution':
                count_command(counts, first if code is None else code)
            if not wrapped:
                counts['calls'] += 1


def app_usage(data):
    return usage(dict(input_tokens=data['inputTokens'], cached_input_tokens=data['cachedInputTokens'],
                      cache_write_input_tokens=data.get('cacheWriteInputTokens', 0),
                      output_tokens=data['outputTokens'], total_tokens=data['totalTokens']))


def count_update(counts, values):
    if not counts['usage_updates']:
        counts['first_input'], counts['first_cached'], counts['first_output'], counts['first_writes'] = values
    counts['usage_updates'] += 1


def app_log(rows, number, seen, detail):
    """One fresh app-server thread. Check each cumulative update against its increment."""
    thread = active = last = None
    turns, tools = set(), set()
    pending = {}
    totals = (0, 0, 0, 0)
    counts = Counter()
    for line, row in rows:
        try:
            if 'type' in row or 'error' in row:
                raise ValueError
            if 'id' in row and 'result' in row and 'method' not in row:
                continue  # RPC replies can repeat an entire turn.
            method, params = row['method'], row['params']
            if not isinstance(method, str) or not isinstance(params, dict):
                raise ValueError
            if method == 'thread/started':
                if thread is not None:
                    raise ValueError
                thread = params['thread']['id']
                if not isinstance(thread, str) or not thread.strip():
                    raise ValueError
                if ('codex-exec', thread) in seen or ('codex-session', thread) in seen:
                    raise CopsError(f'input {number}: repeated or overlapping Codex thread')
                seen.add(('codex-session', thread))
                continue
            if method == 'error' and params.get('willRetry') is not True:
                raise ValueError
            if method == 'item/started':
                item = params['item']
                if item['type'] == 'commandExecution':
                    key = (active, item['id'])
                    if (not active or params['turnId'] != active or params['threadId'] != thread
                            or not isinstance(item['id'], str) or not item['id'] or key in pending
                            or item['id'] in tools):
                        raise ValueError
                    pending[key] = item.get('command')
                continue
            if method not in ('turn/started', 'turn/completed', 'item/completed', 'thread/tokenUsage/updated'):
                continue
            if not thread or params['threadId'] != thread:
                raise ValueError
            if method == 'turn/started':
                key = params['turn']['id']
                if (active or not isinstance(key, str) or not key.strip() or key in turns
                        or params['turn']['status'] != 'inProgress'):
                    raise ValueError
                active, checkpoint = key, totals
                turns.add(key)
                tools.clear()
            elif method == 'item/completed' and params['turnId'] != active:
                # A shell process can end after its original turn. Only a matching
                # start can authorize this exception to the active-turn check.
                item = params['item']
                command = pending.pop((params['turnId'], item['id']))
                if (item['type'] != 'commandExecution' or not command or item.get('command') != command
                        or item.get('status') not in ('completed', 'failed') or type(item.get('exitCode')) is not int):
                    raise ValueError
                counts['late_commands'] += 1
                if detail:
                    counts['calls'] += 1
                    counts['command_execution'] += 1
                    count_command(counts, leading_id(command))
            elif not active:
                raise ValueError
            elif method == 'turn/completed':
                turn = params['turn']
                if (turn['id'] != active or checkpoint == totals or turn['status'] != 'completed'
                        or turn.get('error') is not None):
                    raise ValueError
                active = None
            elif params['turnId'] != active:
                raise ValueError
            elif method == 'thread/tokenUsage/updated':
                update = params['tokenUsage']
                current = app_usage(update['total'])
                delta = app_usage(update['last'])
                if current == totals and delta == last and checkpoint != totals:
                    continue
                if tuple(a - b for a, b in zip(current, totals)) != delta:
                    raise ValueError
                count_update(counts, current)
                totals, last = current, delta
            else:
                item = params['item']
                kind = item['type']
                if kind == 'commandExecution':
                    pending.pop((active, item['id']), None)
                if kind == 'agentMessage' and item.get('phase') == 'final_answer':
                    # The final response has its own charge. There is no later
                    # increment to reveal a missing update on the last turn.
                    checkpoint = totals
                elif detail and kind in ('commandExecution', 'fileChange', 'mcpToolCall', 'dynamicToolCall',
                                         'webSearch', 'imageView'):
                    if not isinstance(item['id'], str) or not item['id'] or item['id'] in tools:
                        raise ValueError
                    tools.add(item['id'])
                    counts['calls'] += 1
                    if kind == 'commandExecution':
                        counts['command_execution'] += 1
                        count_command(counts, leading_id(item.get('command')))
                    elif kind == 'fileChange':
                        counts['file_change'] += 1
        except (AttributeError, KeyError, TypeError, ValueError, RecursionError):
            raise CopsError(f'input {number}, line {line}: invalid or conflicting usage record') from None
    if active or not turns:
        raise CopsError(f'input {number}: unfinished turn or missing usage')
    counts['unfinished_commands'] = len(pending)
    return 'codex-app', totals, False, counts


def read_log(stream, number, messages, seen, claude_tools, results, *, comparing=False):
    mode = None
    detail = claude_tools is not None
    waiting = active = pending = interrupted = saw_assistant = False
    task_start, answered = None, False
    totals = (0, 0, 0, 0)
    counts, wrappers, nested = Counter(), set(), {}
    session = None
    cli_session = None
    fingerprint = None

    def finish_exec():
        if fingerprint is not None:
            key = 'codex-invocation', fingerprint.digest()
            if key in seen:
                raise CopsError(f'input {number}: repeated Codex invocation')
            seen.add(key)

    rows = log_rows(stream, number)
    for i, (line, row) in enumerate(rows):
        try:
            if i == 0 and isinstance(row, dict) and 'type' not in row:
                if row.get('event') == 'init' and 'conversation_id' in row:
                    return agy_log(row, rows, seen)
                if 'stats' in row:
                    return gemini_log(row, rows, seen)
                from itertools import chain
                return app_log(chain([(line, row)], rows), number, seen, detail)
            kind = row['type']
            if i == 0 and kind == 'init' and 'model' in row and 'session_id' in row:
                raise CopsError(f'input {number}: use Gemini CLI -o json for thought and tool token counts')
            if kind == 'thread.started':
                if waiting or active or mode not in (None, 'codex-exec'):
                    raise ValueError
                waiting = True
                nested.clear()
                finish_exec()
                fingerprint = None
                thread = row.get('thread_id')
                if isinstance(thread, str) and thread.strip():
                    # Resumes share a thread ID. Only reject identical exports or
                    # overlap with the cumulative session for the same thread.
                    import hashlib
                    if ('codex-session', thread) in seen:
                        raise CopsError(f'input {number}: Codex session overlaps an exec log')
                    seen.add(('codex-exec', thread))
                    fingerprint = hashlib.sha256()
                    canonical = json.JSONEncoder(sort_keys=True, ensure_ascii=False).encode
            if fingerprint is not None:
                # Compare parsed records even if a JSONL filter reordered keys.
                fingerprint.update(canonical(row).encode('utf-8', 'surrogatepass'))
                fingerprint.update(b'\n')
            init = kind == 'system' and row.get('subtype') == 'init' and 'session_id' in row
            streaming = kind in ('assistant', 'user', 'stream_event') and (
                mode == 'claude-cli' or ('parent_tool_use_id' in row and 'session_id' in row))
            if init or kind == 'result' or streaming:
                sid = row['session_id']
                if mode not in (None, 'claude-cli') or not isinstance(sid, str) or not sid.strip():
                    raise ValueError
                if init:
                    interrupted |= pending
                    saw_assistant = False
                elif cli_session and sid != cli_session:
                    raise ValueError
                mode = 'claude-cli'
                pending = kind != 'result'
                cli_session = sid if pending else None
                if kind not in ('assistant', 'result'):
                    continue
            if comparing and (kind in ('assistant', 'result') or (kind == 'cost-state' and mode == 'claude')):
                check_claude_overlap(row, mode == 'claude-cli', seen)
            if kind == 'response_item':
                item = row.get('payload')
                if isinstance(item, dict) and item.get('type') in ('function_call', 'custom_tool_call'):
                    counts['calls'] += 1
                elif (pending and isinstance(item, dict) and item.get('type') == 'message'
                      and item.get('role') == 'assistant' and item.get('phase') == 'final_answer'):
                    answered = True
                continue
            if kind in ('item.started', 'item.completed'):
                if detail:
                    exec_item(row, counts, wrappers, nested)
                continue
            if kind == 'session_meta':
                if mode:
                    raise ValueError
                # A fork can include the parent's metadata before any usage.
                key = row['payload']['id']
                if not isinstance(key, str) or not key.strip():
                    raise ValueError
                session = session or key
                continue
            if kind == 'turn.started' and not active:
                wrappers.clear()
                # Identified actions can finish in another turn of the same invocation.
                nested.pop(None, None)
                waiting = False
                active = True
                continue
            if kind == 'turn.completed' and active:
                if row.get('status', 'completed') != 'completed' or row.get('error') is not None:
                    raise ValueError
                active = False
                source, values = 'codex-exec', usage(row['usage'])
            elif kind == 'event_msg':
                tag = row['payload']['type']
                if detail and tag == 'item_completed':
                    item = row['payload'].get('item')
                    if isinstance(item, dict):
                        if item.get('type') == 'CommandExecution':
                            counts['command_execution'] += 1
                            count_command(counts, leading_id(item.get('command')))
                        elif item.get('type') == 'FileChange':
                            counts['file_change'] += 1
                if tag == 'task_started':
                    # The snapshot can precede the answer or follow task_complete.
                    interrupted |= pending or (answered and totals == task_start)
                    task_start, answered = totals, False
                    pending = True
                elif tag == 'task_complete':
                    answered |= pending and bool(row['payload'].get('last_agent_message'))
                    pending = False
                elif tag == 'agent_message' and pending and row['payload'].get('phase') == 'final_answer':
                    answered = True
                elif tag in ('turn_aborted', 'error'):
                    interrupted = True
                if tag != 'token_count':
                    continue
                info = row['payload']['info']
                if info is None:  # A rate limit update without usage.
                    continue
                source, values = 'codex-session', usage(info['total_token_usage'])
            elif kind == 'result':
                source, values = 'claude-cli', usage(row['usage'], claude=True)
                if detail:
                    claude_details(row['usage'], counts)
                key = row.get('uuid', row['session_id'])
                if not isinstance(key, str) or not key.strip() or key in results:
                    raise ValueError
                interrupted |= (row.get('is_error', False) is not False or row.get('subtype') != 'success'
                                or row.get('terminal_reason', 'completed') != 'completed'
                                or row.get('api_error_status') is not None)
                interrupted |= claude_repeated_charge(row, values, seen)
                turns = row.get('num_turns')
                if turns is not None and (type(turns) is not int or not 0 <= turns < 2**63):
                    raise ValueError
                cost, delta = claude_cost(row, values) if detail else (None, None)
                gap = dict(input=number, line=line, delta=delta) if delta else None
                results[key] = (turns, cost, not saw_assistant, claude_denials(row) if detail else None, gap)
                saw_assistant = False
            elif kind == 'assistant':
                message = row['message']
                content = message.get('content')
                if detail and isinstance(content, list):
                    for block in content:
                        if isinstance(block, dict) and block.get('type') == 'tool_use' and block.get('id'):
                            claude_tool(claude_tools, block)
                if mode == 'claude-cli':
                    saw_assistant = True
                    continue  # Streaming assistant usage can precede the final output count.
                key = message['id']
                if not isinstance(key, str) or not key.strip():
                    raise ValueError
                source, values = 'claude', usage(message['usage'], claude=True)
                if key in messages:
                    if messages[key] != values:
                        raise ValueError
                    values = (0, 0, 0, 0)
                else:
                    messages[key] = values
            elif not isinstance(kind, str) or kind.startswith('turn.') or kind == 'error':
                raise ValueError
            else:
                continue
            if mode and mode != source:
                raise ValueError
            mode = source
            if mode == 'codex-session':
                if (any(new < old for new, old in zip(values, totals)) or
                        values[0] - values[1] - values[3] < totals[0] - totals[1] - totals[3]):
                    raise ValueError
                if values != totals:
                    count_update(counts, values)
                totals = values
            else:
                totals = tuple(a + b for a, b in zip(totals, values))
        except (AttributeError, KeyError, TypeError, ValueError, RecursionError):
            raise CopsError(f'input {number}, line {line}: invalid or conflicting usage record') from None
    if active or waiting or not mode or (mode == 'claude-cli' and not any(totals)):
        raise CopsError(f'input {number}: unfinished turn or missing usage')
    finish_exec()
    if session:
        if ('codex-exec', session) in seen:
            raise CopsError(f'input {number}: Codex session overlaps an exec log')
        if ('codex-session', session) in seen:
            raise CopsError(f'input {number}: invalid or repeated session')
        seen.add(('codex-session', session))
    return mode, totals, pending or interrupted or (answered and totals == task_start), counts


def group(files, detail, seen, *, breakdown=False, comparing=False, samples=None):
    messages, results = {}, {}
    claude_tools = {} if detail else None
    mode = None
    counts = Counter()
    incoming = cached = outgoing = writes = incomplete = 0
    for i, name in enumerate(files, 1):
        file_messages, file_results = ({}, {}) if samples is not None else (messages, results)
        with (nullcontext(sys.stdin.buffer) if name == '-' else open_input(Path(name))) as stream:
            st = os.fstat(stream.fileno())
            identity = st.st_dev, st.st_ino
            if identity in seen:
                raise CopsError(f'input {i}: repeated file')
            seen.add(identity)
            source, (a, b, c, w), partial, count = read_log(
                stream, i, file_messages, seen, claude_tools, file_results, comparing=comparing)
        if mode and mode != source:
            raise CopsError('use one log format per group')
        if samples is not None:
            # Ordinary groups deduplicate split messages. Matched files must be independent.
            if not messages.keys().isdisjoint(file_messages) or not results.keys().isdisjoint(file_results):
                raise CopsError('paired files share a usage record')
            messages.update(file_messages)
            results.update(file_results)
            costs = [cost for _, cost, _, _, _ in file_results.values()]
            samples.append(dict(total_tokens=a + c, uncached_plus_output=a - b + c,
                                plain_input_tokens=a - b - w, cached_input_tokens=b,
                                cache_creation_input_tokens=w, output_tokens=c,
                                reported_cost_usd=sum(costs) if costs and None not in costs else None))
        mode = source
        incoming += a
        cached += b
        outgoing += c
        writes += w
        counts.update(count)
        incomplete += partial
    # Within one group, a Claude message can span multiple records and files.
    # Across groups, the same charge would contaminate both sides.
    keys = {'claude': messages, 'claude-cli': results}.get(mode, ())
    for key in keys:
        if (mode, key) in seen:
            raise CopsError('comparison groups share a usage record')
        seen.add((mode, key))
    result = dict(format=mode, files=len(files), incomplete=incomplete, input_tokens=incoming,
                  cached_input_tokens=cached, output_tokens=outgoing, total_tokens=incoming + outgoing,
                  uncached_plus_output=incoming - cached + outgoing)
    if detail:
        result.update(plain_input_tokens=incoming - cached - writes, cache_creation_input_tokens=writes,
                      tool_calls=counts['calls'] + len(claude_tools))
        if breakdown and mode in ('claude', 'claude-cli'):
            result['tool_counts'] = dict(Counter(name for name, _ in claude_tools.values()))
            for _, code in claude_tools.values():
                count_command(counts, code)
        if breakdown and mode in ('gemini-cli', 'antigravity-cli'):
            result['tool_counts'] = {k.removeprefix('tool:'): n for k, n in counts.items()
                                     if k.startswith('tool:') and n}
        if breakdown:
            recorded = counts['commands_with_text']
            ids = {key: n for key, n in counts.items() if key.isdecimal()}
            result.update(commands_with_text=recorded, numeric_commands=ids if recorded else None)
        if mode == 'antigravity-cli':
            result.update(thought_tokens=counts['thoughts'], reported_total_tokens=incoming - cached + outgoing)
        if mode == 'gemini-cli':
            result.update(thought_tokens=counts['thoughts'], tool_input_tokens=counts['tool_input'])
        if mode in ('codex-exec', 'codex-app', 'codex-session'):
            result.update(command_executions=counts['command_execution'], file_change_items=counts['file_change'])
        if breakdown and mode == 'codex-exec':
            result['exec_tool_calls'] = counts['exec_tool_calls']
        if breakdown and mode in ('codex-session', 'codex-app'):
            result['usage_updates'] = counts['usage_updates']
            result['first_update'] = dict(input_tokens=counts['first_input'],
                                          cached_input_tokens=counts['first_cached'],
                                          cache_creation_input_tokens=counts['first_writes'],
                                          output_tokens=counts['first_output'],
                                          uncached_plus_output=counts['first_input'] - counts['first_cached']
                                          + counts['first_output'])
        if breakdown and mode == 'codex-app':
            result.update(late_commands=counts['late_commands'], unfinished_commands=counts['unfinished_commands'])
        if results:
            turns, costs, result_only, denials, gaps = zip(*results.values())
            if any(gaps):
                result.update(model_mismatches=len(gaps) - gaps.count(None),
                              first_model_mismatch=next(filter(None, gaps)))
            if breakdown:
                if 'thoughts' in counts and not counts['missing_thoughts']:
                    result['thought_tokens'] = counts['thoughts']
                if writes:
                    short, long = counts['writes_5m'], counts['writes_1h']
                    result['cache_creation'] = dict(ephemeral_5m_input_tokens=short, ephemeral_1h_input_tokens=long,
                                                    unclassified_input_tokens=writes - short - long)
                by_tool = sum(denials, Counter()) if None not in denials else None
                result.update(permission_denials=sum(by_tool.values()) if by_tool is not None else None,
                              denied_tool_counts=dict(by_tool) if by_tool is not None else None)
            result.update(num_turns=sum(turns) if None not in turns else None, result_only_runs=sum(result_only),
                          reported_cost_usd=sum(costs) if None not in costs else None)
    return result


def weighted(row, weights):
    read, output, write = weights
    return (row['plain_input_tokens'] + read * row['cached_input_tokens'] +
            output * row['output_tokens'] + write * row['cache_creation_input_tokens'])


def details(*rows):
    def counts(key, spec=''):
        return '→'.join(format(row[key], spec) if row.get(key) is not None else 'n/a' for row in rows)
    missing = any(row.get('result_only_runs') for row in rows)
    label = 'recorded tool calls' if missing else 'tool calls'
    line = (f"{counts('plain_input_tokens')} plain {counts('cached_input_tokens')} read "
            f"{counts('cache_creation_input_tokens')} write {counts('output_tokens')} out "
            f"{counts('tool_calls')} {label}")
    if missing:
        line += f" {counts('result_only_runs')} result-only"
    if any('tool_input_tokens' in row for row in rows):
        line += f" {counts('tool_input_tokens')} tool input"
    if any('thought_tokens' in row for row in rows):
        line += f" {counts('thought_tokens')} thoughts"
    if any('command_executions' in row for row in rows):
        line += f" {counts('command_executions')} commands {counts('file_change_items')} edit items"
    if any('usage_updates' in row for row in rows):
        line += f" {counts('usage_updates')} usage updates"
    if any(row.get('late_commands') for row in rows):
        line += f" {counts('late_commands')} late completions"
    if any(row.get('unfinished_commands') for row in rows):
        line += f" {counts('unfinished_commands')} commands without completion"
    if any(row.get('permission_denials') for row in rows):
        line += f" {counts('permission_denials')} denied"
    if any('num_turns' in row for row in rows):
        line += f" {counts('num_turns')} turns {counts('reported_cost_usd', '.10g')} USD"
    return line


def leave_one_out(samples, size, key):
    """Find the two extremes after dropping one matched pair at a time."""
    from fractions import Fraction
    before = sum(row[key] for row in samples[:size])
    after = sum(row[key] for row in samples[size:])
    savings = []
    for i in range(size):
        base = before - samples[i][key]
        if not base:
            return None
        candidate = after - samples[i + size][key]
        savings.append(Fraction(100 * (base - candidate), base))

    def endpoint(value):
        return dict(omitted_pair=savings.index(value) + 1, saved_percent=float(value))

    try:
        return dict(min=endpoint(min(savings)), max=endpoint(max(savings)))
    except OverflowError:  # A very small positive USD baseline can overflow a float.
        return None


def median_saving(samples, size, key):
    from fractions import Fraction
    from statistics import median
    savings = []
    for i in range(size):
        base = samples[i][key]
        if not base:
            return None
        savings.append(Fraction(100 * (base - samples[i + size][key]), base))
    try:
        return float(median(savings))
    except OverflowError:
        return None


def paired_counts(samples, metrics, args):
    size = len(samples) // 2
    counts, text = dict(count=size), []
    if args.weights:
        for row in samples:
            row['weighted_tokens'] = weighted(row, args.weights)
    if args.usd:
        metrics = [*metrics, ('reported_cost_usd', 'USD')]
    medians = {}
    if args.detail and size > 1:
        medians = {key: median_saving(samples, size, key) for key, _ in metrics}
    for key, label in metrics:
        lower = equal = 0
        for i in range(size):
            before, after = samples[i][key], samples[i + size][key]
            lower += after < before
            equal += after == before
        counts[key] = dict(lower=lower, equal=equal, higher=size - lower - equal)
        if args.usd and not args.detail and key != 'reported_cost_usd':
            continue
        ties = f" ({equal} {'tie' if equal == 1 else 'ties'})" if equal else ''
        text.append(f'{lower}/{size} lower {label}{ties}')
        if medians:
            saving = medians[key]
            text[-1] += ', median ' + (f'{-saving:+z.2f}%' if saving is not None else 'n/a')
    if medians:
        counts['median_saved_percent'] = medians
        counts['leave_one_out'] = {key: leave_one_out(samples, size, key) for key, _ in metrics}
    return counts, ', '.join(text)


def tokens(args):
    files = args.files
    if files.count('::') > 1 or '::' in (files[0], files[-1]) or files.count('-') > 1:
        raise CopsError('expected FILE... [:: FILE...] with at most one stdin')
    split = files.index('::') if '::' in files else None
    if args.paired and (split is None or split != len(files) - split - 1):
        raise CopsError('--paired requires the same number of files on each side of ::')
    if args.min_saved is not None and (args.min_saved > 100 or split is None):
        raise CopsError('--min-saved requires two groups and a whole percentage from 0 to 100')
    if hasattr(args, 'save'):
        check_search_output(args, [f for f in files if f not in ('-', '::')], '', True)
        dest = Path(args.save).expanduser()
        if '-' in files and dest.exists() and os.path.samestat(dest.stat(), os.fstat(0)):
            raise CopsError('--save must not overwrite an input file')
    seen = set()

    samples = [] if args.paired else None

    def collect(paths, side=''):
        row = group(paths, args.detail or args.usd or args.weights is not None, seen,
                    breakdown=args.detail, comparing=split is not None, samples=samples)
        cost = row.get('reported_cost_usd')
        if cost is not None:
            row['reported_cost_usd'] = float(cost)
        elif args.usd:
            if 'first_model_mismatch' in row:
                where = side + mismatch_text(row['first_model_mismatch'])
                raise CopsError(f'--usd cannot match the cost estimate for {where}')
            raise CopsError('--usd requires a matching Claude CLI cost estimate for every result')
        return row, cost

    if split is None:
        result, _ = collect(files)
        lines = ['{input_tokens} in {cached_input_tokens} cached {output_tokens} out '
                 '{total_tokens} total {uncached_plus_output} without cache'.format(**result)]
        if args.usd and not args.detail:
            lines = [f"{result['reported_cost_usd']:.10g} USD"]
        if result['incomplete']:
            lines[0] += f" incomplete {result['incomplete']}"
        if args.detail:
            lines.append(details(result))
        if args.weights:
            result['weighted_tokens'] = float(weighted(result, args.weights))
            lines.append(f"{result['weighted_tokens']} weighted")
    else:
        before, before_cost = collect(files[:split], 'before ')
        after, after_cost = collect(files[split + 1:], 'after ')
        if before['incomplete'] or after['incomplete']:
            raise CopsError('cannot compare incomplete sessions')
        saved, lines = {}, []
        metrics = [('total_tokens', 'total'), ('uncached_plus_output', 'without cache')]
        metric = 'total_tokens'
        base, candidate = before[metric], after[metric]
        if args.weights:
            metric = 'weighted_tokens'
            base, candidate = weighted(before, args.weights), weighted(after, args.weights)
            before['weighted_tokens'], after['weighted_tokens'] = float(base), float(candidate)
            metrics.append(('weighted_tokens', 'weighted'))
        elif args.usd:
            metric = 'reported_cost_usd'
            base, candidate = before_cost, after_cost
        for key, label in metrics:
            a, b = before[key], after[key]
            saved[key] = 100 * (a - b) / a if a else None
            change = f'{-saved[key]:+.2f}%' if a else 'n/a'
            lines.append(f'{a}→{b} {label} {change}')
        if args.detail:
            lines.append(details(before, after))
        if 'reported_cost_usd' in before and 'reported_cost_usd' in after:
            a, b = before['reported_cost_usd'], after['reported_cost_usd']
            percent = 100 * (a - b) / a if a and b is not None else None
            if percent is not None and not math.isfinite(percent):
                percent = None
            saved['reported_cost_usd'] = percent
            change = f'{-percent:+.2f}%' if percent is not None else 'n/a'
            if args.detail:
                lines[-1] += ' ' + change
            elif args.usd:
                lines = [f'{a:.10g}→{b:.10g} USD {change}']
        result = dict(before=before, after=after, saved_percent=saved)
        if samples is not None:
            result['pairs'], summary = paired_counts(samples, metrics, args)
            lines.append(summary)
        if args.detail and args.weights:
            # Only the read component changes. Solve for equal weighted totals
            # using the exact fractions, independent of the requested minimum.
            reads_saved = before['cached_input_tokens'] - after['cached_input_tokens']
            rate = args.weights[0] + (candidate - base) / reads_saved if reads_saved else None
            result['read_break_even'] = None
            if rate is not None and rate >= 0:
                cheaper = 'after' if reads_saved > 0 else 'before'
                result['read_break_even'] = dict(weight=float(rate), cheaper_above=cheaper)
                side = 'second' if cheaper == 'after' else 'first'
                lines.append(f'Break-even read weight ≈{float(rate):.8g}. Higher weights favor the {side} group.')
        if args.min_saved is not None:
            result['minimum_metric'] = metric
            result['minimum_percent'] = args.min_saved
            # A free baseline can tie, but it cannot yield positive savings.
            result['meets_minimum'] = (100 * candidate <= (100 - args.min_saved) * base
                                       and (base > 0 or args.min_saved == 0))
            unit = 'USD' if args.usd else 'weighted' if args.weights else 'total'
            lines.append(f"{'pass' if result['meets_minimum'] else 'fail'} {args.min_saved}% {unit}")
    if args.weights:
        result['weights'] = dict(zip(('cache_read', 'output', 'cache_write'), map(float, args.weights)))
    emit(args, result, lines)
    return 0 if result.get('meets_minimum', True) else 1
