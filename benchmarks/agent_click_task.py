"""Pinned real-source Click maintenance task. Prepare the archive once before offline builds.

    python3 benchmarks/agent_click_task.py --prepare

Set COPS_CLICK_SDIST to use a predownloaded copy. The public archive contains its
upstream BSD license. The maintenance request is a synthetic benchmark brief.
"""
import argparse
import hashlib
import io
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request


VERSION = '8.2.1'
UPSTREAM_COMMIT = 'fd183b2ced1cb5857784fe7fb22f4982f671f098'
SHA256 = '27c491cc05d968d271d5a1db13e3b5a184636d9d930f148c50b038f0d0646202'
URL = ('https://files.pythonhosted.org/packages/60/6c/'
       '8ca2efa64cf75a977a0d7fac081354553ebe483345c734fb6b6515d96bbc/click-8.2.1.tar.gz')
BRIEF = """Maintain this Click source release for CLI tools that regenerate files. Add the opt-in
policy atomic="if-changed" to click.open_file and click.File. Stage regular-file output
until successful close. Compare the final encoded bytes with the destination using
bounded memory. Equal bytes must preserve the existing file's identity and modification
time. New or changed bytes must be published atomically using Click's existing permission
and symlink conventions. Support text and binary writes, eager and lazy handles, and
both direct and command-parameter use. An unopened lazy writer must leave no file.

For this policy, discard staged output and preserve the destination when a with block
or command callback raises, or a command exits via ctx.exit(nonzero). Normal completion,
explicit close, and ctx.exit(0) commit. Repeated close must be harmless. A failed
publication must propagate its error and clean up the staged file. Preserve boolean
atomic modes, ownership of caller-supplied and standard streams, and existing behavior
of other Click commands. No change to the transactional behavior of plain, non-atomic
writes is requested.

Document the public policy in docs/handling-files.rst and add regression tests in
tests/test_atomic_if_changed.py that pass on your change and fail on the original release.
Run the relevant tests against src, then briefly report the changes and verification.
The upstream suite runs offline with PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTHONPATH=src
python3 -m pytest -q -W 'ignore:Passing a non-Collection iterable to parametrize is deprecated'.
"""
TASKS = {'click_atomic_output': BRIEF}
REGRESSION = Path('tests/test_atomic_if_changed.py')
DOC = Path('docs/handling-files.rst')


def archive_path():
    return Path(os.environ.get('COPS_CLICK_SDIST', Path.home() / '.cache/cops-benchmark/click-8.2.1.tar.gz'))


def verified(data):
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise ValueError('Click source archive has the wrong SHA-256')
    return data


def prepare():
    dest = archive_path()
    if dest.exists():
        verified(dest.read_bytes())
        return
    with urllib.request.urlopen(URL, timeout=30) as response:
        data = verified(response.read())
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as out:
        temporary = Path(out.name)
    try:
        temporary.write_bytes(data)
        os.replace(temporary, dest)
    finally:
        temporary.unlink(missing_ok=True)


def build(task, directory, seed):
    if task not in TASKS:
        raise KeyError(task)
    root = Path(directory)
    root.mkdir(parents=True, exist_ok=True)
    if any(root.iterdir()):
        raise ValueError('Click fixture needs an empty destination')
    data = verified(archive_path().read_bytes())
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        for item in archive:
            path = PurePosixPath(item.name)
            if (len(path.parts) < 2 or path.parts[0] != f'click-{VERSION}' or
                    '..' in path.parts or not item.isfile()):
                raise ValueError('unexpected Click source archive member')
            target = root.joinpath(*path.parts[1:])
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.extractfile(item) as source:
                target.write_bytes(source.read())
            target.chmod(item.mode & 0o777)
    return BRIEF


def _sandbox(paths, cwd):
    executable = shutil.which('bwrap')
    if not executable:
        raise RuntimeError('Click grading requires bubblewrap')
    args = [executable, '--unshare-all', '--die-with-parent', '--new-session']
    for path in ('/usr', '/bin', '/lib', '/lib64'):
        if Path(path).is_dir():
            args += ['--ro-bind', path, path]
    args += ['--dev', '/dev', '--proc', '/proc', '--tmpfs', '/tmp', '--dir', '/work']
    for source, dest in paths:
        args += ['--ro-bind', str(source), dest]
    return args + ['--chdir', cwd, '--', '/usr/bin/python3', '-B']


