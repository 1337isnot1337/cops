"""Replay incremental source reads and pytest diagnostics on two built COPS trees."""
import argparse
from functools import cache
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from context_pair import REV
from performance_pair import benchmark_env, builds
sys.path.pop(0)

REFERENCE = re.compile(rb'@[1-9]\d*(?::[1-9]\d*-[1-9]\d*)?\n')


@cache
def encoding():
    import tiktoken
    return tiktoken.get_encoding('o200k_base')


def cost(command, output):
    return len(encoding().encode_ordinary(shlex.join(command))) + len(encoding().encode_ordinary(output.decode()))


def edits(source, mode):
    lines = source.splitlines(keepends=True)
    yield source, []
    if mode == 'repeat':
        yield source, []
        return
    if mode == 'windows':
        lines.insert(0, b'# new header\n')
        for start in range(1, len(lines) + 1, 80):
            yield b''.join(lines), [str(start), str(min(len(lines), start + 79))]
        lines[len(lines) // 2] = b'# updated\n'
    elif mode == 'delete':
        # Remove separate blocks from the end towards the start. This avoids
        # counting the six insertion rereads a second time in the deletion case.
        for i in range(7, 0, -1):
            start = i * len(lines) // 8
            del lines[start:start + 3]
            yield b''.join(lines), []
        return
    else:
        positions = [i for i, line in enumerate(lines) if line.startswith(b'def ')]
        for i in range(6):
            index = positions[(i + 1) * len(positions) // 7]
            lines[index + i:index + i] = [f'# edit {i}\n'.encode()]
            yield b''.join(lines), []
        lines[positions[-1] + 6:positions[-1] + 6] = [b'# another edit\n']
    yield b''.join(lines), []


def reads(root, path, steps):
    with tempfile.TemporaryDirectory() as folder:
        working = Path(folder)
        session = working / 'history'
        session.mkdir(mode=0o700)
        env = dict(os.environ, COPS_READ_SESSION=str(session))

        def read(*args):
            reply = subprocess.run([root / 'build/cops-read', *args], cwd=working, env=env,
                                   capture_output=True, check=True, timeout=30)
            if reply.stderr:
                raise ValueError(reply.stderr)
            return reply.stdout

        totals, refs, recovery, literal = [], 0, 0, 0
        for data, args in steps:
            (working / path).write_bytes(data)
            out = read(path, *args)
            want = data if not args else b''.join(data.splitlines(True)[int(args[0]) - 1:int(args[1])])
            expanded = bytearray()
            for line in out.splitlines(True):
                if REFERENCE.fullmatch(line):
                    refs += 1
                    handle = line.strip().decode()
                    line = read(handle)
                    recovery += cost(['r', handle], line)
                expanded.extend(line)
            if expanded != want:
                raise ValueError(f'incorrect source recovery for {path} at step {len(totals)}')
            command = ['sed', '-n', f'{args[0]},{args[1]}p', path] if args else ['cat', path]
            literal += cost(command, want)
            totals.append(cost(['r', path, *args], out))
        return dict(tokens=sum(totals), rereads=sum(totals[1:]), references=refs, recovery=recovery, literal=literal,
                    with_recovery=sum(totals) + recovery, steps=totals)


def history(repo, before):
    """Every file touched in the last 60 source commits, including its initial version."""
    def git(*args):
        return subprocess.check_output(['git', *args], cwd=repo, env=benchmark_env(repo), timeout=30)

    log = git('log', '--first-parent', '--no-renames', '-60', '--raw', '--no-abbrev', '--format=@%H',
              REV, '--', 'src', 'native').decode().splitlines()
    if sum(line.startswith('@') for line in log) != 60:
        raise ValueError('need the full Git history of the benchmark revision')
    versions = {}
    for line in reversed(log):
        if not line.startswith(':'):
            continue
        _, _, old, new, change, path = line.split()
        ids = versions.setdefault(path, [] if change == 'A' else [old])
        if change not in ('A', 'M') or (ids and ids[-1] != old):
            raise ValueError(f'discontinuous history for {path}')
        ids.append(new)
    for path, ids in sorted(versions.items()):
        steps = [(git('cat-file', 'blob', oid), []) for oid in ids]
        if steps[-1][0] != (before / path).read_bytes():
            raise ValueError(f'baseline differs from {REV} at {path}')
        yield path, ids, steps


def pytest_cases():
    yield 'same_error', 1, {'test_loaders.py': 'def load(path, *, strict): pass\n' + ''.join(
        f'def test_load_{n}(): load("{n}")\n' for n in ('json', 'yaml', 'toml', 'ini', 'env'))}
    yield 'parameters', 1, {'test_names.py': 'import pytest\n'
        '@pytest.mark.parametrize("raw,want", [("Foo","foo"),("fOo","foo"),("Foo.Bar","foo-bar"),("A_B","a-b")])\n'
        'def test_canonicalize_name(raw, want):\n    assert raw.replace(".", "-") == want\n'}
    yield 'mixed', 1, {'test_api.py': 'import pytest\n'
        'def error(): return ConnectionRefusedError(111, "Connection refused", "http://127.0.0.1:8080/api/v1/jobs")\n'
        '@pytest.mark.parametrize("exc", [error(), error(), ValueError("bad key")], ids=["a", "b", "c"])\n'
        'def test_fetch(exc): raise exc\n'
        '@pytest.fixture\n'
        'def data(): raise error()\n'
        'def test_use(data): pass\n'}
    yield 'imports', 2, {'helper.py': '', **{f'test_{name}.py': '\n' * i + 'from helper import gone\n'
                                            for i, name in enumerate(('api', 'cli', 'db', 'io', 'web'))}}
    yield 'distinct', 1, {'test_distinct.py': 'def test_first(): assert 1 == 2\ndef test_next(): assert 3 == 4\n'}
    yield 'passing', 0, {'test_ok.py': 'def test_ok(): pass\n'}


def check_diagnostics(case, output):
    """Reject summaries that got cheaper by losing a failure or its location."""
    required = {
        'same_error': ['5 failed', "keyword-only argument: 'strict'", 'TypeError: load()',
                       *(f'test_load_{name} tests/unit/test_loaders.py:{line}'
                         for line, name in enumerate(('json', 'yaml', 'toml', 'ini', 'env'), 2))],
        'parameters': ['4 failed', 'tests/unit/test_names.py:4',
                       *(f'test_canonicalize_name[{p}]' for p in ('Foo-foo', 'fOo-foo', 'Foo.Bar-foo-bar', 'A_B-a-b')),
                       *(f"assert '{got}' == '{want}'" for got, want in
                         (('Foo', 'foo'), ('fOo', 'foo'), ('Foo-Bar', 'foo-bar'), ('A_B', 'a-b')))],
        'imports': ['5 errors', "ImportError: cannot import name 'gone' from 'helper'",
                    *(f'tests/unit/test_{n}.py:{i}' for i, n in enumerate(('api', 'cli', 'db', 'io', 'web'), 1))],
        'mixed': ['3 failed, 1 error', '2x tests/unit/test_api.py::test_fetch[a] [b] tests/unit/test_api.py:4',
                  'test_fetch[c]', 'setup ', 'test_use tests/unit/test_api.py:6', 'ValueError: bad key',
                  'ConnectionRefusedError: [Errno 111] Connection refused', 'http://127.0.0.1:8080/api/v1/jobs'],
        'distinct': ['2 failed', 'test_first tests/unit/test_distinct.py:1 assert 1 == 2',
                     'test_next tests/unit/test_distinct.py:2 assert 3 == 4'],
        'passing': ['1 passed'],
    }
    for part in required[case]:
        if part.encode() not in output:
            raise ValueError(f'{case} lost diagnostic {part!r}')


def pytest_pair(roots, case, status, files):
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        tests = work / 'tests/unit'
        tests.mkdir(parents=True)
        for name, body in files.items():
            (tests / name).write_text(body)
        costs, reports, summaries = [], [], []
        command = ['pytest', '-q', '-p', 'no:cacheprovider', 'tests/unit']
        for root in roots:
            env = {k: v for k, v in os.environ.items() if not k.startswith(('PYTEST_', 'COPS_'))}
            env.update(PYTHONPATH=str(root / 'src'), PYTEST_PLUGINS='cops_pytest_agent',
                       PYTEST_DISABLE_PLUGIN_AUTOLOAD='1', PYTHONDONTWRITEBYTECODE='1', TMPDIR=folder)
            p = subprocess.run([sys.executable, '-m', *command], cwd=work, env=env, capture_output=True, timeout=45)
            match = re.search(rb'(?m)^log (.+)$', p.stdout)
            if p.returncode != status or p.stderr or bool(match) != bool(status):
                raise ValueError((p.returncode, p.stderr, p.stdout))
            log = Path(os.fsdecode(match[1])).read_bytes() if match else b''
            reports.append(re.sub(rb'in [\d.]+s', b'in TIME', log))
            text = re.sub(rb'(?m)^log .+$', b'log /tmp/cops-pytest-example', p.stdout)
            text = text.replace(str(work).encode(), b'/work')
            check_diagnostics(case, text)
            summaries.append(text)
            costs.append(cost(command, text))
        if reports[0] != reports[1]:
            raise ValueError('different full pytest reports')
        if case in ('passing', 'distinct') and summaries[0] != summaries[1]:
            raise ValueError(f'{case} control changed')
        return dict(before=costs[0], after=costs[1], status=status, log_sha256=hashlib.sha256(reports[0]).hexdigest())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('before', type=Path)
    parser.add_argument('after', type=Path)
    parser.add_argument('--repo', type=Path, help='also replay 60 source commits from a full COPS checkout')
    args = parser.parse_args()
    roots = [args.before.resolve(), args.after.resolve()]
    identity = builds(roots)
    source, versions = {}, {}
    for name in ('cops_batch.py', 'cops_reads.py', 'cops_core.py'):
        original = (roots[0] / 'src' / name).read_bytes()
        sequences = {mode: list(edits(original, mode)) for mode in ('repeat', 'insert', 'delete', 'windows')}
        for mode, steps in sequences.items():
            source[f'{name} {mode}'] = {label: reads(root, name, steps)
                                        for label, root in zip(('before', 'after'), roots)}
    if args.repo:
        for path, ids, steps in history(args.repo.resolve(), roots[0]):
            versions[path] = ids
            # One private directory per history. Use the basename in each command.
            source[f'{path} history'] = {label: reads(root, Path(path).name, steps)
                                         for label, root in zip(('before', 'after'), roots)}
    pytest = {name: pytest_pair(roots, name, status, files) for name, status, files in pytest_cases()}
    print(json.dumps(dict(builds=identity, versions=versions, source=source, pytest=pytest), indent=2))


if __name__ == '__main__':
    main()
