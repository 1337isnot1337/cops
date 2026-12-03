"""Replay private Codex/Claude session files listed in a local manifest; print costs only.

Each manifest line is a JSON object with "format" ("codex" or "claude") and "path".
An optional "exclude" manifest uses the same shape to remove identical historical
command/output pairs before replay. No shell command in a session is executed.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shlex

from tree_sitter import Language, Parser
import tree_sitter_bash

from context_output_replay import replay

SHAPES = {('rg',), ('cd', 'rg'), ('rg', 'head'), ('cd', 'rg', 'head'),
          ('rg', 'sed'), ('cd', 'rg', 'sed')}


def completed(path, fmt):
    pending, seen = {}, set()
    with path.open('rb') as stream:
        for line in stream:
            if fmt == 'codex' and b'"CommandExecution"' not in line:
                continue
            if fmt == 'claude' and b'tool_use' not in line and b'tool_result' not in line:
                continue
            try:
                event = json.loads(line)
            except (ValueError, UnicodeError):
                continue
            if fmt == 'codex':
                payload = event.get('payload', {})
                item = payload.get('item', {})
                if payload.get('type') != 'item_completed' or item.get('type') != 'CommandExecution':
                    continue
                if item.get('id') in seen:
                    continue
                seen.add(item.get('id'))
                argv = item.get('command')
                if isinstance(argv, list) and argv:
                    yield argv[-1], item.get('aggregated_output'), item.get('exit_code')
            elif fmt == 'claude':
                blocks = (event.get('message') or {}).get('content')
                for block in blocks if isinstance(blocks, list) else ():
                    if not isinstance(block, dict):
                        continue
                    if block.get('type') == 'tool_use' and block.get('name') == 'Bash':
                        pending[block.get('id')] = block.get('input', {}).get('command')
                    if block.get('type') == 'tool_result' and block.get('tool_use_id') in pending:
                        body = block.get('content')
                        if not isinstance(body, str):
                            body = '\n'.join(v['text'] for v in body or () if isinstance(v, dict)
                                             and v.get('type') == 'text' and isinstance(v.get('text'), str))
                        yield pending.pop(block['tool_use_id']), body, int(bool(block.get('is_error')))
            else:
                raise ValueError('expected codex or claude')


def project(parser, cmd, output, rc):
    if not isinstance(cmd, str) or 'rg' not in cmd or len(cmd) > 50000 or rc != 0:
        return
    if not isinstance(output, str) or not output or len(output) > 130000:
        return
    if re.search('output was truncated|output truncated|persisted-output', output, re.I):
        return
    nodes = [parser.parse(cmd.encode()).root_node]
    names, searches = [], []
    while nodes:
        node = nodes.pop()
        if node.type in ('function_definition', 'comment', 'heredoc_body', 'command_substitution',
                         'process_substitution'):
            return
        if node.type != 'command':
            nodes.extend(reversed(node.named_children))
            continue
        operand = node.child_by_field_name('name')
        name = operand.text.decode() if operand else '?'
        names.append(name)
        if name != 'rg':
            continue
        if any(v.type not in ('word', 'command_name', 'string', 'raw_string', 'number', 'concatenation')
               for v in node.named_children):
            continue
        try:
            args = shlex.split(node.text.decode())
        except ValueError:
            continue
        if any(re.match(r'^-[ABC](?:\d+|$)|^--(?:context|after-context|before-context)(?:=|$)', a)
               for a in args):
            searches.append(node)
    if tuple(names) in SHAPES and len(searches) == 1:
        q = searches[0]
        return dict(shell=cmd, output=output, start=q.start_byte, end=q.end_byte,
                    kind='direct' if names[-1] == 'rg' else 'pipeline')


def observations(manifest):
    parser = Parser(Language(tree_sitter_bash.language()))
    with manifest.open() as src:
        for line in src:
            row = json.loads(line)
            for values in completed(Path(row['path']), row['format']):
                record = project(parser, *values)
                if record is not None:
                    yield record


def fingerprint(record):
    return hashlib.sha256(record['shell'].encode() + b'\0' + record['output'].encode()).digest()


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('manifest', type=Path)
    ap.add_argument('binary', type=Path)
    ap.add_argument('--exclude', type=Path)
    args = ap.parse_args()
    seen = {fingerprint(r) for r in observations(args.exclude)} if args.exclude else set()
    records = (r for r in observations(args.manifest) if fingerprint(r) not in seen)
    print(json.dumps(replay(records, args.binary.resolve(strict=True)), separators=(',', ':')))
