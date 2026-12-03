"""Grade a saved release milestone with immutable upstream tests in unprivileged Bubblewrap."""

import argparse
import json
from pathlib import Path
import subprocess
import tempfile
from xml.etree import ElementTree

HERE = Path(__file__).resolve().parent
UPSTREAM = ['parser', 'variables', 'utils', 'main', 'cli', 'zip_imports']


def grade_suite(args, shim, suite, cases):
    receipts = args.out / suite
    receipts.mkdir()
    cmd = [
        '/usr/bin/bwrap',
        '--unshare-all',
        '--die-with-parent',
        '--new-session',
        '--clearenv',
        '--ro-bind',
        '/usr',
        '/usr',
        '--dev',
        '/dev',
        '--proc',
        '/proc',
        '--tmpfs',
        '/tmp',
    ]
    for folder in (Path('/bin'), Path('/lib'), Path('/lib64')):
        if folder.is_symlink():
            cmd.extend(['--symlink', str(folder.readlink()), str(folder)])
        elif folder.is_dir():
            cmd.extend(['--ro-bind', str(folder), str(folder)])
    mounts = [
        (args.snapshot / 'src', '/work/src'),
        (args.python_prefix, '/opt/python'),
        (args.deps, '/opt/deps'),
        (shim, '/shim'),
        (HERE, '/grader'),
        (args.upstream / 'tests', '/upstream'),
    ]
    for src, dest in mounts:
        cmd.extend(['--ro-bind', str(src.resolve(strict=True)), dest])
    cmd.extend(['--bind', str(receipts.resolve()), '/out'])
    env = dict(
        PATH='/shim:/opt/python/bin:/usr/bin:/bin',
        PYTHONPATH='/work/src:/opt/deps',
        HOME='/tmp',
        LANG='C.UTF-8',
        PYTHONDONTWRITEBYTECODE='1',
        PYTEST_DISABLE_PLUGIN_AUTOLOAD='1',
    )
    for name, value in env.items():
        cmd.extend(['--setenv', name, value])
    cmd.extend(
        [
            '--chdir',
            '/tmp',
            '--',
            '/opt/python/bin/python3',
            '-m',
            'pytest',
            '-q',
            '-p',
            'no:cacheprovider',
            '--junitxml=/out/result.xml',
            *cases,
        ]
    )
    with (receipts / 'log').open('wb') as log:
        proc = subprocess.run(
            cmd, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, timeout=100
        )
    if proc.returncode not in (0, 1):
        raise RuntimeError(f'{suite} could not run; inspect {receipts}/log')
    entries = ElementTree.parse(receipts / 'result.xml').findall('.//testcase')
    failures = [c.get('name') for c in entries if any(e.tag in ('error', 'failure', 'skipped') for e in c)]
    return dict(passed=len(entries) - len(failures), total=len(entries), failed_or_skipped=failures)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for key in ('snapshot', 'upstream', 'deps', 'python-prefix', 'out'):
        p.add_argument('--' + key, required=True, type=Path)
    p.add_argument('--stage', required=True, type=int, choices=(1, 2, 3))
    args = p.parse_args()
    args.out.mkdir(mode=0o700, parents=True)
    suites = dict(rename=['/grader/rename_cases.py'], upstream=[f'/upstream/test_{s}.py' for s in UPSTREAM])
    if args.stage >= 2:
        suites['planner'] = ['/grader/planner_cases.py']
    if args.stage >= 3:
        suites['ci'] = ['/grader/ci_cases.py']
    with tempfile.TemporaryDirectory() as tmp:
        shim = Path(tmp)
        app = shim / 'dotenv'
        app.write_text('#!/bin/sh\nexec /opt/python/bin/python3 -m dotenv "$@"\n')
        app.chmod(0o700)
        result = {s: grade_suite(args, shim, s, files) for s, files in suites.items()}
    (args.out / 'summary.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result))


if __name__ == '__main__':
    main()
