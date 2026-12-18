"""Sum recorded usage without returning any transcript text."""
from contextlib import nullcontext
import json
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
    p = commands.add_parser('tokens', help='Codex/Claude totals',
                            usage='%(prog)s [-d] [-w READ,OUTPUT[,WRITE]] [-m PERCENT] FILE... [:: FILE...]')
    p.add_argument('-d', '--detail', action='store_true', help='show tool calls and separate cache reads and writes')
    p.add_argument('-w', '--weights', type=token_weights, metavar='READ,OUTPUT[,WRITE]',
                   help='weight cache reads, output and cache writes relative to plain input (write defaults to 1)')
    p.add_argument('-m', '--min-saved', type=page_number, metavar='PERCENT',
                   help='exit 1 below this total saving (weighted with -w, whole percent from 0 to 100)')
    p.add_argument('files', nargs='+', metavar='FILE',
                   help='JSONL or .gz logs, - for stdin. Separate before and after groups with ::')
    output_flags(p)
    p.set_defaults(handler=tokens)


def unique(pairs):
    record = dict(pairs)
    if len(record) != len(pairs):
        raise ValueError
    return record


def usage(data, claude=False):
    def count(key):
        n = data[key]
        if type(n) is not int or not 0 <= n < 2**63:
            raise ValueError
        return n

    incoming, outgoing = count('input_tokens'), count('output_tokens')
    writes = 0
    if claude:
        cached = count('cache_read_input_tokens')
        writes = count('cache_creation_input_tokens')
        incoming += cached + writes
    else:
        cached = count('cached_input_tokens')
    if cached > incoming or incoming + outgoing == 0:
        raise ValueError
    if 'total_tokens' in data and count('total_tokens') != incoming + outgoing:
        raise ValueError
    return incoming, cached, outgoing, writes


def read_log(stream, number, messages, sessions, claude_tools):
    mode = None
    waiting = active = pending = interrupted = False
    totals = (0, 0, 0, 0)
    calls = 0
    session = None
    for line, raw in enumerate(iter(lambda: stream.readline(MAX_JSON_BYTES + 1), b''), 1):
        if len(raw) > MAX_JSON_BYTES:
            raise CopsError(f'input {number}, line {line}: exceeds 32 MiB')
        if not raw.strip():
            continue
        try:
            row = json.loads(raw.decode('utf-8'), object_pairs_hook=unique)
            kind = row['type']
            if kind == 'response_item':
                item = row.get('payload')
                if isinstance(item, dict) and item.get('type') in ('function_call', 'custom_tool_call'):
                    calls += 1
                continue
            if kind == 'item.completed':
                item = row.get('item')
                if isinstance(item, dict) and item.get('type') == 'tool_call':
                    calls += 1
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
            if kind == 'thread.started':
                if waiting or active or mode not in (None, 'codex-exec'):
                    raise ValueError
                waiting = True
                continue
            if kind == 'turn.started' and not active:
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
                if tag == 'task_started':
                    interrupted |= pending
                    pending = True
                elif tag == 'task_complete':
                    pending = False
                elif tag in ('turn_aborted', 'error'):
                    interrupted = True
                if tag != 'token_count':
                    continue
                info = row['payload']['info']
                if info is None:  # A rate limit update without usage.
                    continue
                source, values = 'codex-session', usage(info['total_token_usage'])
            elif kind == 'assistant':
                message = row['message']
                key = message['id']
                if not isinstance(key, str) or not key.strip():
                    raise ValueError
                source, values = 'claude', usage(message['usage'], claude=True)
                content = message.get('content')
                if claude_tools is not None and isinstance(content, list):
                    for block in content:
                        if isinstance(block, dict) and block.get('type') == 'tool_use' and block.get('id'):
                            claude_tools.add(block['id'])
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
                        values[0] - values[1] < totals[0] - totals[1]):
                    raise ValueError
                totals = values
            else:
                totals = tuple(a + b for a, b in zip(totals, values))
        except (AttributeError, KeyError, TypeError, ValueError, RecursionError):
            raise CopsError(f'input {number}, line {line}: invalid or conflicting usage record') from None
    if active or waiting or not mode:
        raise CopsError(f'input {number}: unfinished turn or missing usage')
    if session:
        if session in sessions:
            raise CopsError(f'input {number}: invalid or repeated session')
        sessions.add(session)
    return mode, totals, pending or interrupted, calls


