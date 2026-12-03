"""Compare compact pytest status-pair output on real Click and python-dotenv source."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
from statistics import median
import subprocess
import tempfile
import time

import tiktoken


TEST = """
import json
from pathlib import Path
import subprocess
import sys

def test_child(tmp_path):
    manifest = tmp_path / 'policy.json'
    manifest.write_text(json.dumps({'files': []}))
    p = subprocess.run([sys.executable, *ARGS], capture_output=True, text=True)
    assert (p.returncode, p.stderr) == (0, '')
"""


def replay(args, workspace, label, arguments, enc):
    (workspace / 'test_child.py').write_text(TEST.replace('ARGS', arguments))
    timings = {'before': [], 'after': []}
    outputs = {}
    saved_log = None
    for run in range(args.repeats):
        for variant in (('after', 'before') if run % 2 else ('before', 'after')):
            env = dict(os.environ, PYTEST_DISABLE_PLUGIN_AUTOLOAD='1', PYTEST_PLUGINS='cops_pytest_agent',
                       PYTHONPATH=os.pathsep.join([str(getattr(args, variant).resolve()), str(workspace / 'src')]),
                       TMPDIR=str(workspace))
            env.pop('PYTEST_ADDOPTS', None)
            started = time.perf_counter()
            proc = subprocess.run([args.python, '-m', 'pytest', '-q', '--basetemp', 'test-tmp', 'test_child.py'],
                                  cwd=workspace, env=env, capture_output=True, text=True, timeout=30)
            timings[variant].append(1000 * (time.perf_counter() - started))
            locator = re.search(r'(?m)^log (.+)$', proc.stdout)
            if proc.returncode != 1 or not locator or '1 failed' not in proc.stdout:
                raise ValueError(f'{label} {variant} did not produce the intended test failure')
            output = proc.stdout[:locator.start()]
            log_path = Path(locator[1])
            log = re.sub(r'\bin [0-9.]+s\b', 'in <duration>', log_path.read_text())
            log_path.unlink()
            if saved_log is not None and log != saved_log:
                raise ValueError(f'{label} full pytest log changed')
            saved_log = log
            if outputs.setdefault(variant, output) != output:
                raise ValueError(f'{label} {variant} produced inconsistent output')
    if 'compared traceback:' in outputs['before'] or 'compared traceback:' not in outputs['after']:
        raise ValueError(f'{label} expected one new child diagnosis')
    return {v: {'tokens_without_log_path': len(enc.encode(outputs[v])), 'median_ms': round(median(timings[v]), 2)}
            for v in ('before', 'after')}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('before', 'after', 'dotenv', 'click'):
        p.add_argument('--' + name, required=True, type=Path)
    p.add_argument('--python', default='python3')
    p.add_argument('--repeats', type=int, default=3)
    args = p.parse_args()
    if args.repeats < 1:
        p.error('repeats must be positive')
    enc = tiktoken.get_encoding('o200k_base')
    results = {}
    with tempfile.TemporaryDirectory() as folder:
        for package, arguments in [('dotenv', "['-m', 'dotenv', 'rename-check', str(manifest)]"),
                                   ('click', """['-c', 'from click.formatting import wrap_text; wrap_text("example", width=0)']""")]:
            w = Path(folder) / package
            w.mkdir()
            shutil.copytree(getattr(args, package) / 'src', w / 'src', ignore=shutil.ignore_patterns('__pycache__'))
            results[package] = replay(args, w, package, arguments, enc)
    print(json.dumps(results, indent=2))


if __name__ == '__main__':
    main()
