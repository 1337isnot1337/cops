"""Reproduce either initial checked-task prompt from a clean release fixture.

Only renders a preview. Both arms have the same path hints, controller,
test policy, caller instructions and budget for attempts.
"""
import argparse
from pathlib import Path
import subprocess
import sys

from compact import PROJECTS, ROOT


PRIORITIES = {
    'wheel': ['pyproject.toml', 'tests/conftest.py', 'src/wheel/wheelfile.py',
              'src/wheel/cli/__init__.py', 'src/wheel/cli/pack.py', 'src/wheel/cli/tags.py',
              'src/wheel/cli/unpack.py', 'docs/reference/wheel_pack.rst',
              'docs/reference/wheel_tags.rst', 'docs/reference/wheel_unpack.rst'],
    'packaging': ['pyproject.toml', 'docs/index.rst', 'src/packaging/markers.py',
                  'src/packaging/requirements.py'],
    'dotenv': ['setup.cfg', 'tests/conftest.py', 'src/dotenv/main.py', 'src/dotenv/parser.py',
               'src/dotenv/cli.py', 'src/dotenv/__init__.py', 'README.md'],
}


def brief(project):
    directory = ROOT / 'benchmarks' / PROJECTS[project]
    paths = sorted(directory.glob('[123]*.txt'))
    if len(paths) != 3:
        raise ValueError('expected three milestone briefs')
    task = '\n'.join(p.read_text(encoding='utf-8') for p in paths).rstrip()
    return (
        'Complete all three milestones as one release in this checkout. Use only this checkout, '
        'with no external access, installations, other agents, mail, publishing or commits. '
        'Keep original tests and build configuration intact. System Python 3.14, pytest, Git and rg '
        'are available. Keep PYTHONPATH intact. Leave no scratch. The caller runs focused upstream '
        'tests and your new regression tests in isolated copies, then checks Git changes. '
        'Leave all of that verification to the caller, including where requested below. '
        'Reuse the supplied evidence when sufficient and implement related work in one batch. '
        'Give one concise handoff.\n\nPaths of interest in this checkout\n'
        + '\n'.join(PRIORITIES[project]) + '\n\n' + task
    ).encode()


def command(project, arm, runtime=ROOT):
    options = ['--no-context'] if arm == 'shell' else [
        flag for path in PRIORITIES[project] for flag in ('--include', path)]
    return [sys.executable, runtime / 'tools' / 'checked_task.py', '-n', str(len(PRIORITIES[project])),
            '-c40000', '--attempts', '2', *options]


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('fixture', type=Path)
    parser.add_argument('project', choices=PROJECTS)
    parser.add_argument('arm', choices=['shell', 'cops'])
    args = parser.parse_args()
    subprocess.run(command(args.project, args.arm), cwd=args.fixture, input=brief(args.project), check=True)
