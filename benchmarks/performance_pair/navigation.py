"""Compare complete COPS search pages and Python fixture reads on the token replay trees."""
import argparse
import ast
from collections import Counter
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
import re
import shlex
import tempfile

from tokens import PROJECTS, benchmark_env, run, snapshot, tokens


def read(binary, args, tree, env):
    """Count command, preview and any remaining bytes, with the random path replaced by FILE."""
    status, output, errors = run([binary, *args], tree, env)
    if status not in (0, 1) or errors:
        raise ValueError((args, status, errors))
    cost = tokens(shlex.join(args).encode())
    footer = re.search(rb'\n\[Rendered output: \d+ characters\. Rest: tail -c\+(\d+) FILE\]\nFull text: (.+)\n$', output)
    if footer:
        start = int(footer[1]) - 1
        complete = Path(footer[2].decode()).read_bytes()
        if output[:footer.start()] != complete[:start] or len(output[:footer.start()]) != start:
            raise ValueError(f'bad continuation for {args}')
        cost += tokens(output[:footer.start(2)] + b'FILE\n') + tokens(b'tail -c+' + footer[1] + b' FILE')
        cost += tokens(complete[start:])
        output = complete + b'\n'
    else:
        cost += tokens(output)
    return (status, output), cost, bool(footer)


def expand(numbers):
    for part in numbers.split(','):
        a, _, b = part.partition('-')
        yield from range(int(a), int(b or a) + 1)


def unpack(args, text):
    """Reconstruct the old labels independently of the C and Python renderers."""
    context = args[0] != '28' and 'C' in args[1]
    caller = owner = None
    for line in text.decode().split('\n'):
        if args[0] == '28':
            if m := re.match(r'^\d+(?:-\d+)? class (\w+)(?:\(|$)', line):
                owner = m[1]
            elif m := re.match(r'^\d+(?:-\d+)? (?:async |class )?(?=\.)', line):
                line = line[:m.end()] + owner + line[m.end():]
        elif context and line.startswith('@@'):
            symmetric = re.fullmatch(r'@@([\d,-]+)±(\d+)(.*)', line)
            if symmetric:
                hits = list(expand(symmetric[1]))
                radius = int(symmetric[2])
                line = f'@@{hits[0]-radius}-{hits[-1]+radius}:{symmetric[1]}{symmetric[3]}'
            prefix, sep, hits = line.partition(':')
            line = prefix + sep + re.sub(r'\d+-\d+', lambda m: ','.join(map(str, expand(m[0]))), hits)
        elif not context and args[0] == '10' and (m := re.fullmatch(r'([\d,-]+):(.*)', line)):
            for n in expand(m[1]):
                yield f'{n}:{m[2]}'
            continue
        elif not context and args[0] == '29':
            if m := re.fullmatch(r' (\d+): (.*)', line):
                line = f'{m[1]} {caller}: {m[2]}'
            else:
                m = re.fullmatch(r'\d+ ([^:]+): .*', line)
                caller = m[1] if m else None
        yield line


def compare(binaries, args, tree, env, oracle=None):
    (status, before), a, clip_a = read(binaries[0], oracle or args, tree, env)
    (rc, after), b, clip_b = read(binaries[1], args, tree, env)
    if rc != status or '\n'.join(unpack(args, after)).encode() != before:
        raise ValueError(f'visible output changed for {args}')
    structured = str(500 + int(args[0]))
    left = run([binaries[0], structured, *(oracle or args)[1:]], tree, env)
    right = run([binaries[1], structured, *args[1:]], tree, env)
    if left != right or left[0] != status or left[2]:
        raise ValueError(f'JSON changed for {args}')
    if oracle and (status or 'next' in json.loads(right[1])):
        raise ValueError(f'incomplete fixture expansion for {args}')
    mode = ' '.join(args[:2]) if args[0] != '28' else ('28 -x' if oracle else '28')
    return dict(mode=mode, command=shlex.join(args), before=a, after=b,
                clipped=[clip_a, clip_b], status=status, sha256=sha256(left[1]).hexdigest())


