"""Grade submitted production code against immutable upstream and independent cases."""

import argparse
import json
from pathlib import Path
import re
import subprocess
import sysconfig

from fixture import HERE, fixture_hash, save_json, sha


def run(work, code, runtime, command):
    installed = Path(sysconfig.get_path('purelib')) / 'tomlkit'
    args = [
        'bwrap',
        '--unshare-all',
        '--die-with-parent',
        '--new-session',
        '--clearenv',
        '--ro-bind',
        '/usr',
        '/usr',
        '--tmpfs',
        '/usr/local',
        '--symlink',
        'usr/bin',
        '/bin',
        '--symlink',
        'usr/lib',
        '/lib',
        '--symlink',
        'usr/lib',
        '/lib64',
        '--dev',
        '/dev',
        '--proc',
        '/proc',
        '--tmpfs',
        '/tmp',
        '--dir',
        '/bench-home',
        '--overlay-src',
        str(work),
        '--tmp-overlay',
        '/work',
        '--ro-bind',
        str(code),
        '/work/tomlkit',
        '--ro-bind',
        str(runtime),
        '/usr/local/lib/bench-python',
        '--ro-bind',
        str(HERE / 'acceptance.py'),
        '/acceptance.py',
        '--chdir',
        '/work',
    ]
    for command_name in ('pytest', 'py.test'):
        args += ['--ro-bind', str(runtime / 'pytest-entry'), '/usr/bin/' + command_name]
    for package in [installed, *sorted(installed.parent.glob('tomlkit-*.dist-info'))]:
        if package.is_dir():
            args += ['--tmpfs', str(package)]
    for key, value in {
        'HOME': '/bench-home',
        'USER': 'bench',
        'PATH': '/usr/bin:/bin',
        'LANG': 'C.UTF-8',
        'PYTHONPATH': '/work:/usr/local/lib/bench-python',
        'PYTEST_DISABLE_PLUGIN_AUTOLOAD': '1',
        'PYTHONDONTWRITEBYTECODE': '1',
    }.items():
        args += ['--setenv', key, value]
    return subprocess.run(
        args + ['--', *command],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=120,
        text=True,
        errors='replace',
    )


def grade(prepared, submission, stage, expected_digest, logdir):
    manifest = json.loads((prepared / 'fixture.json').read_text())
    if fixture_hash(submission) != expected_digest:
        raise ValueError('submission digest differs from frozen checkpoint')
    if not 1 <= stage <= 3:
        raise ValueError('unknown stage')
    for tree, digest in [
        ('base', manifest['base_files']),
        ('runtime', manifest['runtime']),
        ('reference-3', manifest['references'][2]),
    ]:
        if fixture_hash(prepared / tree) != digest:
            raise ValueError('grading fixture differs from registered input')
    code = submission / 'tomlkit'
    logdir.mkdir(mode=0o700, parents=True, exist_ok=False)
    result = {'stage': stage, 'submission_sha256': expected_digest, 'panels': [], 'passed': False}
    if code.is_dir() and not code.is_symlink() and not any(p.is_symlink() for p in code.rglob('*')):
        for i, (tests, count) in enumerate(zip([['tests'], *manifest['panels'][:stage]], [1422, 12, 2, 1])):
            source = prepared / ('base' if i == 0 else 'reference-3')
            proc = run(
                source,
                code,
                prepared / 'runtime',
                ['python', '-m', 'pytest', '-q', '-p', 'no:cacheprovider', '--tb=no', *tests],
            )
            (logdir / f'panel-{i}.log').write_text(proc.stdout)
            summary = next((l for l in reversed(proc.stdout.splitlines()) if ' in ' in l), '')
            passes = re.search(r'\b(\d+) passed\b', summary)
            got = int(passes[1]) if passes else 0
            good = (
                proc.returncode == 0
                and got == count
                and not re.search(r'\b(skipped|xfailed|xpassed|deselected)\b', summary)
            )
            result['panels'].append(
                {'expected': count, 'passed': got, 'exit': proc.returncode, 'complete': good}
            )
        script = "exec(compile(open('/acceptance.py').read(), '/acceptance.py', 'exec'))"
        proc = run(prepared / 'base', code, prepared / 'runtime', ['python', '-c', script])
        (logdir / 'independent.log').write_text(proc.stdout)
        try:
            rows = json.loads(proc.stdout)
        except ValueError:
            rows = []
        passed = 0
        if (
            proc.returncode == 0
            and isinstance(rows, list)
            and len(rows) == 3
            and all(isinstance(r, list) and len(r) == 2 for r in rows)
        ):
            passed = sum(case == 'pass' for group in rows[:stage] for case in group)
        result['independent'] = {'passed': passed, 'expected': stage * 2}
        result['passed'] = passed == stage * 2 and all(p['complete'] for p in result['panels'])
    if fixture_hash(submission) != expected_digest:
        raise ValueError('submission changed during grade')
    save_json(logdir / 'grade.json', result)
    return result


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--prepared', type=Path, required=True)
    p.add_argument('--submission', type=Path, required=True)
    p.add_argument('--stage', type=int, choices=(1, 2, 3), required=True)
    p.add_argument('--expected-digest', required=True)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    print(json.dumps(grade(a.prepared.resolve(), a.submission.resolve(), a.stage, a.expected_digest, a.out)))
