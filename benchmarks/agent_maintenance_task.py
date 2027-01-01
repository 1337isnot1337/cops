"""Replay two CLI changes together on the Python sources of COPS v0.14.2.

Use this file as both the task and the adapter for agents.py. Each seed
repeats the same maintenance issue. No worker receives a later COPS install.
The caller can prepare the designated excerpts from the old files.
"""
import os
from pathlib import Path
import re
import subprocess
import tempfile

import agent_adapter
from agent_adapter import parse as parse
from agent_click_task import _sandbox
from agent_lookup_task import REV
from lookup_packets import attach


TEST_REV = 'e495e64cdfb743b999884881d195f63c1443c3ff'
MODULES = ('src/cops_source.py', 'src/cops_verify.py')
NEW_TEST = 'tests/test_options.py'
READS = ['29', '-r0', 'add_source,render,source_read,read_sources', MODULES[0], '::', '11', MODULES[1]]
TASKS = ('options',)
ISSUE = """Implement two requested CLI options in this Python-only copy of COPS. Keep existing defaults.

1. In src/cops_source.py (add_source, render, source_read, read_sources), add 29 -e/--grep PATTERN.
Show only physical lines in each selected definition matching a Python regex. Include decorators.
Always print the existing range and qualified name as a header, even without hits, then absolute
1-based NUMBER:TEXT rows preserving indentation. With -l use a single row like 3-5 A.read:3,5
or 6 other: for no hits. No references. In 529 JSON, keep path, name, start, end and any incomplete
flag, replacing source with matches (objects with line and text), or lines (integers) for -l.
Support -G, pagination, full saves, missing names and partial parse failures as usual. Reject
explicit reference flags, count, signatures or diff with grep. Invalid patterns including oversized
repetitions should exit 2 and mention --grep without a traceback or writing a save.

2. In src/cops_verify.py add 53 -e/--edges N. Like -p but use N lines from each end. Require N > 0.
Preserve -p as 3. Reject combining -e with -p or -n. Keep overlap handling, gzip recovery, exit
codes and 553 JSON semantics. Treat the child's arguments literally.

Change only those two modules and add tests/test_options.py with a regression for each option.
Run python3 -B -m unittest discover -s tests. Batch related work where possible. Report results briefly."""


def git(*args):
    return subprocess.check_output(['git', '--no-replace-objects', *args],
                                   cwd=Path(__file__).resolve().parents[1], timeout=20)


def build(task, directory, seed):
    if task not in TASKS:
        raise ValueError(task)
    files = git('ls-tree', '--name-only', REV, 'src/').decode().splitlines()
    for name in ['cops.py', 'tests/test_portable_focus_diff.py', 'tests/test_portable_verify.py', *files]:
        path = Path(directory) / name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(git('show', f'{REV}:{name}'))
    return ISSUE


def launch(arm, directory, private_directory, prompt, model, effort):
    if arm == 'treatment':
        prompt = attach(READS, directory, private_directory, prompt)
    # The later runtime contains the reference implementation. Never mount it.
    return agent_adapter.launch('control', directory, private_directory, prompt, model, effort)


def check(root, suite):
    args = _sandbox([(root, '/work')], '/work') + ['-m', 'unittest', 'discover', '-s', 'tests', '-p', suite]
    env = dict(PATH=os.defpath, LANG='C.UTF-8', HOME='/tmp', PYTHONDONTWRITEBYTECODE='1', COPS_SOURCE_CACHE='0')
    with tempfile.TemporaryFile() as log:
        rc = subprocess.run(args, env=env, stdin=subprocess.DEVNULL, stdout=log,
                            stderr=subprocess.STDOUT, timeout=90).returncode
        log.seek(max(0, log.tell() - 2000))
        result = log.read().decode(errors='replace')
        n = re.search(r'^Ran (\d+) tests? in ', result, re.M)
        return rc, int(n[1]) if n else 0, (result.strip().splitlines() or ['no result'])[-1]


def grade(task, directory, final, *, seed):
    work = Path(directory)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        build(task, root, seed)
        old = {str(p.relative_to(root)): p.read_bytes() for p in root.rglob('*.py')}
        for p in work.rglob('*'):
            name = str(p.relative_to(work))
            if p.is_symlink() or not (p.is_dir() or p.is_file()):
                return False, 'unexpected file type'
            if p.is_file() and name not in old and name != NEW_TEST and p.suffix != '.pyc':
                return False, 'unexpected extra file'
        if any(not (work / name).is_file() for name in [*old, NEW_TEST]):
            return False, 'missing file'
        if any((work / name).read_bytes() != data for name, data in old.items() if name not in MODULES):
            return False, 'unrelated edits'
        (root / NEW_TEST).write_bytes((work / NEW_TEST).read_bytes())
        for name in MODULES:
            (root / name).write_bytes((work / name).read_bytes())
        rc, count, result = check(root, 'test_options.py')
        if rc or not count or result != 'OK':
            return False, 'submitted tests failed or skipped on the change'
        for name in MODULES:
            (root / name).write_bytes(old[name])
            rc, n, result = check(root, 'test_options.py')
            if rc != 1 or not n or not result.startswith('FAILED'):
                return False, f'submitted tests did not detect removal of {name} changes'
            (root / name).write_bytes((work / name).read_bytes())
        for name in ('test_portable_verify.py', 'test_portable_focus_grep.py'):
            (root / 'tests' / name).write_bytes(git('show', f'{TEST_REV}:tests/{name}'))
        rc, n, result = check(root, 'test_portable*.py')
        passed = rc == 0 and n == 24 and result == 'OK (skipped=2)'
        return passed, f'{n} independent and existing tests, {count} submitted, {result}'
