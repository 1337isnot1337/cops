"""Replay verified source reads from a completed wheel session, or run pinned sdist controls."""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import tarfile
import tempfile

from tree_sitter import Language, Parser
import tree_sitter_bash
import tiktoken

from agent_commands import unwrapped
from patch_check_selection import window_stream
from source_refs import REFERENCE

SDIST = '661e1abd9198507b1409a20c02106d9670b2576e916d58f520316666abca6729'
TESTS = 'tests/cli/test_tags.py'
DEPENDENCY = 'src/wheel/wheelfile.py'
CONTROLS = {
    TESTS: {'ordinary_defs': [['rg', '-n', '^def ', TESTS]],
            'definitions': [['111', TESTS]],
            'preamble_and_definitions': [['awk', '!tests || /^def test_/ {print} /^def test_/ {tests=1}', TESTS]],
            'definitions_and_fixture': [['111', TESTS], ['27', 'wheelpath', TESTS]]},
    DEPENDENCY: {'caller_search': [['rg', '-n', '-C2', 'class WheelFile|parsed_filename', DEPENDENCY]],
                 'constructor': [['27', 'WheelFile.__init__', DEPENDENCY]],
                 'observed_range': [['sed', '-n', '44,105p', DEPENDENCY]]},
}
ENC = tiktoken.get_encoding('o200k_base')


def tokens(value):
    return len(ENC.encode_ordinary(value.decode() if isinstance(value, bytes) else value))


def read_commands(parser, script):
    stack = [parser.parse(script.encode()).root_node]
    while stack:
        node = stack.pop()
        if node.type == 'command':
            if node.parent.type in ('program', 'list'):
                try:
                    argv = shlex.split(node.text.decode())
                except ValueError:
                    continue
                if argv and argv[0] in ('cat', 'sed'):
                    yield node, argv
        else:
            stack.extend(reversed(node.named_children))


def requests(argv):
    paths, ranges = [], [(1, None)]
    operands = argv[1:]
    if argv[0] == 'sed':
        if len(operands) < 3 or operands[0] != '-n':
            return []
        specs = operands[1].split(';')
        matches = [re.fullmatch(r'(\d+)(?:,(\d+|\$))?p', s) for s in specs]
        if not all(matches):
            return []
        ranges = [(int(m[1]), None if m[2] == '$' else int(m[2] or m[1])) for m in matches]
        if any(not end or end >= following[0] for (_, end), following in zip(ranges, ranges[1:])):
            return []
        operands = operands[2:]
    for v in operands:
        if v == '--':
            continue
        brace = re.fullmatch(r'([\w./-]*)\{([\w.,-]+)\}([\w./-]*)', v)
        resolved = [brace[1] + x + brace[3] for x in brace[2].split(',')] if brace else [v]
        if any(not re.fullmatch(r'(?:\./)?(?:src/|tests/|docs/)?[\w./-]+\.(?:py|toml|ini|md|rst|txt)', p)
               or Path(p).is_absolute() or '..' in Path(p).parts for p in resolved):
            return []
        paths.extend(resolved)
    return [(p, lo, hi) for p in paths for lo, hi in ranges]


def verified(req, versions, output, offset):
    fragments = []
    for p, lo, hi in req:
        for version in versions:
            candidate = version/p
            if not candidate.is_file() or not candidate.resolve().is_relative_to(version.resolve()):
                continue
            data = candidate.read_bytes()
            fragment = b''.join(data.splitlines(keepends=True)[lo-1:hi])
            if fragment and fragment in output[offset:]:
                fragments.append((p, lo, hi, data, fragment))
                break
        else:
            return None
    payload = b''.join(f[-1] for f in fragments)
    pos = output.find(payload, offset)
    return (pos, payload, fragments) if pos >= 0 else None


def transformed(original, replacements):
    for start, end, body in reversed(replacements):
        original = original[:start] + body + original[end:]
    return original


def command_output(argv, cwd, env):
    return subprocess.check_output(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL)


def compare_controls(argv, node, cmd, output, initial, env, totals):
    if argv[0] != 'cat':
        return
    for path in CONTROLS.keys() & set(argv):
        content = (initial/path).read_bytes()
        pos = output.find(content)
        if pos < 0:
            continue
        at = argv.index(path)
        for key, choice in CONTROLS[path].items():
            front = [argv[:at]] if at > 1 else []
            back = [['cat', *argv[at+1:]]] if at + 1 < len(argv) else []
            steps = front + choice + back
            expression = ' && '.join(shlex.join(x) for x in steps)
            if len(steps) > 1:
                expression = '(' + expression + ')'
            part = b''.join(command_output(v, initial, env) for v in choice)
            proposed = transformed(cmd, [(node.start_byte, node.end_byte, expression.encode())])
            projection = transformed(output, [(pos, pos+len(content), part)])
            totals.setdefault(key, Counter()).update(
                calls=1, raw_command=tokens(cmd), new_command=tokens(proposed), raw_output=tokens(output),
                new_output=tokens(projection), raw_fragment=tokens(content), new_fragment=tokens(part))


