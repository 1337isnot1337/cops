"""Cost literal Code Mode workdir reuse without running any transcript command."""
import argparse
from collections import Counter, defaultdict
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import stat
import statistics
import subprocess
from urllib.parse import unquote, urlsplit

import tiktoken


def digest(text):
    return hashlib.sha256(text.encode()).digest()


@lru_cache(maxsize=8192)
def current_linked_worktree(directory):
    """Verify a surviving local linked worktree's gitdir backlink without invoking Git."""
    path = Path(directory)
    home = Path.home()
    if not path.is_relative_to(home) or not path.is_dir():
        return False
    for parent in (path, *path.parents):
        if not parent.is_relative_to(home):
            break
        marker = parent / '.git'
        try:
            mode = marker.lstat().st_mode
        except OSError:
            continue
        if not stat.S_ISREG(mode):
            return False
        try:
            with marker.open() as file:
                target = file.readline(4096).strip()
            if not target.startswith('gitdir: '):
                return False
            record = (parent / target[8:]).resolve()
            if record.parent.name != 'worktrees':
                return False
            with (record / 'gitdir').open() as file:
                backlink = file.readline(4096).strip()
            return (record / backlink).resolve() == marker.resolve()
        except (OSError, UnicodeError):
            return False
    return False


def rewrite(source, selected, insertion):
    literal = source[selected[0][0]:selected[0][1]]
    rewritten = source
    for start, end in reversed(selected):
        rewritten = rewritten[:start] + 'load("d")' + rewritten[end:]
    separator = ';' if insertion and source[insertion - 1] not in ';\n' else ''
    setup = rewritten[:insertion] + separator + 'store("d",' + literal + ');' + rewritten[insertion:]
    return setup, rewritten


def omit_default(source, fields, deletions, default):
    """Remove only exact logical cwd matches; translate surviving code-point offsets."""
    omitted = [deletions.get(str(start)) for start, _, directory, _ in fields if digest(directory) == default]
    if any(span is None for span in omitted):
        return None
    retained = []
    for start, end, directory, command in fields:
        if digest(directory) != default:
            shift = sum(b - a for a, b in omitted if b <= start)
            retained.append([start - shift, end - shift, directory, command])
    for a, b in reversed(omitted):
        source = source[:a] + source[b:]
    return source, retained