def python_cases(tree):
    """Select the eight most called locally declared names in each Python test suite."""
    names, calls, fixtures = set(), Counter(), {}
    for path in sorted((tree / 'tests').rglob('*.py')):
        module = ast.parse(path.read_bytes(), filename=str(path))
        found = []
        for node in ast.walk(module):
            if isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name):
                    calls[node.func.id] += 1
                elif isinstance(node.func, ast.Attribute):
                    calls[node.func.attr] += 1
            if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                names.add(node.name)
                for dec in node.decorator_list:
                    func = dec.func if isinstance(dec, ast.Call) else dec
                    if ast.unparse(func) in ('fixture', 'pytest.fixture'):
                        found.append(node.name)
        if found:
            fixtures[str(path.relative_to(tree))] = found
    return sorted(names & calls.keys(), key=lambda name: (-calls[name], name))[:8], fixtures


def navigation(tree, binaries, dirs, words):
    with tempfile.TemporaryDirectory() as tmp:
        env = benchmark_env(tmp)
        for option in ('-F', '-FC2'):
            for word in words.split('|'):
                yield compare(binaries, ['10', option, word, *dirs], tree, env)
        if 'tests' not in dirs:  # The two C++ trees have no Python test suite.
            return
        for subdir in ('src', 'tests'):
            for path in sorted((tree / subdir).rglob('*.py')):
                yield compare(binaries, ['28', str(path.relative_to(tree))], tree, env)
        names, fixtures = python_cases(tree)
        for option in ('-s', '-sC2'):
            for name in names:
                yield compare(binaries, ['29', option, name, 'tests'], tree, env)
        for path, targets in fixtures.items():
            lookup = ['10', '-FSl', '@pytest.fixture', path]
            (status, names), discover, _ = read(binaries[0], lookup, tree, env)
            if status or [line.split()[-1] for line in names.decode().splitlines()] != targets:
                raise ValueError(f'fixture discovery disagrees with the AST in {path}')
            args = ['28', '-n500', '-x', '@fixture', path]
            oracle = [*args[:3], ','.join(targets), path]
            result = compare(binaries, args, tree, env, oracle)
            raw = tokens(shlex.join(['cat', path]).encode()) + tokens((tree / path).read_bytes())
            yield dict(result, lookup=shlex.join(lookup), discover=discover, oracle=shlex.join(oracle), raw=raw)


def warnings(binaries):
    message = 'warning: timed out waiting for the build lock, retrying in 5s'
    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp)
        for name, lines in (
            ('same', [message] * 80),
            ('gaps', [message + '\nchecking again'] * 80),
            ('distinct', [message.replace('the build lock', f'build lock {i}') for i in range(80)]),
        ):
            (tree / 'build.log').write_text('\n'.join(lines) + '\n')
            row = compare(binaries, ['10', '-n80', 'warning', 'build.log'], tree, benchmark_env(tmp))
            yield dict(row, project='synthetic', mode='warning ' + name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('before', type=Path)
    parser.add_argument('after', type=Path)
    parser.add_argument('--repo', type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument('--fixtures', type=Path, help='directory of the other six Git repositories')
    parser.add_argument('--rows', type=Path)
    args = parser.parse_args()
    binaries = [root.resolve() / 'build/cops' for root in (args.before, args.after)]
    rows = []
    for project, (revision, dirs, words) in PROJECTS.items():
        if project != 'cops' and not args.fixtures:
            continue
        repo = args.repo if project == 'cops' else args.fixtures / project
        with snapshot(repo, revision, dirs.split()) as tree:
            rows.extend(dict(project=project, **r) for r in navigation(tree, binaries, dirs.split(), words))
    rows.extend(warnings(binaries))
    if args.rows:
        args.rows.write_text(''.join(json.dumps(r) + '\n' for r in rows))
    print('o200k_base', version('tiktoken'))
    for mode in sorted({r['mode'] for r in rows}):
        cases = [r for r in rows if r['mode'] == mode]
        print(mode, len(cases), {k: sum(r.get(k, 0) for r in cases) for k in ('raw', 'discover', 'before', 'after')},
              'shorter', sum(r['before'] > r['after'] for r in cases),
              'longer', sum(r['before'] < r['after'] for r in cases))


if __name__ == '__main__':
    main()
