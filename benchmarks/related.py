"""Replay the prepared workflow with the caller's path list removed.

Point this at the parent of the four clean indexed fixtures. Measure the
entire first request, including instructions, using locally cached ranks.
Do not run an agent or send files anywhere.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys

from compact import costs
import deployed
from workflow_tokens import ENCODINGS, ROOT, tokenizers


def brief(project):
    header, hints, task = deployed.brief(project).split(b'\n\n', 2)
    if not hints.startswith(b'Paths '):
        raise ValueError('expected a separate path list')
    return header + b'\n\n' + task


def command(project, arm, runtime=ROOT):
    args = [sys.executable, runtime / 'tools' / 'checked_task.py', '--attempts', '2']
    return args + (['--no-context'] if arm == 'shell' else ['--related', '--proposal', '-c40000'])


def measure(root, encoders):
    results = {}
    for project, paths in deployed.PRIORITIES.items():
        row = results[project] = {}
        for key, cmd, task in [('explicit', deployed.command, deployed.brief), ('automatic', command, brief)]:
            data = subprocess.check_output(cmd(project, 'cops'), input=task(project), cwd=root / project,
                                           timeout=30)
            names = [line[3:] for line in data.decode().splitlines() if line.startswith('@@ ')]
            included = {name.split(' (')[0] for name in names}
            if not (len(included) == len(names) and b'Git status was clean at capture.' in data):
                raise ValueError('expected a clean indexed fixture')
            row[key] = dict(costs(data, encoders), files=names, missing_paths=sorted(set(paths) - included))
    return results


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('fixtures', type=Path)
    args = parser.parse_args()
    encoders = tokenizers()
    if set(encoders) != set(ENCODINGS):
        parser.error('requires both cached tiktoken encodings')
    print(json.dumps(measure(args.fixtures, encoders), indent=2))
