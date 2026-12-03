"""Prepare TOMLKit and its upstream behavior controls from pinned local artifacts."""

import argparse
import compileall
import configparser
import hashlib
import io
import json
import py_compile
import re
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
BENCH = HERE.parent
sys.path.insert(0, str(BENCH))
from agents import fixture_hash, save_json

sys.path.insert(0, str(BENCH / 'code_mode_wrappers'))
from onboarding_recipes import GUIDE, HELPER, SETUP

BASE = '29c31d2d08f6e6070345e07c8e0a0b9bb8a2ed85'
BASE_TREE = 'c422add8d1b0fb72fd8a896aeb1f1f5002ac9584'
SUITE = '08ed8697864548b3cdb4b8decbf496bef47e1c82'
SUITE_TREE = '4b9ff71fa2de930104473805a662117f5b38ea87'
FIXES = (
    'd41d237103c368c28a760bf57ed5b3d5e6b0c504',
    '543fcef39c6aceb4f5ebca15ec0def00d5568386',
    'f91f20ca955cb526b154cc58fb937c4be68a2bc1',
)
SHARED = ('agents.py', 'agent_adapter.py', 'warm_session.py', 'packaging_ordinary/budget.py',
          'code_mode_wrappers/onboarding_recipes.py')


def sha(path):
    with path.open('rb') as file:
        return hashlib.file_digest(file, 'sha256').hexdigest()


def git(repo, *args):
    return subprocess.check_output(['git', '-C', str(repo), *args])


def unpack(repo, commit, tree, target):
    if git(repo, 'rev-parse', commit + '^{tree}').decode().strip() != tree:
        raise ValueError('upstream tree digest differs')
    with tarfile.open(fileobj=io.BytesIO(git(repo, 'archive', commit))) as archive:
        archive.extractall(target, filter='data')


def prepare(source, conformance, wheels, out):
    out.mkdir(mode=0o700)
    work = out / 'base'
    work.mkdir()
    unpack(source, BASE, BASE_TREE, work)
    unpack(conformance, SUITE, SUITE_TREE, work / 'tests/toml-test')
    panels = []
    current = work
    for i, rev in enumerate(FIXES, 1):
        target = out / f'reference-{i}'
        shutil.copytree(current, target, symlinks=True)
        diff = git(source, 'diff', rev + '^', rev, '--', 'tomlkit', 'tests')
        subprocess.run(['git', 'apply', '--whitespace=nowarn', '-'], cwd=target, input=diff, check=True)
        tests = []
        for line in diff.decode().splitlines():
            if line.startswith('+++ b/'):
                path = line[6:]
            match = re.match(r'^\+def (test_\w+)\(', line)
            if match:
                tests.append(f'{path}::{match[1]}')
        panels.append(tests)
        current = target
    runtime = out / 'runtime'
    runtime.mkdir()
    for row in json.loads((HERE / 'wheels.json').read_text()):
        wheel = wheels / row['wheel']
        if sha(wheel) != row['sha256']:
            raise ValueError(f'wheel digest differs: {wheel.name}')
        with zipfile.ZipFile(wheel) as archive:
            archive.extractall(runtime)
    scripts = configparser.ConfigParser()
    scripts.read(runtime / 'pytest-7.4.4.dist-info/entry_points.txt')
    targets = {scripts['console_scripts'][k] for k in ('pytest', 'py.test')}
    if targets != {'pytest:console_main'}:
        raise ValueError('unexpected pytest console entry')
    launcher = runtime / 'pytest-entry'
    launcher.write_text(
        '#!/usr/bin/python3\nfrom pytest import console_main\nraise SystemExit(console_main())\n'
    )
    launcher.chmod(0o755)
    ok = compileall.compile_dir(
        str(runtime),
        quiet=2,
        stripdir=str(runtime),
        prependdir='/usr/local/lib/bench-python',
        invalidation_mode=py_compile.PycInvalidationMode.CHECKED_HASH,
    )
    if not ok:
        raise ValueError('cannot precompile fixture dependencies')
    for name, value in (('guide', GUIDE), ('setup', SETUP), ('helper', HELPER)):
        (out / name).write_text(value)
    if sha(out / 'guide') != 'f471b55f753fc7e544f07c61ce267aa5179144468357dbfc017e0920f386ad55':
        raise ValueError('registered framing guide changed')
    save_json(
        out / 'fixture.json',
        {
            'base_commit': BASE,
            'base_tree': BASE_TREE,
            'suite_commit': SUITE,
            'suite_tree': SUITE_TREE,
            'fixes': FIXES,
            'panels': panels,
            'base_files': fixture_hash(work),
            'runtime': fixture_hash(runtime),
            'references': [fixture_hash(out / f'reference-{i}') for i in (1, 2, 3)],
            'recipe_source_sha256': '587e7016fd0d6ae8aa78e4164becba30c4faef60c9768e1414efd311c3947d79',
            'recipe': {k: sha(out / k) for k in ('guide', 'setup', 'helper')},
        },
    )


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ('source', 'conformance', 'wheels', 'out'):
        parser.add_argument('--' + arg, type=Path, required=True)
    args = parser.parse_args()
    prepare(args.source.resolve(), args.conformance.resolve(), args.wheels.resolve(), args.out.resolve())