def scan(manifest, encoders, default_evidence=None, matched=None):
    counts, conflicts, validated, sessions = Counter(), set(), set(), set()
    submitted_ids, single_call_receipts = set(), {}
    omission_sessions, earlier_sessions = set(), set()
    calls, records, usage = set(), defaultdict(list), {}
    binary = Path(__file__).with_name('workdir.js')
    with subprocess.Popen(['node', binary], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as js:
        for spec in map(json.loads, manifest.read_text().splitlines()):
            if spec['format'] != 'codex':
                continue
            path = Path(spec['path'])
            left = spec.get('limit', path.stat().st_size)
            sid, turn = path.stem, 'initial'
            pending, owners = {}, defaultdict(set)
            provider_calls = []
            counts['files'] += 1
            with path.open('rb') as events:
                while left:
                    line = events.readline(left)
                    if not line:
                        break
                    left -= len(line)
                    if not any(word in line for word in (b'"type":"session_meta"', b'"type":"turn_context"', b'"type":"token_count"',
                            b'custom_tool_call', b'function_call', b'CommandExecution' if pending else b'"no-candidate"')):
                        continue
                    if b'_call_output' in line and (not pending or len(line) > 650000):
                        continue
                    try:
                        event = json.loads(line)
                    except ValueError:
                        continue
                    payload = event.get('payload') or {}
                    kind = payload.get('type')
                    if event.get('type') == 'session_meta':
                        sid = payload.get('id', sid)
                        provider_calls.clear()
                        sessions.add(sid)
                        continue
                    if event.get('type') == 'turn_context':
                        turn = payload.get('turn_id') or event['timestamp']
                        continue
                    if kind == 'token_count':
                        info = payload.get('info') or {}
                        total = (info.get('total_token_usage') or {}).get('total_tokens')
                        previous = usage.get(sid)
                        if isinstance(total, int) and total != previous:
                            if previous is not None and total > previous and total - previous == (info.get('last_token_usage') or {}).get('total_tokens'):
                                validated.add((sid, total))
                                if len(provider_calls) == 1:
                                    single_call_receipts[provider_calls[0]] = (sid, total)
                            provider_calls.clear()
                            usage[sid] = total
                        continue
                    if kind == 'item_completed':
                        item = payload.get('item') or {}
                        command = item.get('command')
                        if item.get('type') == 'CommandExecution' and command and isinstance(command[-1], str):
                            cwd = item.get('cwd') or ''
                            if cwd.startswith('file:'):
                                uri = urlsplit(cwd)
                                cwd = unquote(uri.path) if uri.netloc in ('', 'localhost') and not (uri.query or uri.fragment) else ''
                            key = (digest(command[-1]), cwd)
                            candidates = owners.get(key, ())
                            if len(candidates) == 1:
                                pending[next(iter(candidates))][-1][key].append(item.get('exit_code'))
                        continue
                    cid = payload.get('call_id')
                    if kind in ('function_call', 'custom_tool_call') and cid:
                        provider_calls.append(cid)
                    if kind in ('custom_tool_call', 'function_call') and (payload.get('name') or '').split('.')[-1] == 'exec':
                        source = payload.get('input', payload.get('arguments'))
                        if not cid or not isinstance(source, str) or cid in calls:
                            continue
                        calls.add(cid)
                        if not ('workdir' in source and 'exec_command' in source or any(s in source for s in ('store', 'load', 'eval'))):
                            continue
                        if len(source) > 300000:
                            conflicts.add(sid)
                            continue
                        js.stdin.write(json.dumps(source) + '\n')
                        js.stdin.flush()
                        data = json.loads(js.stdout.readline())
                        if matched is not None and data.get('templateConflict'):
                            matched.blocked.add(sid)
                        if data.get('keyConflict'):
                            conflicts.add(sid)
                        fields = data['fields']
                        if not fields:
                            continue
                        counts.update(submitted_cells=1, submitted_fields=len(fields))
                        for _, _, directory, cmd_hash in fields:
                            owners[bytes.fromhex(cmd_hash), directory].add(cid)
                        pending[cid] = (sid, turn, event['timestamp'], source, data, defaultdict(list))
                    elif kind in ('function_call_output', 'custom_tool_call_output') and cid in pending:
                        session, tid, start, source, data, completed = pending.pop(cid)
                        fields = data['fields']
                        needed = Counter((bytes.fromhex(c), d) for _, _, d, c in fields)
                        for key in needed:
                            owners[key].discard(cid)
                        output = payload.get('output')
                        first = output[0].get('text', '') if isinstance(output, list) and output else output
                        if not isinstance(first, str) or not first.startswith('Script completed'):
                            continue
                        counts.update(completed_cells=1, completed_fields=len(fields))
                        if any(len(completed[k]) != n or any(type(rc) is not int for rc in completed[k]) for k, n in needed.items()):
                            continue
                        submitted_ids.add(cid)
                        counts.update(confirmed_cells=1, confirmed_fields=len(fields),
                                      confirmed_nonzero_exits=sum(rc != 0 for codes in completed.values() for rc in codes))
                        if default_evidence is not None:
                            proof = default_evidence.get((session, tid))
                            if proof is None:
                                counts.update(unknown_default_cells=1, unknown_default_fields=len(fields))
                                continue
                            directory_hash, first_witness = proof
                            change = omit_default(source, fields, data['removals'], directory_hash)
                            if change is None:
                                counts['comment_or_unpriced_default_cells'] += 1
                                continue
                            original, source, fields = source, *change
                            removed = len(data['fields']) - len(fields)
                            if matched is not None and not removed and len(fields) == 1 and data.get('fixed'):
                                matched.observe(session, tid, start, event['timestamp'], source, fields[0], data['fixed'])
                            counts.update(priced_verified_cells=1, same_as_default_fields=removed, distinct_from_default_fields=len(fields))
                            if removed:
                                omission_sessions.add(session)
                                counts['cells_with_omission'] += 1
                            if first_witness < start:
                                counts.update(earlier_witness_cells=1, earlier_witness_same_fields=removed, earlier_witness_other_fields=len(fields))
                                if removed:
                                    earlier_sessions.add(session)
                            for encoder in encoders:
                                raw = len(encoder.encode_ordinary(original))
                                savings = raw - len(encoder.encode_ordinary(source))
                                counts[f'original_verified_field_tokens_{encoder.name}'] += raw
                                counts[f'omission_savings_{encoder.name}'] += savings
                                if first_witness < start:
                                    counts[f'earlier_witness_omission_savings_{encoder.name}'] += savings
                        base = [len(e.encode_ordinary(source)) for e in encoders]
                        targets = {}
                        for directory in dict.fromkeys(f[2] for f in fields):
                            spans = [(a, b) for a, b, d, _ in fields if d == directory]
                            setup, use = rewrite(source, spans, data['prefix'])
                            literal = source[spans[0][0]:spans[0][1]]
                            costs = [[len(e.encode_ordinary(setup)) - raw, raw - len(e.encode_ordinary(use))]
                                     for e, raw in zip(encoders, base)]
                            targets[digest(directory)] = (costs, len(spans), len(encoders[0].encode_ordinary(literal)), current_linked_worktree(directory))
                        records[session].append((start, event['timestamp'], tid, base, targets))
        js.stdin.close()
    if js.returncode:
        raise RuntimeError('JavaScript classifier failed')
    counts.update(code_mode_calls=len(calls), distinct_session_ids=len(sessions), confirmed_session_ids=len(records),
                  validated_provider_receipts=len(validated),
                  single_tool_provider_receipts_linked_to_confirmed_cells=len({single_call_receipts[c] for c in submitted_ids if c in single_call_receipts}))
    if default_evidence is not None:
        counts.update(omitting_sessions=len(omission_sessions), earlier_witness_omitting_sessions=len(earlier_sessions))
    return counts, records, conflicts


def simulate(records, conflicts, index, second=False, per_turn=False, minimum_literal_tokens=0):
    totals = Counter()
    buckets = defaultdict(Counter)
    winning_thresholds = []
    for sid, rows in records.items():
        anchors, ready, seen = {}, {}, Counter()
        net = 0
        paid_calls, first_positive = 0, None
        for start, end, turn, base, choices in sorted(rows, key=lambda r: r[0]):
            scope = turn if per_turn else None
            totals['submitted_tokens'] += base[index]
            choices = {k: v for k, v in choices.items() if v[2] >= minimum_literal_tokens}
            if not choices:
                continue
            anchor = anchors.setdefault(scope, next(iter(choices)))
            if anchor not in choices or sid in conflicts:
                continue
            delta, num, tokens, worktree = choices[anchor]
            seen[scope] += 1
            if scope not in ready and seen[scope] < (2 if second else 1):
                continue
            if scope not in ready:
                saving = -delta[index][0]
                ready[scope] = end
                totals['registrations'] += 1
                totals['registration_net'] += saving
            elif start <= ready[scope]:
                totals['overlapping_or_tied_cells_left_literal'] += 1
                continue
            else:
                saving = delta[index][1]
                totals['later_cells'] += 1
                totals['later_net'] += saving
            totals['changed_fields'] += num
            net += saving
            paid_calls += 1
            if first_positive is None and net > 0:
                first_positive = paid_calls
            length = '1-5' if tokens <= 5 else '6-11' if tokens <= 11 else '12+'
            for label in (f'literal_tokens_{length}', 'currently_verified_linked_worktree' if worktree else 'unverified_or_other_directory'):
                buckets[label].update(net=saving, rewritten_occurrences=num)
        if net > 0:
            winning_thresholds.append(first_positive)
        totals['saved'] += net
        totals['winning_threads' if net > 0 else 'losing_threads' if net < 0 else 'tied_threads'] += 1
    totals['median_first_positive_changed_cell_in_winning_threads'] = statistics.median(winning_thresholds) if winning_thresholds else None
    totals['transformed_tokens'] = totals['submitted_tokens'] - totals['saved']
    return {'counts': dict(totals), 'cohorts': {k: dict(v) for k, v in buckets.items()}}


def main(manifest):
    encoders = [tiktoken.get_encoding(n) for n in ('o200k_base', 'cl100k_base')]
    counts, rows, conflicts = scan(manifest, encoders)
    data = {'counts': dict(counts), 'encodings': {}}
    for index, enc in enumerate(encoders):
        entries = {}
        for mode, second, per_turn in [('first', False, False), ('second', True, False), ('per_turn', False, True)]:
            entries[mode] = simulate(rows, conflicts, index, second, per_turn)
        hint = 'Repeated workdir in Code Mode? See the workdir field benchmark.'
        recipe = 'For a repeated workdir, store("d",PATH) once then use workdir:load("d") for that exact directory. Keep other directories literal.'
        net = entries['first']['counts']['saved']
        entries['teaching'] = {}
        for name, text in [('pointer', hint), ('recipe', recipe)]:
            price = len(enc.encode_ordinary(text))
            entries['teaching'][name] = {'text': text, 'tokens': price,
                'net_once_per_logged_session': net - price * counts['distinct_session_ids'],
                'net_once_per_confirmed_session': net - price * counts['confirmed_session_ids'],
                'net_once_per_validated_provider_receipt': net - price * counts['validated_provider_receipts']}
        data['encodings'][enc.name] = entries
    return data


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest', type=Path)
    print(json.dumps(main(parser.parse_args().manifest), indent=2, sort_keys=True))
