"""Independent evidence for a turn's implicit cwd. Keep paths and session IDs in memory."""
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import subprocess
from urllib.parse import unquote, urlsplit


def local_path(value):
    if not isinstance(value, str):
        return None
    if value.startswith('file:'):
        u = urlsplit(value)
        value = unquote(u.path) if u.netloc in ('', 'localhost') and not u.query and not u.fragment else ''
    return value if value.startswith('/') else None


def defaults(manifest):
    metadata, witnesses, seen = defaultdict(set), defaultdict(dict), set()
    parser = Path(__file__).with_name('workdir.js')
    with subprocess.Popen(['node', parser], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as node:
        for entry in map(json.loads, manifest.read_text().splitlines()):
            if entry['format'] != 'codex':
                continue
            path = Path(entry['path'])
            left, session, turn = entry.get('limit', path.stat().st_size), None, None
            active = {}
            with path.open('rb') as stream:
                while left:
                    line = stream.readline(left)
                    if not line:
                        break
                    left -= len(line)
                    if not any(s in line for s in (b'"type":"session_meta"', b'"type":"turn_context"', b'custom_tool_call',
                                                   b'function_call', b'CommandExecution' if active else b'"no-witness"')):
                        continue
                    if b'_call_output' in line and not active:
                        continue
                    try:
                        event = json.loads(line)
                    except ValueError:
                        continue
                    payload = event.get('payload') or {}
                    kind = payload.get('type')
                    if event.get('type') == 'session_meta':
                        session = payload.get('id')
                        active.clear()
                        turn = None
                        continue
                    if event.get('type') == 'turn_context':
                        next_turn = payload.get('turn_id')
                        if next_turn != turn:
                            active.clear()
                        turn = next_turn
                        if turn and session:
                            metadata[session, turn].add(local_path(payload.get('cwd')))
                        continue
                    if not session or not turn:
                        continue
                    cid = payload.get('call_id')
                    if kind in ('function_call', 'custom_tool_call'):
                        # Any overlap invalidates witnesses in either tool call.
                        busy = bool(active)
                        for row in active.values():
                            row['overlap'] = True
                        active[cid] = {'overlap': busy, 'matches': []}
                        source = payload.get('input', payload.get('arguments'))
                        if cid in seen or busy or (payload.get('name') or '').split('.')[-1] != 'exec' or not isinstance(source, str):
                            continue
                        seen.add(cid)
                        if 'exec_command' not in source or 'workdir' in source or len(source) > 300000:
                            continue
                        node.stdin.write(json.dumps(source) + '\n')
                        node.stdin.flush()
                        value = json.loads(node.stdout.readline()).get('witness')
                        if value:
                            active[cid]['cmd'] = value
                            active[cid]['scope'] = (session, turn)
                    elif kind == 'item_completed' and len(active) == 1:
                        row = next(iter(active.values()))
                        item = payload.get('item') or {}
                        args = item.get('command')
                        if row.get('cmd') and item.get('type') == 'CommandExecution' and isinstance(args, list) and args and isinstance(args[-1], str) and type(item.get('exit_code')) is int:
                            if hashlib.sha256(args[-1].encode()).hexdigest() == row['cmd']:
                                row['matches'].append(local_path(item.get('cwd')))
                    elif kind in ('function_call_output', 'custom_tool_call_output') and cid in active:
                        row = active.pop(cid)
                        body = payload.get('output')
                        first = body[0].get('text','') if isinstance(body, list) and body and isinstance(body[0], dict) else body
                        if row['overlap'] or len(row['matches']) != 1 or not isinstance(first,str) or not first.startswith('Script completed'):
                            continue
                        cwd = row['matches'][0]
                        targets = witnesses[row['scope']]
                        targets[cwd] = min(event['timestamp'], targets.get(cwd, event['timestamp']))
        node.stdin.close()
    if node.returncode:
        raise RuntimeError('omitted-workdir parser failed')
    verified = {}
    for key, values in witnesses.items():
        if len(values) == 1 and set(values) == metadata[key] and None not in values:
            directory, first = next(iter(values.items()))
            verified[key] = hashlib.sha256(directory.encode()).digest(), first
    return verified, {'scopes_with_turn_context_cwd': sum(len(v) == 1 and None not in v for v in metadata.values()),
                      'scopes_with_omitted_command_witness': len(witnesses), 'scopes_with_concordant_default': len(verified)}


def compare(manifest, evidence, evidence_counts):
    import tiktoken
    from workdir import scan, simulate
    encoders = [tiktoken.get_encoding(s) for s in ('o200k_base','cl100k_base')]
    counts, rows, conflicts = scan(manifest, encoders, default_evidence=evidence)
    result = {'evidence': evidence_counts, 'counts': counts, 'encodings': {}}
    for i, encoder in enumerate(encoders):
        all_dirs = simulate(rows, conflicts, i)
        long_dirs = simulate(rows, conflicts, i, minimum_literal_tokens=12)
        omission = counts[f'omission_savings_{encoder.name}']
        once = 'Omit workdir when it matches the shell default for this turn.'
        tip = Path(__file__).with_name('workdir.tip').read_text()
        selected = tip.rstrip('\n')
        lookup = 'text((await tools.exec_command({cmd:"cat benchmarks/code_mode_wrappers/workdir.tip"})).output)'
        entries = {}
        for label, text, savings, scopes in [
                ('omit_known_default', once, omission, counts['omitting_sessions']),
                ('selected_long_nondefault_field', selected, long_dirs['counts']['saved'], long_dirs['counts']['registrations'])]:
            cost = len(encoder.encode_ordinary(text))
            entries[label] = dict(text=text, tokens=cost, intrinsic_saving=savings, selected_threads=scopes,
                                  once_per_selected=savings-cost*scopes, once_per_logged=savings-cost*counts['distinct_session_ids'],
                                  once_per_provider_receipt=savings-cost*counts['validated_provider_receipts'])
        retrieval = len(encoder.encode_ordinary(lookup)) + len(encoder.encode_ordinary(tip))
        entries['repo_root_lookup'] = dict(source=lookup, source_tokens=len(encoder.encode_ordinary(lookup)),
                                            response_text_tokens=len(encoder.encode_ordinary(tip)), tokens=retrieval,
                                            net_once_per_selected=long_dirs['counts']['saved']-retrieval*long_dirs['counts']['registrations'])
        result['encodings'][encoder.name] = {'first_nondefault': all_dirs, 'first_long_nondefault': long_dirs, 'guide_cost': entries}
    return result


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest', type=Path)
    args = parser.parse_args()
    print(json.dumps(compare(args.manifest, *defaults(args.manifest)), indent=2, sort_keys=True))
