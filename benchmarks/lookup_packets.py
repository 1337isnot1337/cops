"""Attach the requested reads before treatment runs of agent_lookup_task.py."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

import agent_adapter
from agent_adapter import parse


def queries(prompt):
    # Only the question determines these commands. No files or grade data are consulted.
    if 'sync.log.gz' in prompt:
        terms = prompt.split('lines containing each of ', 1)[1].split('.', 1)[0]
        return ['54', '-t', terms.replace(', ', ','), 'sync.log.gz']
    if 'tables.py' in prompt:
        terms = prompt.split('For each of ', 1)[1].split(', report', 1)[0]
        return ['54', terms.replace(', ', ','), 'tables.py', 'reads.py', 'lookup.py']
    if 'check_untracked' in prompt:
        terms = prompt.split('containing any of ', 1)[1].split('.', 1)[0]
        pattern = '|'.join(map(re.escape, terms.split(', ')))
        return ['29', '-le', pattern, 'review,check_untracked', 'review.py', '::',
                '29', '-le', pattern, 'read_windows,windows', 'lookup.py']
    raise ValueError('unrecognized lookup task')


def attach(args, directory, private_directory, prompt):
    start = time.perf_counter()
    root = Path(os.environ.get('COPS_BENCH_SOURCE', Path(__file__).resolve().parents[1])).resolve(strict=True)
    data = subprocess.check_output([sys.executable, '-IBS', root / 'cops.py', '55', '-p', *args],
                                   input=prompt.encode(), cwd=directory, timeout=20)
    prompt = data.decode()
    info = dict(seconds=time.perf_counter() - start, commands=args, prompt_bytes=len(data))
    (Path(private_directory) / 'preparation.json').write_text(json.dumps(info))
    return prompt


def launch(arm, directory, private_directory, prompt, model, effort):
    if arm == 'treatment':
        prompt = attach(queries(prompt), directory, private_directory, prompt)
    return agent_adapter.launch(arm, directory, private_directory, prompt, model, effort)
