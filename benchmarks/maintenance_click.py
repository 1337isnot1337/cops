"""Repeat the working-tree protocol on Click 8.2.1. Use as task and adapter."""
import subprocess

import maintenance_proposals as checked
from maintenance_proposals import parse
from agent_click_task import TASKS, build as unpack, grade as check


READS = (
    '11 docs/handling-files.rst',
    '114 -C0 src/click/_compat.py:1-17 src/click/core.py:1-52 src/click/types.py:1-32 src/click/utils.py:1-31',
    '27 open_stream,_AtomicFile src/click/_compat.py',
    '27 Context.__enter__,Context.__exit__,Context.with_resource,Context.call_on_close,Context.close,Context.exit src/click/core.py',
    '29 -C3 -e "_exit_stack|ctx[.]exit[(]|except Exit" Context.__init__,Command.main src/click/core.py',
    '27 File src/click/types.py',
    '27 LazyFile,KeepOpenFile,open_file,safecall src/click/utils.py',
    '27 test_file_atomics tests/test_arguments.py',
)


def build(task, directory, seed):
    brief = unpack(task, directory, seed)
    return brief + """
Use only this checkout. Keep existing tests and configuration intact. Limit edits to
src/click, docs/handling-files.rst and the requested new test file. Relevant code includes
open_stream and _AtomicFile in _compat.py, the Context lifecycle and Command.main in core.py,
File in types.py, and LazyFile, KeepOpenFile, safecall and open_file in utils.py. See also
test_file_atomics in tests/test_arguments.py. The caller runs the full pytest suite against
src before and after your patch and checks the diff. Leave verification to the caller.
If supplied code answers your questions, return the patch directly. Otherwise gather
missing context in one read if possible."""


def launch(arm, directory, private_directory, prompt, model, effort):
    return checked.launch(arm, directory, private_directory, prompt, model, effort, reads=READS, pytest=True)


def grade(task, directory, final, *, seed):
    # Independently reject changes to existing tests and build metadata.
    git = ['git', '-C', str(directory)]
    tracked = subprocess.check_output(git + ['diff', '--name-only', '-z', 'HEAD'])
    extra = subprocess.check_output(git + ['ls-files', '--others', '-z'])
    for name in (tracked + extra).decode().split('\0'):
        if (name and not name.startswith('src/click/') and
                name not in ('docs/handling-files.rst', 'tests/test_atomic_if_changed.py')):
            return False, 'unrelated edit'
    return check(task, directory, final, seed=seed)
