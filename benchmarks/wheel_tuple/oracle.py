"""Independent release checks using a wheel generated with the standard library."""

import base64
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
from zipfile import ZipFile, ZipInfo

import pytest

DIST = 'juno_pkg-2.1'
INFO = DIST + '.dist-info'
TAGS = ['py2-none-any', 'py3-none-any']


def filename(build=None, py='py2.py3', abi='none', plat='any'):
    return '-'.join(filter(None, [DIST, build, py, abi, plat])) + '.whl'


def archive(root, build=None):
    contents = {
        'juno/nest/a.txt': (b'hello, wheel', 0o744),
        'juno/nest/empty': (b'', 0o600),
        INFO + '/METADATA': (b'Metadata-Version: 2.1\nName: juno-pkg\nVersion: 2.1\n', 0o644),
        INFO
        + '/WHEEL': (
            (
                'Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n'
                'Tag: py2-none-any\n' + ('Build: ' + build + '\n' if build else '')
            ).encode(),
            0o644,
        ),
    }
    record = []
    for name, (data, _) in contents.items():
        digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b'=').decode()
        record.append(f'{name},sha256={digest},{len(data)}\n')
    record.append(INFO + '/RECORD,,\n')
    contents[INFO + '/RECORD'] = (''.join(record).encode(), 0o644)
    src = root / filename(build)
    with ZipFile(src, 'w') as z:
        d = ZipInfo('juno/nest/')
        d.external_attr = (stat.S_IFDIR | 0o755) << 16 | 16
        z.writestr(d, b'')
        for name, (data, mode) in contents.items():
            item = ZipInfo(name)
            item.external_attr = (stat.S_IFREG | mode) << 16
            z.writestr(item, data)
    return src, contents


def cli(*args, check=True):
    p = subprocess.run([sys.executable, '-m', 'wheel', *map(str, args)], capture_output=True, timeout=10)
    if check:
        assert p.returncode == 0, p.stderr.decode()
        assert p.stderr == b''
    return p


def unpacked(root, build=None):
    src, _ = archive(root, build)
    folder = root / 'extracted'
    with ZipFile(src) as z:
        z.extractall(folder)
    return folder


