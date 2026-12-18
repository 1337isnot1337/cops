"""Preview the paired workflows on a clean indexed fixture. No agent is started.

Both groups receive the same request and path hints. The ordinary editor
uses its shell tools to read and change files. Its peer gets prepared
context and proposes one patch. Both have the same caller-run checks.
"""
import argparse
from pathlib import Path
import subprocess
import sys

from agent_click_task import BRIEF, DOC
import checked
from selected_context import DEFINITIONS, selection


PRIORITIES = {**checked.PRIORITIES, 'click': [DOC.as_posix(), *DEFINITIONS]}


def brief(project):
    if project != 'click':
        return checked.brief(project).replace(b'Give one concise handoff.',
                                              b'Use the handoff format described below.')
    hints = [DOC.as_posix(), *(path + '  ' + ', '.join(names) for path, names in DEFINITIONS.items())]
    return (
        'Use only this checkout, with no external access, installations, other agents, mail, publishing '
        'or commits. Keep the original tests and configuration intact. Change only the Click Python '
        'sources under src/click, the requested documentation and new test file. Python 3.14, pytest, '
        'Git and rg are available. Keep PYTHONPATH intact. Leave no scratch. The caller runs your new '
        'regression, the arguments, basic, context, types and utils test modules in isolated copies, '
        'then checks Git changes. Leave verification to the caller, including where requested below. '
        'Collect any missing context together and batch related changes. Use the handoff format described '
        'below.\n\nPaths and definitions of interest in this checkout\n' + '\n'.join(hints) +
        '\n\n' + BRIEF.rstrip()
    ).encode()


def command(project, arm, runtime=checked.ROOT):
    if project == 'click':
        args = [sys.executable, runtime / 'tools' / 'checked_task.py', '--attempts', '2']
        args += ['--no-context'] if arm == 'shell' else selection()
    else:
        args = checked.command(project, arm, runtime)
    if arm == 'cops':
        args.append('--proposal')
    return args


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('fixture', type=Path)
    parser.add_argument('project', choices=PRIORITIES)
    parser.add_argument('arm', choices=['shell', 'cops'])
    args = parser.parse_args()
    subprocess.run(command(args.project, args.arm), cwd=args.fixture, input=brief(args.project), check=True)
