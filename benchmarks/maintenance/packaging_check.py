"""Deployment policy and matrix behavior through the public API and CLI."""
import json
import subprocess
import sys

import pytest
from packaging import wheelhouse as wh
from packaging.requirements import Requirement
from packaging.tags import Tag


FAST = Tag('cp312', 'abi3', 'linux_x86_64')
ANY = Tag('py3', 'none', 'any')
BASE = 'Foo_bar-1.0-py3-none-any.whl'
OLDER = 'foo_bar-0.9-cp312-abi3-linux_x86_64.whl'
NEW = 'Foo_bar-1.0-cp312-abi3-linux_x86_64.whl'
DEV = 'Foo_bar-2.0rc1-py3-none-any.whl'
OTHER = 'else-1-py3-none-any.whl'
GROUP = 'foo_bar-1.0-py2.py3-none-any.whl'
TAGGED = 'Foo_bar-1.0-10-cp312-abi3-linux_x86_64.whl'
TAG2 = 'Foo_bar-1.0-2-cp312-abi3-linux_x86_64.whl'
FILES = [BASE, OLDER, OTHER, NEW, BASE, 'bad', GROUP, TAGGED, TAG2]


def test_1_order():
    result = wh.rank_wheels(Requirement('foo.bar>=0.8'), iter(FILES), iter([FAST, ANY]))
    assert result == [TAGGED, TAG2, NEW, BASE, GROUP, OLDER]
    assert wh.rank_wheels('Foo-Bar==1', FILES, [ANY, FAST, ANY]) == [BASE, GROUP, TAGGED, TAG2, NEW]
    assert wh.rank_wheels('foo-bar', FILES, []) == []


def test_2_policy():
    names = [DEV, BASE, OLDER]
    assert wh.rank_wheels('foo-bar[a]>=0', names, [FAST, ANY], yanked=iter([BASE])) == [OLDER]
    assert wh.rank_wheels('foo-bar', names, [ANY, FAST], prereleases=True,
                          allow_yanked=True, yanked=[DEV]) == [BASE, OLDER, DEV]
    assert wh.rank_wheels('foo-bar>=2.0rc1', names, [ANY], prereleases=False) == []
    for req in ['foo-bar @ https://example.invalid/pkg.whl', 'foo-bar; python_version >= "3"']:
        with pytest.raises(ValueError):
            wh.rank_wheels(req, [], [])


def test_3_reasons():
    files = [OTHER, 'bad', OLDER, NEW, NEW, BASE, GROUP]
    expected = {OTHER: 'project', 'bad': 'invalid', OLDER: 'version', NEW: 'tags',
                BASE: 'yanked', GROUP: 'candidate'}
    rejected = [OTHER, OLDER, NEW, 'bad', BASE]
    result = wh.explain_wheels('foo-bar==1', iter(files), iter([ANY]), yanked=iter(rejected))
    assert list(result.items()) == list(expected.items())
    available = wh.rank_wheels('foo-bar==1', files, [ANY], yanked=rejected)
    assert set(available) == {k for k, v in result.items() if v == 'candidate'}
    assert wh.explain_wheels('foo-bar', [BASE], [ANY], yanked=[BASE],
                            allow_yanked=True)[BASE] == 'candidate'


def test_4_matrix(monkeypatch):
    import packaging.utils as utils
    parsed = []
    original = utils.parse_wheel_filename

    def count(filename, *a, **kw):
        parsed.append(filename)
        return original(filename, *a, **kw)

    for mod in (utils, wh):
        for name, value in list(vars(mod).items()):
            if value is original:
                monkeypatch.setattr(mod, name, count)
    reqs = ['foo-bar>=1', 'else', 'none']
    targets = {'native': iter([FAST, ANY]), 'portable': iter([ANY])}
    result = wh.plan_wheels(iter(reqs + reqs), iter(FILES), targets, yanked=iter([TAGGED]))
    assert list(result) == ['native', 'portable']
    assert list(result['native'].items()) == list(zip(reqs, [TAG2, OTHER, None]))
    assert list(result['portable'].items()) == list(zip(reqs, [BASE, OTHER, None]))
    assert len(parsed) <= len(set(FILES))


def cli(tmp_path, data):
    path = tmp_path / 'deployment.json'
    path.write_text(json.dumps(data))
    return subprocess.run([sys.executable, '-m', 'packaging.wheelhouse', str(path)], text=True,
                          capture_output=True, timeout=10)


def test_5_cli(tmp_path):
    data = dict(requirements=['foo.bar'], filenames=[BASE, NEW], targets={'a': ['py2.py3-none-any']})
    good = cli(tmp_path, data)
    assert good.returncode == 0 and json.loads(good.stdout) == {'a': {'foo.bar': BASE}}
    missing = cli(tmp_path, dict(data, yanked=[BASE]))
    assert missing.returncode == 1 and json.loads(missing.stdout) == {'a': {'foo.bar': None}}
    for change in [dict(targets={'bad': ['unknown']}), dict(allow_yanked='no'), dict(requirements=['>=']),
                   dict(filenames='not a list'), dict(targets=[]), dict(yanked=[0])]:
        bad = cli(tmp_path, dict(data, **change))
        assert bad.returncode == 2 and not bad.stdout and bad.stderr and 'Traceback' not in bad.stderr