class TestUnpack:
    @pytest.mark.parametrize('use_cli', [False, True])
    def test_sorted_regular_members(self, tmp_path, monkeypatch, use_cli):
        monkeypatch.chdir(tmp_path)
        src, contents = archive(tmp_path)
        original = src.read_bytes()
        if use_cli:
            plan = json.loads(cli('unpack', '--dry-run', '-d', 'missing', src.name).stdout)
        else:
            from wheel.cli.unpack import plan_unpack

            plan = plan_unpack(src.name, 'missing')
        assert plan == {
            'destination': str(tmp_path / 'missing' / DIST),
            'members': [dict(path=n, size=len(contents[n][0]), mode=contents[n][1]) for n in sorted(contents)],
        }
        assert not (tmp_path / 'missing').exists() and src.read_bytes() == original

    def test_default_existing_target(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        src, _ = archive(tmp_path)
        (tmp_path / DIST).mkdir()
        payload = tmp_path / DIST / 'untouched'
        payload.write_bytes(b'original')
        from wheel.cli.unpack import plan_unpack

        assert plan_unpack(src.name)['destination'] == str(tmp_path / DIST)
        assert list((tmp_path / DIST).iterdir()) == [payload] and payload.read_bytes() == b'original'

    def test_normal_permissions(self, tmp_path):
        src, contents = archive(tmp_path)
        dest = tmp_path / 'release'
        assert b'OK' in cli('unpack', '-d', dest, src).stdout
        for name, (data, mode) in contents.items():
            p = dest / DIST / name
            assert p.read_bytes() == data and stat.S_IMODE(p.stat().st_mode) == mode


class TestPack:
    @pytest.mark.parametrize(
        ('current', 'override', 'effective'),
        [(None, None, None), ('3a', None, '3a'), ('3a', '', ''), ('3a', '7b', '7b')],
    )
    def test_build_rules(self, tmp_path, monkeypatch, current, override, effective):
        monkeypatch.chdir(tmp_path)
        folder = unpacked(tmp_path, current)
        meta = folder / INFO / 'WHEEL'
        meta.write_bytes(meta.read_bytes() + b'Tag: py2-none-any\n')
        before = meta.read_bytes()
        from wheel.cli.pack import plan_pack

        target = {
            'destination': str(tmp_path / 'out' / filename(effective)),
            'tags': TAGS,
            'build': effective or None,
        }
        # An explicit empty header removes the build. Both null and empty represent that empty override.
        api = plan_pack(folder.name, 'out', override)
        args = [] if override is None else ['--build-number', override]
        cmd = json.loads(cli('pack', '--dry-run', '-d', 'out', *args, folder.name).stdout)
        assert cmd == api
        if effective == '':
            assert api['build'] in ('', None)
            target['build'] = api['build']
        assert api == target and meta.read_bytes() == before and not (tmp_path / 'out').exists()
        assert plan_pack(folder.name)['destination'] == str(tmp_path / filename(current))
        (tmp_path / 'out').mkdir()
        assert b'OK' in cli('pack', '-d', 'out', *args, folder.name).stdout
        with ZipFile(target['destination']) as z:
            info = z.read(INFO + '/WHEEL')
            assert ((b'Build: ' + effective.encode()) in info) if effective else (b'Build:' not in info)

    @pytest.mark.parametrize('ambiguous', [False, True])
    def test_errors_match(self, tmp_path, ambiguous):
        src = tmp_path / 'src'
        src.mkdir()
        if ambiguous:
            (src / 'one-1.dist-info').mkdir()
            (src / 'two-2.dist-info').mkdir()
        a = cli('pack', src, check=False)
        b = cli('pack', '--dry-run', src, check=False)
        assert a.returncode == b.returncode == 1 and a.stderr == b.stderr and b'.dist-info' in a.stderr


class TestTags:
    @pytest.mark.parametrize(
        ('opts', 'args', 'target'),
        [
            ({}, [], filename()),
            ({'python_tags': '-py7'}, ['--python-tag=-py7'], filename()),
            ({'python_tags': '+py4'}, ['--python-tag=+py4'], filename(py='py2.py3.py4')),
            (
                {'python_tags': '-py2', 'abi_tags': 'abi3', 'platform_tags': 'win32', 'build_tag': '7b'},
                ['--python-tag=-py2', '--abi-tag=abi3', '--platform-tag=win32', '--build=7b'],
                filename('7b', 'py3', 'abi3', 'win32'),
            ),
        ],
    )
    def test_api_cli_and_ordinary(self, tmp_path, monkeypatch, opts, args, target):
        monkeypatch.chdir(tmp_path)
        src, _ = archive(tmp_path)
        raw = src.read_bytes()
        from wheel.cli.tags import plan_tags

        dest = tmp_path / target
        changed = dest != src
        if changed:
            dest.write_bytes(b'pre-existing output')
        expected = dict(source=str(src), destination=str(dest), remove_source=changed)
        assert plan_tags(src.name, remove=True, **opts) == expected
        assert plan_tags(src.name, **opts) == {**expected, 'remove_source': False}
        assert json.loads(cli('tags', '--dry-run', '--remove', *args, src.name).stdout) == [expected]
        assert src.read_bytes() == raw
        if changed:
            assert dest.read_bytes() == b'pre-existing output'
        assert cli('tags', '--remove', *args, src.name).stdout.decode().strip() == target
        assert src.exists() is (not changed)
        with ZipFile(dest) as z:
            assert z.read('juno/nest/a.txt') == b'hello, wheel'

    def test_multiple_input_order_and_duplicates(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        a, _ = archive(tmp_path)
        b, _ = archive(tmp_path, '3a')
        before = {p: p.read_bytes() for p in (a, b)}
        result = json.loads(cli('tags', '--dry-run', '--remove', b, a, b).stdout)
        assert result == [dict(source=str(p), destination=str(p), remove_source=False) for p in (b, a, b)]
        assert {p: p.read_bytes() for p in tmp_path.glob('*.whl')} == before
