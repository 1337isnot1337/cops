"""Measure the optional native formatter against numbered ripgrep and ripgrep headings."""
import argparse
import json
import os
from pathlib import Path
import shlex
import statistics
import subprocess
import tarfile
import tempfile

import tiktoken

from search_filter_costs import REV, shell

CASES = dict(
    single="rg -n -C5 'def (set_key|unset_key)' src/dotenv/main.py",
    multiple="rg -n -C3 'def (set_key|unset_key|load_dotenv|dotenv_values)_?' src tests",
    selected="rg -n -C3 'def (set_key|unset_key|load_dotenv|dotenv_values)_?' src tests | head -n 15",
)


def measure(repo, binary, repetitions):
    encoder = tiktoken.get_encoding('o200k_base')
    with tempfile.TemporaryDirectory() as directory:
        directory = Path(directory)
        with tempfile.TemporaryFile() as archive:
            subprocess.run(['git', '-C', repo, 'archive', REV], stdout=archive, check=True)
            archive.seek(0)
            with tarfile.open(fileobj=archive) as files:
                files.extractall(directory, filter='data')
        (directory / 'g').symlink_to(binary)
        env = dict(os.environ, PATH=str(directory)+os.pathsep+os.environ['PATH'], LC_ALL='C')
        env.pop('RIPGREP_CONFIG_PATH', None)
        results = {}
        for name, original in CASES.items():
            cmds = {'rg': original}
            if name == 'selected':
                cmds['compact'] = 'g --exec bash -c ' + shlex.quote(original)
            else:
                cmds['heading'] = original.replace('rg ', 'rg --heading ', 1)
                cmds['compact'] = 'g ' + original[3:]
            bodies = {}
            ms = {k: [] for k in cmds}
            for i in range(repetitions):
                for k in list(cmds)[i % len(cmds):] + list(cmds)[:i % len(cmds)]:
                    body, elapsed = shell(cmds[k], directory, env)
                    if k in bodies and bodies[k] != body:
                        raise ValueError('ripgrep traversal order changed between repetitions')
                    bodies[k] = body
                    ms[k].append(elapsed)
            recovered = subprocess.run([binary, '--unpack'], input=bodies['compact'],
                                       capture_output=True, check=True)
            assert recovered.stdout == bodies['rg']
            results[name] = {k: dict(command_tokens=len(encoder.encode_ordinary(cmd)),
                                     output_tokens=len(encoder.encode_ordinary(bodies[k].decode())),
                                     elapsed_median_ms=round(statistics.median(ms[k]), 3))
                             for k, cmd in cmds.items()}
        return results


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('dotenv', type=Path)
    ap.add_argument('binary', type=Path)
    ap.add_argument('--repeat', type=int, default=21)
    args = ap.parse_args()
    if args.repeat < 1:
        ap.error('--repeat must be positive')
    os.sched_setaffinity(0, {min(os.sched_getaffinity(0))})
    print(json.dumps(measure(args.dotenv.resolve(), args.binary.resolve(strict=True), args.repeat), indent=2))