def group(files, detail):
    messages, sessions, identities = {}, set(), set()
    claude_tools = set() if detail else None
    mode = None
    incoming = cached = outgoing = writes = incomplete = calls = 0
    for i, name in enumerate(files, 1):
        with (nullcontext(sys.stdin.buffer) if name == '-' else open_input(Path(name))) as stream:
            st = os.fstat(stream.fileno())
            identity = st.st_dev, st.st_ino
            if identity in identities:
                raise CopsError(f'input {i}: repeated file')
            identities.add(identity)
            source, (a, b, c, w), partial, count = read_log(stream, i, messages, sessions, claude_tools)
        if mode and mode != source:
            raise CopsError('use one log format per group')
        mode = source
        incoming += a
        cached += b
        outgoing += c
        writes += w
        calls += count
        incomplete += partial
    result = dict(format=mode, files=len(files), incomplete=incomplete, input_tokens=incoming,
                  cached_input_tokens=cached, output_tokens=outgoing, total_tokens=incoming + outgoing,
                  uncached_plus_output=incoming - cached + outgoing)
    if detail:
        result.update(plain_input_tokens=incoming - cached - writes, cache_creation_input_tokens=writes,
                      tool_calls=calls + len(claude_tools))
    return result


def weighted(row, weights):
    read, output, write = weights
    return (row['plain_input_tokens'] + read * row['cached_input_tokens'] +
            output * row['output_tokens'] + write * row['cache_creation_input_tokens'])


def details(*rows):
    def counts(key):
        return '→'.join(str(row[key]) for row in rows)
    return (f"{counts('plain_input_tokens')} plain {counts('cached_input_tokens')} read "
            f"{counts('cache_creation_input_tokens')} write {counts('output_tokens')} out "
            f"{counts('tool_calls')} tool calls")


def tokens(args):
    files = args.files
    if files.count('::') > 1 or '::' in (files[0], files[-1]) or files.count('-') > 1:
        raise CopsError('expected FILE... [:: FILE...] with at most one stdin')
    if args.min_saved is not None and (args.min_saved > 100 or '::' not in files):
        raise CopsError('--min-saved requires two groups and a whole percentage from 0 to 100')
    if hasattr(args, 'save'):
        check_search_output(args, [f for f in files if f not in ('-', '::')], '', True)
        dest = Path(args.save).expanduser()
        if '-' in files and dest.exists() and os.path.samestat(dest.stat(), os.fstat(0)):
            raise CopsError('--save must not overwrite an input file')
    detail = args.detail or args.weights is not None
    if '::' not in files:
        result = group(files, detail)
        lines = ['{input_tokens} in {cached_input_tokens} cached {output_tokens} out '
                 '{total_tokens} total {uncached_plus_output} without cache'.format(**result)]
        if result['incomplete']:
            lines[0] += f" incomplete {result['incomplete']}"
        if args.detail:
            lines.append(details(result))
        if args.weights:
            result['weighted_tokens'] = float(weighted(result, args.weights))
            lines.append(f"{result['weighted_tokens']} weighted")
    else:
        split = files.index('::')
        before, after = group(files[:split], detail), group(files[split + 1:], detail)
        if before['incomplete'] or after['incomplete']:
            raise CopsError('cannot compare incomplete sessions')
        saved, lines = {}, []
        metrics = [('total_tokens', 'total'), ('uncached_plus_output', 'without cache')]
        base, candidate = before['total_tokens'], after['total_tokens']
        if args.weights:
            base, candidate = weighted(before, args.weights), weighted(after, args.weights)
            before['weighted_tokens'], after['weighted_tokens'] = float(base), float(candidate)
            metrics.append(('weighted_tokens', 'weighted'))
        for key, label in metrics:
            a, b = before[key], after[key]
            saved[key] = 100 * (a - b) / a if a else None
            change = f'{-saved[key]:+.2f}%' if a else 'n/a'
            lines.append(f'{a}→{b} {label} {change}')
        if args.detail:
            lines.append(details(before, after))
        result = dict(before=before, after=after, saved_percent=saved)
        if args.min_saved is not None:
            result['minimum_percent'] = args.min_saved
            # A free baseline can tie, but it cannot yield positive savings.
            result['meets_minimum'] = (100 * candidate <= (100 - args.min_saved) * base
                                       and (base > 0 or args.min_saved == 0))
            lines.append(f"{'pass' if result['meets_minimum'] else 'fail'} {args.min_saved}%")
    if args.weights:
        result['weights'] = dict(zip(('cache_read', 'output', 'cache_write'), map(float, args.weights)))
    emit(args, result, lines)
    return 0 if result.get('meets_minimum', True) else 1
