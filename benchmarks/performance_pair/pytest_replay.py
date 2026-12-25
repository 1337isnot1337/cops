"""Run pinned Click and wheel tests offline under bubblewrap. See TOKENS.md for dependencies."""
import argparse
from difflib import unified_diff
from hashlib import sha256
import json
from pathlib import Path
import re
import shlex
import subprocess
import sys
import sysconfig
import tempfile

from tokens import PROJECTS, snapshot, tokens

CASES = {
    'click': ('src/click/types.py', 'if not self.case_sensitive:', 'if self.case_sensitive:',
              ['options', 'termui', 'chain'],
              ['3 failed', 'test_case_insensitive_choice', 'test_case_insensitive_choice_returned_exactly',
               'test_usage_show_choices', ':603', ':636', ':1112', 'assert 2 == 0', '[True|False]']),
    'wheel': ('src/wheel/wheelfile.py', 'SOURCE_DATE_EPOCH', 'SOURCE_DATE', ['wheelfile', 'metadata'],
              ['1 failed', 'test_timestamp', ':166', '1980']),
}


def normalize(text):
    text = re.sub(r'in [0-9.]+s', 'in TIME', text)
    text = re.sub(r'object at 0x[0-9a-f]+>', 'object at ADDRESS>', text)
    return re.sub(r'(?m)^log /logs/[^\n]+$', 'log /tmp/cops-pytest-example', text)


def pytest_run(src, work, command, pytest8, broken):
    with tempfile.TemporaryDirectory() as logs:
        args = ['bwrap', '--unshare-all', '--die-with-parent', '--ro-bind', '/usr', '/usr',
                '--symlink', 'usr/bin', '/bin', '--symlink', 'usr/lib', '/lib', '--symlink', 'usr/lib64', '/lib64',
                '--proc', '/proc', '--dev', '/dev', '--tmpfs', '/tmp', '--ro-bind', sys.base_prefix, '/python',
                '--ro-bind', sysconfig.get_path('purelib'), '/packages', '--ro-bind', src, '/reporter',
                '--bind', work, '/work', '--bind', logs, '/logs', '--chdir', '/work', '--clearenv']
        if pytest8:
            args.extend(['--ro-bind', pytest8, '/extra'])
        packages = '/extra:/packages' if pytest8 else '/packages'
        env = dict(PATH='/python/bin:/usr/bin:/bin', PYTHONPATH='/reporter:/work/src:' + packages,
                   HOME='/tmp', TMPDIR='/logs', LC_ALL='C.UTF-8', PYTHONDONTWRITEBYTECODE='1', PYTHONHASHSEED='0',
                   PYTEST_DISABLE_PLUGIN_AUTOLOAD='1', PYTEST_PLUGINS='cops_pytest_agent')
        for key, value in env.items():
            args.extend(['--setenv', key, value])
        proc = subprocess.run([*args, '/python/bin/python3.14', '-m', *command], stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=60)
        if proc.returncode != int(broken) or proc.stderr:
            raise ValueError((command, proc.returncode, proc.stdout[:512], proc.stderr[:512]))
        match = re.search(r'(?m)^log /logs/(cops-pytest-[a-zA-Z0-9_-]+)$', proc.stdout)
        report = ''
        if match:
            path = Path(logs) / match[1]
            if path.is_symlink() or not path.is_file():
                raise ValueError('unexpected pytest log')
            report = normalize(path.read_text())
        return normalize(proc.stdout), report


def replay(args, project, reasons, broken):
    file, old, new, names, expected = CASES[project]
    tests = names + (['sdist'] if project == 'wheel' and reasons else [])
    cmd = ['pytest', '-q', *(f'tests/test_{name}.py' for name in tests)]
    runs = []
    for root in (args.before, args.after):
        with snapshot(args.fixtures / project, PROJECTS[project][0], []) as work:
            if project == 'click' and reasons:
                config = work / 'pyproject.toml'
                section = '[tool.pytest.ini_options]'
                config.write_text(config.read_text().replace(section, section + '\naddopts = ["-ra"]'))
            if broken:
                target = work / file
                data = target.read_text()
                if data.count(old) != 1:
                    raise ValueError(f'unexpected edit target in {file}')
                target.write_text(data.replace(old, new))
            runs.append(pytest_run(root.resolve() / 'src', work, cmd,
                                   args.pytest8.resolve() if project == 'click' else None, broken))
    (before, old_log), (after, new_log) = runs
    if broken:
        if not new_log or (old_log or before) != new_log:
            diff = unified_diff((old_log or before).splitlines(True), new_log.splitlines(True), n=1)
            raise ValueError(f'full reports differ for {project}\n' + ''.join(diff)[:1000])
        for item in expected:
            if item not in after or item not in (old_log or before):
                raise ValueError(f'missing {item!r} in {project} failure')
    elif not reasons and before != after:
        raise ValueError('clean control changed')
    counts = re.compile(r'\b\d+ (?:passed|failed|skipped|xfailed|xpassed|warnings?)\b')
    if ' passed' not in after or counts.findall(before) != counts.findall(after):
        raise ValueError(f'pytest totals differ for {project}')
    if reasons:
        labels = re.compile(r'^(?:SKIPPED|XFAIL|XPASS) .+$', re.M)
        if not labels.findall(before) or labels.findall(before) != labels.findall(after):
            raise ValueError(f'missing reason in {project}')
    price = tokens(shlex.join(cmd).encode())
    return dict(command=shlex.join(cmd), before=price + tokens(before.encode()), after=price + tokens(after.encode()),
                full_sha256=sha256(new_log.encode()).hexdigest() if new_log else None, reply=after)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('before', type=Path)
    parser.add_argument('after', type=Path)
    parser.add_argument('--fixtures', type=Path, required=True)
    parser.add_argument('--pytest8', type=Path, required=True, help='isolated target with pytest 8.4.2 for Click')
    args = parser.parse_args()
    result = {}
    for project in CASES:
        for reasons in (True, False):
            for broken in (True, False):
                case = ('project_ra' if project == 'click' else 'sdist') if reasons else 'control'
                key = f'{project}_{case}_{"broken" if broken else "clean"}'
                result[key] = replay(args, project, reasons, broken)
                print(key, result[key]['before'], result[key]['after'], file=sys.stderr, flush=True)
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
