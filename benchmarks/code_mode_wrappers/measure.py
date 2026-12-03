"""Replay completed Codex Code Mode input fields. Emit aggregate counts only."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import statistics
import subprocess

import tiktoken

SHAPES = {'stdout': 'y', 'full': 'x', 'stringify': 'j'}
POINTER = 'For repeated stdout-only shell calls, see benchmarks/code_mode_wrappers.'
RECIPE = ('For repeated stdout-only calls, store("y","async a=>text((await tools.exec_command(a)).output)"); '
          'then await eval(load("y"))(ARGS). Use the full result when needed.')


def command(shape, args):
    shell = f'await tools.exec_command({args})'
    if shape == 'stdout':
        return f'text(({shell}).output)'
    if shape == 'stringify':
        return f'text(JSON.stringify({shell}))'
    return f'text({shell})'


def alternatives(shape, args):
    slot = json.dumps(SHAPES[shape])
    helper = json.dumps('async a=>' + command(shape, 'a'))
    reuse = f'await eval(load({slot}))({args})'
    return [command(shape, args), f'store({slot},{helper});{reuse}', reuse]


def digest(string):
    return hashlib.sha256(string.encode()).digest()


def collect(manifest, encodings, on_result=None):
    counts = Counter()
    sessions, calls, receipts = set(), set(), set()
    usage_previous = {}
    slots, rows = defaultdict(set), defaultdict(list)
    origins, store_counts = defaultdict(list), Counter()
    verification = Counter()
    js = Path(__file__).with_name('classify.js')
    with subprocess.Popen(['node', js], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as node:
        for entry in map(json.loads, manifest.read_text().splitlines()):
            if entry['format'] != 'codex':
                continue
            path = Path(entry['path'])
            remaining = entry.get('limit', path.stat().st_size)
            session, turn = path.stem, 'initial'
            pending, waiting = {}, defaultdict(set)
            counts['files'] += 1
            with path.open('rb') as stream:
                while remaining:
                    line = stream.readline(remaining)
                    if not line:
                        break
                    remaining -= len(line)
                    is_command = bool(pending) and b'CommandExecution' in line and b'item_completed' in line
                    if not (is_command or any(tag in line for tag in (
                        b'"type":"session_meta"', b'"type":"turn_context"', b'"type":"token_count"'
                    )) or b'"type":"response_item"' in line and (b'function_call' in line or b'custom_tool_call' in line)):
                        continue
                    if b'_call_output' in line and (not pending or len(line) > 650000):
                        continue
                    try:
                        event = json.loads(line)
                    except ValueError:
                        continue
                    payload = event.get('payload') or {}
                    typ, kind = event.get('type'), payload.get('type')
                    if typ == 'session_meta':
                        session = payload.get('id', session)
                        sessions.add(session)
                        continue
                    if typ == 'turn_context':
                        turn = payload.get('turn_id') or event.get('timestamp') or turn
                        continue
                    if typ == 'event_msg' and kind == 'token_count':
                        info = payload.get('info') or {}
                        new = (info.get('total_token_usage') or {}).get('total_tokens')
                        last = (info.get('last_token_usage') or {}).get('total_tokens')
                        old = usage_previous.get(session)
                        if isinstance(new, int) and new != old:
                            if old is not None and new > old and new - old == last:
                                receipts.add((session, new))
                            usage_previous[session] = new
                        continue
                    if kind == 'item_completed':
                        item = payload.get('item') or {}
                        argv = item.get('command')
                        if item.get('type') == 'CommandExecution' and argv and isinstance(argv[-1], str):
                            matching = waiting.get(digest(argv[-1]), ())
                            if len(matching) == 1:
                                pending[next(iter(matching))][-1].append((item.get('exit_code'), item.get('aggregated_output') or ''))
                        continue
                    cid = payload.get('call_id')
                    if kind in ('custom_tool_call', 'function_call') and (payload.get('name') or '').split('.')[-1] == 'exec':
                        source = payload.get('input', payload.get('arguments', ''))
                        if not cid or not isinstance(source, str) or cid in calls:
                            continue
                        calls.add(cid)
                        counts['code_mode_calls'] += 1
                        if not any(word in source for word in ('tools.exec_command', 'store', 'load')):
                            continue
                        node.stdin.write(json.dumps(source) + '\n')
                        node.stdin.flush()
                        item = json.loads(node.stdout.readline())
                        if item.get('execs'):
                            counts['code_mode_calls_calling_exec_command'] += 1
                        for operation, key in item.get('stores', []):
                            if key is None or key in SHAPES.values():
                                slots[session].add('*' if key is None else key)
                            if key is not None:
                                origins[session].append((event['timestamp'], turn, operation, digest(key)))
                        if 'shape' in item:
                            counts['matched_sources'] += 1
                            key = bytes.fromhex(item['cmdHash'])
                            waiting[key].add(cid)
                            pending[cid] = [session, turn, event['timestamp'], item['shape'], source, item['args'], key, []]
                    elif kind in ('custom_tool_call_output', 'function_call_output') and cid in pending:
                        sid, tid, stamp, shape, source, args, key, results = pending.pop(cid)
                        waiting[key].discard(cid)
                        data = payload.get('output')
                        parts = [x.get('text', '') for x in data if isinstance(x, dict)] if isinstance(data, list) else [data]
                        if not parts or not isinstance(parts[0], str) or not parts[0].startswith('Script completed'):
                            continue
                        if on_result is not None:
                            on_result(sid, stamp, shape, source, args, parts, results)
                        forms = [source, *alternatives(shape, args)]
                        prices = [[len(enc.encode_ordinary(code)) for code in forms] for enc in encodings]
                        rows[sid].append((stamp, tid, shape, prices))
                        if shape == 'stdout':
                            if len(results) == 1:
                                rc, body = results[0]
                                emitted = parts[1] if len(parts) == 2 else '' if len(parts) == 1 else None
                                status = 'exit_zero' if rc == 0 else 'exit_nonzero' if isinstance(rc, int) else 'unknown_exit'
                                verification[status + ('_identical_stdout' if emitted == body else '_different_or_clipped')] += 1
                            else:
                                verification['no_unique_completed_command'] += 1
                        else:
                            try:
                                meta = json.loads(parts[1]) if len(parts) == 2 else {}
                            except (TypeError, ValueError):
                                meta = {}
                            if not isinstance(meta, dict) or 'chunk_id' not in meta:
                                status = 'unknown'
                            elif meta.get('session_id') is not None:
                                status = 'ongoing'
                            else:
                                status = 'exit_zero' if meta.get('exit_code') == 0 else 'exit_nonzero'
                            verification[shape + '_' + status] += 1
        node.stdin.close()
    if node.returncode:
        raise RuntimeError('JavaScript classifier failed')
    for sid, operations in origins.items():
        seen = {}
        for _, turn, op, key in sorted(operations):
            if op == 'store':
                seen[key] = turn
            elif key in seen:
                store_counts['subsequent_loads'] += 1
                if seen[key] != turn:
                    store_counts['loads_after_different_turn_id'] += 1
    counts.update(distinct_session_ids=len(sessions), eligible_session_ids=len(rows),
                  eligible_completed_calls=sum(map(len, rows.values())), validated_provider_receipts=len(receipts),
                  validated_receipts_in_eligible_sessions=sum(sid in rows for sid, _ in receipts))
    return counts, rows, slots, verification, store_counts


def policy(rows, slots, index, selected, per_turn=False):
    tally, samples = Counter(), []
    for sid, events in rows.items():
        active = set()
        net, first_positive, uses = 0, None, 0
        for _, tid, shape, prices in sorted(events):
            if shape not in selected:
                continue
            uses += 1
            raw, direct, setup, reuse = prices[index]
            key = (tid if per_turn else None, shape)
            tally['calls'] += 1
            tally['submitted'] += raw
            tally['inline'] += direct
            if '*' in slots[sid] or SHAPES[shape] in slots[sid]:
                price = direct
                tally['key_conflict_calls'] += 1
            elif key not in active:
                active.add(key)
                tally['registrations'] += 1
                price = setup
            else:
                price = reuse
            tally['stored'] += price
            net += direct - price
            if net > 0 and first_positive is None:
                first_positive = uses
        tally['winning_threads' if net > 0 else 'losing_threads' if net < 0 else 'tied_threads'] += 1
        if uses:
            tally['threads_with_shape'] += 1
        if net > 0:
            samples.append(first_positive)
    return {**tally, 'saved_vs_inline': tally['inline'] - tally['stored'],
            'median_first_positive_call_in_winning_threads': statistics.median(samples) if samples else None}


def measure(manifest):
    encodings = [tiktoken.get_encoding(n) for n in ('o200k_base', 'cl100k_base')]
    counts, rows, slots, verification, storage = collect(manifest, encodings)
    result = {'counts': dict(counts), 'result_checks': dict(verification), 'prior_storage_calls': dict(storage), 'encodings': {}}
    for i, enc in enumerate(encodings):
        metrics = {name: policy(rows, slots, i, {name}) for name in SHAPES}
        metrics['all'] = policy(rows, slots, i, SHAPES)
        metrics['stdout_per_turn'] = policy(rows, slots, i, {'stdout'}, per_turn=True)
        metrics['teaching'] = {}
        for label, instruction in [('pointer', POINTER), ('recipe', RECIPE)]:
            unit = len(enc.encode_ordinary(instruction))
            net = metrics['stdout']['saved_vs_inline']
            scopes = {'all_sessions': counts['distinct_session_ids'], 'sessions_with_stdout_shape': metrics['stdout']['threads_with_shape'],
                      'all_validated_provider_receipts': counts['validated_provider_receipts'],
                      'eligible_stdout_calls': metrics['stdout']['calls']}
            metrics['teaching'][label] = {'text': instruction, 'tokens': unit,
                                         'net_by_exposure_scope': {scope: net - n * unit for scope, n in scopes.items()}}
        result['encodings'][enc.name] = metrics
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest', type=Path)
    print(json.dumps(measure(parser.parse_args().manifest), indent=2, sort_keys=True))
