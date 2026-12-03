"""Held-out end-to-end CI checks, including ordered partial successes."""

import json
from pathlib import Path
import subprocess
import sys
import pytest


def entry(path, **renames):
    return {'path': path, 'renames': renames}


def change(line, old, new):
    return {'line': line, 'old': old, 'new': new}


def checked(path, *changes):
    return {'path': path, 'changes': list(changes)}


def invoke(tmp, manifest, data, *, literal=False):
    project = tmp / 'project'
    project.mkdir()
    outside = tmp / 'separate'
    outside.mkdir()
    for name, contents in data.items():
        f = project / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(contents)
    policy = project / 'ci.json'
    if manifest is not None:
        policy.write_bytes(manifest if literal else json.dumps(manifest).encode())
    all_files = list(project.rglob('*'))
    before = {p: (p.read_bytes(), p.stat().st_ino, p.stat().st_mtime_ns) for p in all_files if p.is_file()}
    r = subprocess.run(
        [sys.executable, '-m', 'dotenv', 'rename-check', str(policy)],
        cwd=outside,
        capture_output=True,
        timeout=6,
    )
    assert all((p.read_bytes(), p.stat().st_ino, p.stat().st_mtime_ns) == s for p, s in before.items())
    assert set(project.rglob('*')) == set(all_files)
    assert b'FIXTURE_PRIVATE_PAYLOAD' not in r.stdout + r.stderr
    ans = json.loads(r.stdout)
    assert set(ans) == {'files', 'errors'}
    return r.returncode, ans


def test_pending_clean_and_optional(tmp_path):
    data = {
        'z.env': b'\nA=FIXTURE_PRIVATE_PAYLOAD\nA=again',
        'child/a.env': b'B=already',
        'empty.env': b'ACTIVE=unrelated',
    }
    items = [entry('z.env', A='B'), entry('child/a.env', A='B'), entry('empty.env', X='Y')]
    rc, d = invoke(tmp_path, {'files': items}, data)
    assert rc == 1 and d == {
        'files': [
            checked('z.env', change(2, 'A', 'B'), change(3, 'A', 'B')),
            checked('child/a.env'),
            checked('empty.env'),
        ],
        'errors': [],
    }


def test_empty_manifest(tmp_path):
    assert invoke(tmp_path, {'files': []}, {}) == (0, {'files': [], 'errors': []})


def test_all_clean(tmp_path):
    rc, d = invoke(
        tmp_path,
        {'files': [entry('env', OBSOLETE='NEW'), entry('blank')]},
        {'env': b'NEW=done', 'blank': b''},
    )
    assert rc == 0 and d == {'files': [checked('env'), checked('blank')], 'errors': []}


def test_mixed_errors_and_successes(tmp_path):
    items = [
        entry('missing', A='B'),
        entry('ready', A='B'),
        entry('collision', A='B'),
        entry('badutf', A='B'),
        entry('healthy', A='B'),
    ]
    data = {
        'ready': b'A=ok',
        'collision': b'A=1\nB=FIXTURE_PRIVATE_PAYLOAD',
        'badutf': b'A=\xff',
        'healthy': b'X=1',
    }
    rc, d = invoke(tmp_path, {'files': items}, data)
    assert rc == 2 and d['files'] == [checked('ready', change(1, 'A', 'B')), checked('healthy')]
    assert [e['path'] for e in d['errors']] == ['missing', 'collision', 'badutf']
    assert all(
        set(e) == {'path', 'message'} and isinstance(e['message'], str) and e['message'].strip()
        for e in d['errors']
    )


def test_line_evidence_after_multiline(tmp_path):
    src = b"Z='start\r\nA=fake\r\nend'\r\n# skip\r\n export 'A'=data\r\nA"
    rc, d = invoke(
        tmp_path, {'files': [entry('nested/example file.env', A='B')]}, {'nested/example file.env': src}
    )
    assert rc == 1 and d == {
        'files': [checked('nested/example file.env', change(5, 'A', 'B'), change(6, 'A', 'B'))],
        'errors': [],
    }


@pytest.mark.parametrize(
    'manifest,literal',
    [
        (None, False),
        (b'{', True),
        ([], False),
        ({}, False),
        ({'files': {}}, False),
        ({'files': [entry(''), entry('b')]}, False),
        ({'files': [entry('/absolute.env')]}, False),
        ({'files': [entry('a', A='B'), entry('a', X='Y')]}, False),
        ({'files': [{'path': 'a', 'renames': []}]}, False),
        ({'files': [entry('a', A='B', B='C')]}, False),
        ({'files': [entry('a', A='B', B='A')]}, False),
        ({'files': [entry('a', A='A')]}, False),
        ({'files': [entry('a', A='Z', B='Z')]}, False),
        ({'files': [entry('a', A='é')]}, False),
        ({'files': [entry('a', A=4)]}, False),
    ],
    ids=[
        'missing-manifest',
        'malformed-json',
        'wrong-root',
        'missing-files',
        'files-not-list',
        'empty-path',
        'absolute-path',
        'duplicate-path',
        'bad-mapping',
        'chain',
        'cycle',
        'self',
        'duplicate-target',
        'non-ascii',
        'value-type',
    ],
)
def test_invalid_manifest(tmp_path, manifest, literal):
    rc, d = invoke(tmp_path, manifest, {'a': b'A=FIXTURE_PRIVATE_PAYLOAD'}, literal=literal)
    assert rc == 2 and d['files'] == [] and len(d['errors']) == 1
    error = d['errors'][0]
    assert (
        set(error) == {'path', 'message'}
        and error['path'] is None
        and isinstance(error['message'], str)
        and error['message'].strip()
    )
