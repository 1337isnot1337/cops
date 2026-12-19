"""Check final source in a fresh offline namespace with the original release tests."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

from run import PLAN, HERE, digest, fixture, save_json


def command(clean, source, project, mode):
    cxx = project in ('fmt', 'yaml')
    args = ['/usr/bin/bwrap', '--unshare-all', '--die-with-parent', '--clearenv',
            '--dev', '/dev', '--proc', '/proc', '--ro-bind', '/usr', '/usr',
            '--tmpfs', '/usr/local', '--tmpfs', '/tmp', '--dir', '/home/bench']
    for name in ('bin', 'lib', 'lib64', 'sbin'):
        path = Path('/') / name
        if path.is_symlink():
            args.extend(['--symlink', os.readlink(path), str(path)])
        elif path.is_dir():
            args.extend(['--ro-bind', str(path), str(path)])
    args.extend(['--ro-bind', str(clean), '/work'])
    for name in (('include', 'src') if cxx else ('src',)):
        module = source / name
        if module.is_symlink() or not module.is_dir():
            raise ValueError('missing or redirected source directory')
        if source != clean:
            args.extend(['--ro-bind', str(module), '/work/' + name])
    deps = Path(os.environ['COPS_BENCH_DEPS']) / project
    paths = '/work/src'
    if deps.is_dir():
        args.extend(['--ro-bind', str(deps), '/opt/deps'])
        paths += ':/opt/deps'
    env = dict(HOME='/home/bench', USER='bench', LANG='C.UTF-8', PATH='/usr/bin:/bin',
               PYTHONPATH=paths, PYTEST_DISABLE_PLUGIN_AUTOLOAD='1', PYTHONDONTWRITEBYTECODE='1',
               XDG_CACHE_HOME='/tmp/cache')
    for key, value in env.items():
        args.extend(['--setenv', key, value])
    if cxx:
        build = clean.parent / 'build'
        build.mkdir(exist_ok=True)
        args.extend(['--bind', str(build), '/tmp/build'])
    args.extend(['--chdir', '/work'])
    if mode == 'acceptance':
        args.extend(['--ro-bind', str(HERE / (project + '_check.py')), '/tmp/test_contract.py'])
        target = ['/tmp/test_contract.py']
    elif cxx:
        suite = 'FMT_TEST=ON -DFMT_DOC=OFF' if project == 'fmt' else 'YAML_CPP_BUILD_TESTS=ON -DYAML_CPP_BUILD_TOOLS=OFF -DCMAKE_CXX_FLAGS="-include cstdint"'
        target = 'format-test' if project == 'fmt' else 'yaml-cpp-tests'
        tests = '^format-test$' if project == 'fmt' else '^yaml-cpp::test$'
        script = ('cmake -S . -B /tmp/build -DCMAKE_POLICY_VERSION_MINIMUM=3.5 '
                  '-DCMAKE_CXX_STANDARD=17 -D' + suite + '\n'
                  'cmake --build /tmp/build --target ' + target + ' -j2\n'
                  "ctest --test-dir /tmp/build --no-tests=error --output-on-failure -R '" + tests + "'")
        return args + ['--', '/bin/bash', '-euc', script]
    elif project == 'wheel':
        target = ['tests/test_wheelfile.py', 'tests/test_metadata.py']
    else:
        target = ['tests']
    return args + ['--', '/usr/bin/python3', '-m', 'pytest', '-q', '-p', 'no:cacheprovider', *target]


def grade(project, cases, private):
    record = json.loads((private / 'record.json').read_text()) if private else None
    modes = ['upstream', 'acceptance'] if record else ['upstream']
    opening = record and record['inputs'].get('opening')
    if record:
        assert record['status'] != 'running' and record['project'] == project
        if opening and (project != 'dotenv' or len(record['turns']) != 1
                        or record['inputs']['grade.py'] != digest(HERE / 'grade.py')):
            raise ValueError('opening trial or grader mismatch')
        key = project + '_check.py'
        if digest(HERE / key) != record['inputs'][key]:
            raise ValueError('acceptance suite changed after enrollment')
    scores = {}
    with tempfile.TemporaryDirectory() as tmp:
        clean = Path(tmp) / 'pristine'
        tree = fixture(cases / project, clean, PLAN['projects'][project][1])
        if record and (record['tree'] != tree or (private / 'work').is_symlink()):
            raise ValueError('work tree mismatch')
        for mode in modes:
            source = private / 'work' if record else clean
            args = command(clean, source, project, mode)
            if opening and mode == 'acceptance':
                args += ['-k', 'test_1_']
            start = time.monotonic()
            result = subprocess.run(args, env={}, cwd=tmp, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=600)
            scores[mode] = dict(status=result.returncode, seconds=round(time.monotonic() - start, 2))
            if opening and mode == 'acceptance':
                scores[mode]['opening'] = True
            if private:
                (private / (mode + '.log')).write_bytes(result.stdout)
            else:
                print(result.stdout.decode(errors='replace'))
            print(project, mode, result.returncode, flush=True)
    if private:
        save_json(private / 'scores.json', scores)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project', choices=PLAN['projects'])
    parser.add_argument('--cases', type=Path, required=True)
    parser.add_argument('--private', type=Path)
    options = parser.parse_args()
    grade(options.project, options.cases.resolve(), options.private)