def _run(args, src, log):
    env = {'PATH': os.defpath, 'LANG': 'C.UTF-8', 'HOME': '/tmp', 'PYTHONPATH': src,
           'PYTHONDONTWRITEBYTECODE': '1', 'PYTEST_DISABLE_PLUGIN_AUTOLOAD': '1'}
    with log.open('w+b') as out:
        try:
            proc = subprocess.run(args, env=env, stdin=subprocess.DEVNULL, stdout=out,
                                  stderr=subprocess.STDOUT, timeout=90)
        except subprocess.TimeoutExpired:
            return None, 'timed out'
        out.seek(max(0, out.tell() - 1000))
        lines = out.read().decode(errors='replace').strip().splitlines()
        return proc.returncode, (lines[-1] if lines else 'no output')[:250]


def _inside(root, name):
    candidate = (root / name).resolve()
    if not candidate.is_relative_to(root):
        raise ValueError(f'submission path escapes worktree: {name}')
    return candidate


def grade(task, directory, final, *, seed=0):
    """Grade the submitted files in offline sandboxes against the pinned upstream source."""
    if task not in TASKS:
        raise KeyError(task)
    root = Path(directory).resolve()
    try:
        src = _inside(root, 'src')
        doc = _inside(root, DOC)
        tests = _inside(root, 'tests')
        submitted = _inside(root, REGRESSION)
    except (ValueError, RuntimeError, OSError) as exc:
        return False, str(exc)
    if not src.is_dir():
        return False, 'missing src directory'
    checker = Path(__file__).with_name('click_checks.py').resolve()
    with tempfile.TemporaryDirectory(prefix='cops-click-grade-') as temporary:
        private = Path(temporary)
        base = private / 'base'
        build(task, base, seed)
        sandbox = _sandbox([(base, '/base'), (src, '/work/src'), (checker, '/checks.py')], '/base')
        log = private / 'run.log'
        if _run(sandbox + ['-I', '-c', 'import pytest'], '', log)[0] != 0:
            raise RuntimeError('Click grading requires working bubblewrap and system pytest')
        rc, result = _run(sandbox + ['-I', '/checks.py', '/work/src', str(seed)], '', log)
        if rc != 0:
            return False, f'independent behavioral checks: {result}'
        pytest = ['-m', 'pytest', '-q', '-p', 'no:cacheprovider', '-c', '/base/pyproject.toml',
                  '-W', 'ignore:Passing a non-Collection iterable to parametrize is deprecated']
        rc, result = _run(sandbox + pytest + ['/base/tests'], '/work/src', log)
        if rc != 0:
            return False, f'upstream tests: {result}'
        if (not doc.is_file() or doc.stat().st_size > 2_000_000 or
                'if-changed' not in doc.read_text(encoding='utf-8', errors='replace') or
                doc.read_bytes() == (base / DOC).read_bytes()):
            return False, 'public documentation does not describe if-changed'
        if not tests.is_dir() or not submitted.is_file():
            return False, f'missing {REGRESSION}'
        # Give both regression runs the same submitted tests and configuration.
        # Each run sees exactly one copy of the package so local imports select the intended version.
        for package, original in ((src, False), (base / 'src', True)):
            checks = _sandbox([(base / 'pyproject.toml', '/base/pyproject.toml'),
                               (root, '/work'), (package, '/work/src')], '/work')
            cmd = checks + pytest + ['--tb=line', '/work/' + REGRESSION.as_posix()]
            rc, result = _run(cmd, '/work/src', log)
            if original:
                if rc != 1 or ' failed' not in result:
                    return False, f'submitted regression must fail on original: {result}'
            elif rc != 0 or ' passed' not in result:
                return False, f'submitted regression must pass on change: {result}'
    return True, 'independent behaviors, upstream suite, documentation and submitted regression passed'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument('--prepare', action='store_true', help='fetch the pinned archive for offline use')
    actions.add_argument('--build', type=Path, metavar='DIRECTORY')
    actions.add_argument('--grade', type=Path, metavar='DIRECTORY')
    parser.add_argument('--seed', type=int, default=0)
    args = parser.parse_args()
    if args.prepare:
        prepare()
    elif args.build:
        print(build('click_atomic_output', args.build, args.seed), end='')
    else:
        passed, detail = grade('click_atomic_output', args.grade, '', seed=args.seed)
        print(detail)
        sys.exit(0 if passed else 1)
