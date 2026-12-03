"""Create private opaque checkpoint IDs and export code/test/docs deltas for blinded review."""

import argparse
import difflib
import json
import os
from pathlib import Path
import secrets
import shlex
import re

from fixture import HERE, fixture_hash, save_json

ORDER = ('1-plain', '1-frame', '2-frame', '2-plain')


def key(path):
    mapping = {f'{arm}/{stage}': secrets.token_hex(16) for arm in ORDER for stage in (1, 2, 3)}
    if len(set(mapping.values())) != 12:
        raise RuntimeError('blind ID collision')
    with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), 'w') as stream:
        json.dump(mapping, stream)
        stream.write('\n')


def selected(tree):
    entries = {}
    for path in tree.rglob('*'):
        name = path.relative_to(tree)
        if (
            set(name.parts) & {'.git', '.pytest_cache', '__pycache__'}
            or path.is_symlink()
            or not path.is_file()
        ):
            continue
        category = name.parts[0]
        if category == 'tomlkit':
            group = 'implementation'
        elif category in ('test', 'tests') or name.as_posix() == 'conftest.py':
            group = 'tests'
        elif category in ('doc', 'docs') or name.suffix.lower() in ('.md', '.rst'):
            group = 'documentation'
        else:
            continue
        entries[name.as_posix()] = group, path
    return entries


def release_checks(events, turn):
    """Report only simple direct pytest results. Compound or opaque runs require separate review."""
    matched = []
    if not events.exists():
        return matched
    for line in events.open():
        ev = json.loads(line)
        p = ev.get('params', {})
        item = p.get('item', {})
        if (
            ev.get('method') != 'item/completed'
            or p.get('turnId') != turn
            or item.get('type') != 'commandExecution'
            or item.get('cwd') != '/work'
        ):
            continue
        try:
            argv = shlex.split(item['command'])
            if len(argv) >= 3 and Path(argv[0]).name in ('bash', 'sh') and argv[-2] in ('-c', '-lc'):
                argv = shlex.split(argv[-1])
            if argv[:3] in (['python', '-m', 'pytest'], ['python3', '-m', 'pytest']):
                runner, args = 'python -m pytest', argv[3:]
            elif argv[:1] == ['pytest']:
                runner, args = 'pytest', argv[1:]
            else:
                continue
        except ValueError:
            continue
        if any(re.search(r'[^A-Za-z0-9_./:=-]', v) for v in args) or '--collect-only' in args:
            continue
        normal = [v for v in args if v not in ('-q', '-qq', '-v', '-vv', '-x', '--disable-warnings')]
        scope = (
            'whole-tree invocation'
            if normal in ([], ['tests'], ['tests/'], ['.'])
            else 'targeted or other options'
        )
        footer = (item.get('aggregatedOutput') or '').strip().splitlines()
        passed = re.search(r'\b(\d+) passed\b', footer[-1]) if footer else None
        matched.append(
            dict(
                runner=runner,
                scope=scope,
                exit=item.get('exitCode'),
                passed=int(passed[1]) if passed else None,
            )
        )
    return matched


def export(prepared, trial, keys, arm, stage, out):
    attempt = trial / 'submissions' / arm
    state = json.loads(
        (attempt / ('row.json' if (attempt / 'row.json').exists() else 'progress.json')).read_text()
    )
    snap = attempt / f'milestone-{stage}'
    before = prepared / 'base' if stage == 1 else attempt / f'milestone-{stage-1}'
    previous = (
        json.loads((prepared / 'fixture.json').read_text())['base_files']
        if stage == 1
        else state['turns'][stage - 2]['submission_sha256']
    )
    if (
        fixture_hash(snap) != state['turns'][stage - 1]['submission_sha256']
        or fixture_hash(before) != previous
    ):
        raise ValueError('unverified checkpoint')
    target = out / json.loads(keys.read_text())[f'{arm}/{stage}']
    old, new = selected(before), selected(snap)
    target.mkdir(parents=True, mode=0o700)
    for dirname, entries in [('previous', old), ('current', new)]:
        for name, (_, path) in entries.items():
            dst = target / dirname / name
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(path.read_bytes())
    grouped = {k: [] for k in ('tests', 'documentation', 'implementation')}
    for name in sorted(old.keys() | new.keys()):
        a = old[name][1].read_bytes() if name in old else b''
        b = new[name][1].read_bytes() if name in new else b''
        if a == b and (name in old) == (name in new):
            continue
        group = (new.get(name) or old[name])[0]
        if b'\0' in a or b'\0' in b:
            grouped[group].append(f'Binary change: {name}\n'.encode())
        else:
            grouped[group].extend(
                difflib.diff_bytes(
                    difflib.unified_diff,
                    a.splitlines(keepends=True),
                    b.splitlines(keepends=True),
                    ('a/' + name).encode(),
                    ('b/' + name).encode(),
                )
            )
    for group, lines in grouped.items():
        (target / (group + '.diff')).write_bytes(b''.join(lines))
    (target / 'brief.txt').write_bytes((HERE / f'{stage}.txt').read_bytes())
    meta = {'stage': stage, 'submission_sha256': state['turns'][stage - 1]['submission_sha256']}
    if stage == 3:
        meta['direct_release_checks'] = release_checks(
            attempt / 'events.jsonl', state['turns'][stage - 1]['turn_id']
        )
    save_json(target / 'rubric-input.json', meta)
    return target


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    s = p.add_subparsers(dest='action', required=True)
    create = s.add_parser('init')
    create.add_argument('keys', type=Path)
    e = s.add_parser('export')
    for arg in ('prepared', 'trial', 'keys', 'out'):
        e.add_argument('--' + arg, type=Path, required=True)
    e.add_argument('--arm', choices=ORDER, required=True)
    e.add_argument('--stage', type=int, choices=(1, 2, 3), required=True)
    a = p.parse_args()
    if a.action == 'init':
        key(a.keys)
    else:
        export(a.prepared, a.trial, a.keys, a.arm, a.stage, a.out)
