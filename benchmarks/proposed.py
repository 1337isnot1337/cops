"""Preview a checked proposal prompt. Both arms use the same read-only protocol."""
import argparse
from pathlib import Path
import subprocess

import checked

PRIORITIES = checked.PRIORITIES


def brief(project):
    return checked.brief(project).replace(b'Give one concise handoff.',
                                          b'Give the required patch as your final handoff.')


def command(project, arm, runtime=checked.ROOT):
    return [*checked.command(project, arm, runtime), '--proposal']


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('fixture', type=Path)
    parser.add_argument('project', choices=PRIORITIES)
    parser.add_argument('arm', choices=['shell', 'cops'])
    args = parser.parse_args()
    subprocess.run(command(args.project, args.arm), cwd=args.fixture, input=brief(args.project), check=True)
