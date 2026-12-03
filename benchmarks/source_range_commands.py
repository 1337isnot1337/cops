"""Count command tokens for literal, disjoint sed ranges. No transcript shell is executed."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import re
import shlex

import tiktoken
from tree_sitter import Language, Parser
import tree_sitter_bash

BASH = Parser(Language(tree_sitter_bash.language()))
ENCODINGS = [tiktoken.get_encoding(name) for name in ('o200k_base', 'cl100k_base')]
SED = re.compile(rb"""sed\s+-n\s+(['"])((?:[1-9][0-9]*,[1-9][0-9]*p;\s*)+[1-9][0-9]*,[1-9][0-9]*p)\1\s+([a-zA-Z0-9_./][a-zA-Z0-9_./-]*)""")


def versions(command):
    raw = command.encode()
    if b'sed' not in raw or b'p;' not in raw:
        return
    tree = BASH.parse(raw).root_node
    if tree.has_error:
        return
    stack = [tree]
    replacements = []
    while stack:
        node = stack.pop()
        if node.type in ('program', 'list'):
            stack.extend(node.named_children)
            continue
        if node.type != 'command':
            continue
        match = SED.fullmatch(node.text)
        if not match:
            continue
        # sed processes the file in order even for unordered, disjoint p clauses.
        spans = sorted(tuple(map(int, pair.split(b','))) for pair in re.findall(rb'\d+,\d+', match[2]))
        if any(a > b for a, b in spans) or any(x[1] >= y[0] for x, y in zip(spans, spans[1:])):
            continue
        path = match[3].decode('ascii')
        repeated = 'r ' + ' '.join(f'{path} {a} {b}' for a, b in spans)
        compact = 'r ' + path + ' ' + ' '.join(f'{a}-{b}' for a, b in spans)
        replacements.append((node.start_byte, node.end_byte, repeated, compact))
    if replacements:
        rewritten = [raw, raw]
        for start, end, *values in sorted(replacements, reverse=True):
            for i, value in enumerate(values):
                rewritten[i] = rewritten[i][:start] + value.encode('ascii') + rewritten[i][end:]
        return len(replacements), [command, *(s.decode() for s in rewritten)]


def completed_commands(path, client, seen, stats):
    pending = {}
    with path.open('rb') as records:
        for line in records:
            if client in ('codex', 'app-server') and not any(k in line for k in (b'CommandExecution', b'commandExecution')):
                continue
            if client == 'claude' and not any(k in line for k in (b'tool_use', b'tool_result')):
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                stats['unreadable_candidate_records'] += 1
                continue
            if client == 'claude':
                parts = record.get('message', {}).get('content', [])
                for part in parts if isinstance(parts, list) else []:
                    if not isinstance(part, dict):
                        continue
                    key = part.get('id')
                    if part.get('type') == 'tool_use' and part.get('name') == 'Bash' and key and key not in seen:
                        seen.add(key)
                        pending[key] = part.get('input', {}).get('command', '')
                    if part.get('type') == 'tool_result' and part.get('tool_use_id') in pending:
                        command = pending.pop(part['tool_use_id'])
                        if not part.get('is_error'):
                            yield command
                continue
            if client == 'codex':
                payload = record.get('payload', {})
                item = payload.get('item', {})
                if (payload.get('type') != 'item_completed' or item.get('type') != 'CommandExecution'
                        or item.get('exit_code') != 0):
                    continue
                argv = item.get('command')
            else:
                item = record.get('params', {}).get('item', {})
                if (record.get('method') != 'item/completed' or item.get('type') != 'commandExecution'
                        or item.get('exitCode') != 0):
                    continue
                argv = shlex.split(item['command'])
            key = item.get('id')
            if key and key not in seen and isinstance(argv, list) and len(argv) >= 3 and argv[-2] in ('-c', '-lc'):
                seen.add(key)
                yield argv[-1]


def scan(manifest):
    tally = defaultdict(Counter)
    seen = defaultdict(set)
    for line in manifest.read_text().splitlines():
        row = json.loads(line)
        client = row['format']
        if client not in ('codex', 'claude', 'app-server'):
            raise ValueError(f'unknown record format {client}')
        stats = tally[client]
        stats['files'] += 1
        matched = False
        for command in completed_commands(Path(row['path']), client, seen[client], stats):
            result = versions(command)
            if not result:
                continue
            matched = True
            count, spellings = result
            stats['shell_commands'] += 1
            stats['sed_expressions'] += count
            for enc in ENCODINGS:
                old, repeated, compact = [len(enc.encode_ordinary(s)) for s in spellings]
                stats[enc.name + '_saved_vs_sed'] += old - compact
                stats[enc.name + '_saved_vs_repeated'] += repeated - compact
        stats['files_with_matches'] += int(matched)
    return tally


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest', type=Path, help='JSONL with format and path, one transcript per row')
    print(json.dumps(scan(parser.parse_args().manifest), indent=2))
