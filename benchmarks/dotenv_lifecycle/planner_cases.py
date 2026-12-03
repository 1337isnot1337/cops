"""Independent held-out cases for the read-only planning milestone."""

import json
from pathlib import Path
import subprocess
import sys

import pytest


def preview(path, mapping, **kwargs):
    from dotenv import plan_renames

    return plan_renames(path, mapping, **kwargs)


def binding(line, old, new):
    return {'line': line, 'old': old, 'new': new}


def snapshot(path):
    st = path.stat()
    return path.read_bytes(), st.st_ino, st.st_mtime_ns, st.st_mode


def cli(path, *flags):
    return subprocess.run(
        [sys.executable, '-m', 'dotenv', '-f', str(path), 'rename', *flags], capture_output=True, timeout=6
    )


@pytest.mark.parametrize(
    'before, mapping, expected',
    [
        (
            b'A=1\nA=2\nB=3',
            {'A': 'B', 'B': 'A'},
            [binding(1, 'A', 'B'), binding(2, 'A', 'B'), binding(3, 'B', 'A')],
        ),
        (
            b"\r\n# key\r\n\t export  'A' = 'private'\r\n\r\nA # bare",
            {'A': 'Y'},
            [binding(3, 'A', 'Y'), binding(5, 'A', 'Y')],
        ),
        (
            b'X="private\nA=not real\nend"\n# A=comment\nB=xyz\nA=real\nB=again\n',
            {'A': 'B', 'B': 'C'},
            [binding(5, 'B', 'C'), binding(6, 'A', 'B'), binding(7, 'B', 'C')],
        ),
        (b'A=1\nB=2', {'B': 'B', 'A': 'Z'}, [binding(1, 'A', 'Z')]),
        (b'A=1\nA=2', {'A': 'A'}, []),
    ],
    ids=['swap-duplicates', 'export-quoted-crlf-leading', 'multiline-and-chain', 'skip-self', 'only-self'],
)
def test_records(tmp_path, before, mapping, expected):
    f = tmp_path / 'env'
    f.write_bytes(before)
    initial = snapshot(f)
    assert preview(f, mapping) == expected
    assert snapshot(f) == initial


def test_legacy_encoding(tmp_path):
    f = tmp_path / 'env'
    f.write_bytes(b"\r\nA='\xe9'\r\nA=\xff")
    assert preview(f, {'A': 'Z'}, encoding='latin-1') == [binding(2, 'A', 'Z'), binding(3, 'A', 'Z')]


@pytest.mark.parametrize('mapping', [{'X': 'Z'}, {'A': 'B'}, {'A': 'Z', 'B': 'Z'}, {'A': '1bad'}])
def test_invalid(tmp_path, mapping):
    f = tmp_path / 'env'
    f.write_bytes(b'A=1\nB=2')
    initial = snapshot(f)
    with pytest.raises(ValueError):
        preview(f, mapping)
    assert snapshot(f) == initial


def test_cli_clean_json(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    f = Path('sample file')
    f.write_bytes(b'# first\nA=must-stay-private\nA=again')
    before = snapshot(f)
    r = cli(f, '--plan-json', 'A=B')
    assert r.returncode == 0 and json.loads(r.stdout) == {
        'file': str(f),
        'changes': [binding(2, 'A', 'B'), binding(3, 'A', 'B')],
    }
    assert b'must-stay-private' not in r.stdout + r.stderr and snapshot(f) == before


@pytest.mark.parametrize(
    'flags',
    [
        ['--plan-json', '--dry-run', 'A=Z'],
        ['--plan-json', 'A=Z', 'A=Y'],
        ['--plan-json', 'A=B'],
    ],
)
def test_cli_invalid(tmp_path, flags):
    f = tmp_path / 'env'
    f.write_bytes(b'A=1\nB=2')
    initial = snapshot(f)
    r = cli(f, *flags)
    assert r.returncode != 0 and b'No such command' not in r.stderr
    assert snapshot(f) == initial