def session(directory, initial, reader, work, env):
    meta = json.loads((directory/'row.json').read_text())
    if meta['status'] != 'completed':
        raise ValueError('expected a completed session')
    phases = {v['turn_id']: v['stage'] for v in meta['turns']}
    parser = Parser(Language(tree_sitter_bash.language()))
    totals, controls = Counter(), {}
    for turn, items in window_stream(directory/'events.jsonl', phases, meta['thread_id']):
        stage = int(phases[turn][-1])
        versions = [initial if stage == 1 else directory/f'milestone-{stage-1}',
                    directory/f'milestone-{stage}', directory/'work']
        for item in items:
            if item['type'] != 'commandExecution':
                continue
            cmd = unwrapped(item['command']).encode()
            output = (item.get('aggregatedOutput') or '').encode()
            totals['all_shell_output'] += tokens(output)
            cmd_edits, out_edits, offset = [], [], 0
            for node, argv in read_commands(parser, cmd.decode()):
                compare_controls(argv, node, cmd, output, initial, env, controls)
                req = requests(argv)
                if not req:
                    continue
                found = verified(req, versions, output, offset)
                if found is None:
                    continue
                pos, raw, fragments = found
                operands = []
                for p, lo, hi, contents, part in fragments:
                    dest = work/p
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    if not dest.exists() or dest.read_bytes() != contents:
                        dest.write_bytes(contents)
                    operands.append(p)
                    if argv[0] == 'sed':
                        operands.extend([str(lo), str(hi)] if hi is not None else [str(lo)])
                    totals['attributed_fragment_tokens'] += tokens(part)
                body = command_output([reader, *operands], work, env)
                handles = REFERENCE.findall(body)
                originals = {h: command_output([reader, h], work, env) for h in handles}
                if REFERENCE.sub(lambda m: originals[m[1]], body) != raw:
                    raise ValueError('reader recovery mismatch')
                if handles:
                    totals['references'] += len(handles)
                    totals['fetch_all'] += tokens(b'r ' + b' '.join(handles)) + tokens(b''.join(originals[h] for h in handles))
                form = b'r' + node.text[3:] if argv[0] == 'cat' else shlex.join(['r', *operands]).encode()
                cmd_edits.append((node.start_byte, node.end_byte, form))
                out_edits.append((pos, pos+len(raw), body))
                offset = pos + len(raw)
                totals.update(command_positions=1, fragments=len(req))
            if cmd_edits:
                totals.update(calls=1, raw_command=tokens(cmd), new_command=tokens(transformed(cmd, cmd_edits)),
                              raw_output=tokens(output), new_output=tokens(transformed(output, out_edits)))
    return dict(reader=totals, controls=controls)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument('--sdist', type=Path)
    source.add_argument('--session', type=Path)
    p.add_argument('--initial', type=Path)
    p.add_argument('--build', type=Path, default=Path('build'))
    args = p.parse_args()
    build = args.build.resolve()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        work, state = root/'work', root/'history'
        work.mkdir()
        state.mkdir(mode=0o700)
        for name in ('111', '27'):
            (root/name).symlink_to(build/'cops')
        env = dict(os.environ, PATH=str(root)+os.pathsep+os.environ['PATH'], COPS_READ_SESSION=str(state))
        env.pop('RIPGREP_CONFIG_PATH', None)
        if args.sdist:
            if hashlib.sha256(args.sdist.read_bytes()).hexdigest() != SDIST:
                p.error('expected the wheel 0.45.1 sdist')
            with tarfile.open(args.sdist) as tar:
                tar.extractall(root, filter='data')
            checkout = root/'wheel-0.45.1'
            parser = Parser(Language(tree_sitter_bash.language()))
            result = {}
            for path in CONTROLS:
                cmd = shlex.join(['cat', path]).encode()
                node, argv = next(read_commands(parser, cmd.decode()))
                compare_controls(argv, node, cmd, (checkout/path).read_bytes(), checkout, env, result)
        else:
            if args.initial is None:
                p.error('--session needs the preceding fixture checkout via --initial')
            result = session(args.session, args.initial, build/'cops-read', work, env)
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
