"""Measure checkout progress in a private session manifest; emit only aggregate counts."""
import argparse
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
import re
import shlex

import tiktoken
from tree_sitter import Language, Parser
import tree_sitter_bash


PROGRESS = re.compile(r'(?m)(?:^|(?<=\r))Updating files:\s*\d{1,3}%\s*\(\d+/\d+\)[^\r\n]*(?:\r\n|\n|\r|$)')
PARSER = Parser(Language(tree_sitter_bash.language()))
ENC = tiktoken.get_encoding('o200k_base')


def bare_worktree_add(script):
    if not isinstance(script, str) or 'worktree' not in script or len(script) > 50000:
        return False
    root = PARSER.parse(script.encode()).root_node
    if root.has_error or len(root.named_children) != 1:
        return False
    node = root.named_children[0]
    if node.type == 'redirected_statement' and all(c.type == 'file_redirect' for c in node.named_children[1:]):
        node = node.named_children[0]
    name = node.child_by_field_name('name')
    if node.type != 'command' or name is None or name.text != b'git':
        return False
    try:
        args = shlex.split(node.text.decode())
    except ValueError:
        return False
    if any(v in ('--progress', '-q', '--quiet', '--no-progress') for v in args):
        return False
    i = 1
    while i < len(args) and args[i].startswith('-'):
        i += 2 if args[i] in ('-C', '-c', '--git-dir', '--work-tree', '--namespace') else 1
    return args[i:i + 2] == ['worktree', 'add']


def output_text(value):
    if isinstance(value, str):
        return value
    if not isinstance(value, list):
        return ''
    return '\n'.join(x['text'] for x in value
                     if isinstance(x, dict) and isinstance(x.get('text'), str))


def strip_progress(result, rows, strict):
    matched = 0
    for row in rows:
        bare = row.rstrip('\r\n')
        quoted = json.dumps(row, ensure_ascii=False)[1:-1]
        choices = {row, quoted, json.dumps(quoted, ensure_ascii=False)[1:-1],
                   bare + '\n', bare + '\\n', bare + '\\r', bare}
        if strict:
            choices.discard(bare)
        for choice in sorted(choices, key=len, reverse=True):
            if choice in result:
                result = result.replace(choice, '', 1)
                matched += 1
                break
    return result, matched


def bin_duration(seconds):
    if seconds is None:
        return 'unknown'
    if seconds < 10:
        return 'under_10s'
    return '10_to_under_30s' if seconds < 30 else 'at_least_30s'


def charge(counts, batch, original, strict):
    if len(batch) != 1:
        counts['ambiguous_returns'] += 1
        return
    group, rows = batch[0]
    changed, matched = strip_progress(original, rows, strict)
    if matched:
        counts[group, 'matched_returns'] += 1
        counts[group, 'matched_rows'] += matched
        original_tokens = len(ENC.encode_ordinary(original))
        counts[group, 'return_tokens_before'] += original_tokens
        counts[group, 'return_tokens_removed'] += original_tokens - len(ENC.encode_ordinary(changed))


def eligible(counts, seen, ident, command, result, rc, seconds):
    if ident is None or ident in seen or rc != 0 or not bare_worktree_add(command):
        return None
    seen.add(ident)
    rows = PROGRESS.findall(result)
    if rows:
        group = bin_duration(seconds)
        counts[group, 'shells'] += 1
        counts[group, 'retained_rows'] += len(rows)
        return group, rows
    return None


def scan_codex(events, counts, seen, strict):
    pending = []
    for e in events:
        if b'"CommandExecution"' not in e and (not pending or b'"response_item"' not in e):
            continue
        try:
            value = json.loads(e).get('payload', {})
        except (ValueError, UnicodeError):
            counts['unreadable_records'] += 1
            continue
        item = value.get('item', {})
        if value.get('type') == 'item_completed' and item.get('type') == 'CommandExecution':
            argv = item.get('command')
            elapsed = item.get('duration') or {}
            seconds = elapsed['secs'] + elapsed.get('nanos', 0) / 1e9 if 'secs' in elapsed else None
            if isinstance(argv, list) and argv:
                record = eligible(counts, seen, item.get('id'), argv[-1], item.get('aggregated_output') or '',
                                  item.get('exit_code'), seconds)
                if record:
                    pending.append(record)
        elif pending and value.get('type') in ('function_call_output', 'custom_tool_call_output'):
            charge(counts, pending, output_text(value.get('output')), strict)
            pending = []


def timestamp(value):
    return datetime.fromisoformat(value.replace('Z', '+00:00')) if value else None


def scan_claude(events, counts, seen, strict):
    pending = {}
    for e in events:
        if b'tool_use' not in e and b'tool_result' not in e:
            continue
        try:
            event = json.loads(e)
        except (ValueError, UnicodeError):
            counts['unreadable_records'] += 1
            continue
        blocks = (event.get('message') or {}).get('content')
        for b in blocks if isinstance(blocks, list) else ():
            if not isinstance(b, dict):
                continue
            if b.get('type') == 'tool_use' and b.get('name') == 'Bash':
                command = (b.get('input') or {}).get('command')
                if bare_worktree_add(command):
                    pending[b['id']] = command, timestamp(event.get('timestamp'))
            elif b.get('type') == 'tool_result' and b.get('tool_use_id') in pending:
                ident = b['tool_use_id']
                script, start = pending.pop(ident)
                end = timestamp(event.get('timestamp'))
                seconds = (end - start).total_seconds() if start and end else None
                text = output_text(b.get('content'))
                record = eligible(counts, seen, ident, script, text, int(bool(b.get('is_error'))), seconds)
                if record:
                    charge(counts, [record], text, strict)


def audit(manifest, strict):
    totals, seen = Counter(), set()
    for line in manifest:
        row = json.loads(line)
        with Path(row['path']).open('rb') as stream:
            {'codex': scan_codex, 'claude': scan_claude}[row['format']](stream, totals, seen, strict)
    return {'/'.join(key) if isinstance(key, tuple) else key: n for key, n in sorted(totals.items(), key=str)}


if __name__ == '__main__':
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument('manifest', type=argparse.FileType('r'))
    args.add_argument('--strict', action='store_true', help='require matching line terminators')
    opts = args.parse_args()
    print(json.dumps(audit(opts.manifest, opts.strict), indent=2))
