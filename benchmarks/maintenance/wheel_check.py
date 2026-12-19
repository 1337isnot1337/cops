"""Independent wheel fixtures generated in temporary directories."""
import base64
import csv
import hashlib
import io
import json
import subprocess
import sys
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from wheel.cli import WheelError
from wheel.inventory import inventory, summary, verify

RECORD = 'demo-1.dist-info/RECORD'
DATA = {'lib/a,b': b'a' * 400, 'lib/☕': b'b' * 400, 'lib/empty': b''}


def wheel(tmp_path, fault=None):
    path = tmp_path / 'demo-1-py3-none-any.whl'
    with ZipFile(path, 'w', compression=ZIP_DEFLATED) as archive:
        archive.writestr('lib/', b'')
        stream = io.StringIO()
        writer = csv.writer(stream)
        for name, body in DATA.items():
            change = fault if name == 'lib/a,b' else None
            hashed = b'other' if change == 'hash' else body
            digest = base64.urlsafe_b64encode(hashlib.sha256(hashed).digest()).rstrip(b'=')
            size = dict(size='7', blank='', invalid='xx').get(change, str(len(body)))
            row = [name, 'sha256=' + digest.decode(), size]
            if change != 'unlisted':
                writer.writerow(row)
            if change == 'repeated':
                writer.writerow(row)
            if change != 'absent':
                archive.writestr(name, body)
            if change == 'duplicate':
                with pytest.warns(UserWarning):
                    archive.writestr(name, body)
        writer.writerow([RECORD, '', ''])
        archive.writestr(RECORD, stream.getvalue())
        archive.writestr(RECORD + '.jws', b'fake')
    return path


def expected(path):
    with ZipFile(path) as archive:
        return sorted([dict(path=e.filename, size=e.file_size, compressed_size=e.compress_size)
                       for e in archive.infolist() if not e.is_dir()], key=lambda e: e['path'])


def test_1_archive(tmp_path):
    path = wheel(tmp_path)
    before = path.read_bytes()
    assert inventory(path) == inventory(str(path)) == expected(path)
    assert path.read_bytes() == before and list(tmp_path.iterdir()) == [path]
    with pytest.raises(WheelError):
        inventory(wheel(tmp_path, 'duplicate'))


def test_2_good(tmp_path):
    path = wheel(tmp_path)
    assert verify(path) == expected(path)


@pytest.mark.parametrize('fault', ('size', 'hash', 'blank', 'invalid', 'unlisted', 'absent', 'repeated'))
def test_2_invalid(tmp_path, fault):
    path = wheel(tmp_path, fault)
    with pytest.raises(WheelError, match='lib/a,b'):
        verify(path)


def test_3_summary(tmp_path):
    path = wheel(tmp_path)
    rows = expected(path)
    full = dict(filename=path.name, files=len(rows), size=sum(r['size'] for r in rows),
                compressed_size=sum(r['compressed_size'] for r in rows),
                largest=sorted(rows, key=lambda r: (-r['size'], r['path'])))
    assert summary(path, verify=True) == full
    assert summary(path, limit=1) == dict(full, largest=full['largest'][:1])
    assert summary(path, limit=0) == dict(full, largest=[])
    with pytest.raises(ValueError):
        summary(path, limit=-1)
    bad = wheel(tmp_path, 'hash')
    assert summary(bad)['files'] == 5
    with pytest.raises(WheelError):
        summary(bad, verify=True)


def cli(*args):
    return subprocess.run([sys.executable, '-m', 'wheel', 'inventory', *map(str, args)],
                          text=True, capture_output=True, timeout=10)


def test_4_cli(tmp_path):
    path = wheel(tmp_path)
    result = cli(path, '--limit', 2)
    info = summary(path)
    assert result.returncode == 0 and path.name in result.stdout
    assert 'lib/a,b' in result.stdout and str(info['size']) in result.stdout
    broken = tmp_path / 'broken-1-py3-none-any.whl'
    broken.write_bytes(b'not a zip')
    r = cli(path, broken, tmp_path / 'absent.whl', path, '--verify', '--json', '--limit', 0)
    assert r.returncode == 1 and json.loads(r.stdout) == [dict(info, largest=[])] * 2
    assert 'Traceback' not in r.stderr and broken.name in r.stderr and 'absent.whl' in r.stderr
    assert cli(path, '--limit', -1).returncode == 2
    assert cli(wheel(tmp_path, 'hash'), '--verify').returncode == 1


def test_5_budgets(tmp_path):
    path = wheel(tmp_path)
    info = summary(path)
    r = cli(path, '--json', '--max-bytes', info['size'], '--max-files', info['files'])
    assert r.returncode == 0 and json.loads(r.stdout) == [info]
    r = cli(path, '--max-files', 0, '--max-bytes', 1, '--json')
    assert r.returncode == 1 and json.loads(r.stdout) == [info]
    assert all(s in r.stderr for s in ('--max-files', '--max-bytes', path.name))
    for flag in ['--max-files', '--max-bytes']:
        assert cli(path, flag, '-1').returncode == 2
