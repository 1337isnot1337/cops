"""Replay compact pytest output on a two-regression Click fixture and a retained dotenv repair."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import stat
import statistics
import subprocess
import sys
import tempfile
import time

import tiktoken


def token_counts(command, output, encoders):
    normalized = re.sub(r'(?m)^log [^\n]+$', 'log /tmp/cops-pytest-example', output)
    return {name: [len(enc.encode_ordinary(command)), len(enc.encode_ordinary(output)),
                   len(enc.encode_ordinary(normalized))] for name, enc in encoders.items()}


def run(case, source, check, modules, python, encoders):
    env = {k: v for k, v in os.environ.items() if not k.startswith('PYTEST_')}
    env.update(PYTEST_DISABLE_PLUGIN_AUTOLOAD='1', PYTEST_PLUGINS='cops_pytest_agent',
               PYTHONDONTWRITEBYTECODE='1', PYTHONPATH=os.pathsep.join([str(modules), str(source / 'src')]),
               TMPDIR='/tmp')
    argv = ['-m', 'pytest', '-q', '--tb=short', *check]
    start = time.monotonic()
    proc = subprocess.run([python, *argv], cwd=source, env=env, capture_output=True,
                          text=True, timeout=120)
    ms = 1000 * (time.monotonic() - start)
    lines = proc.stdout.splitlines()
    if proc.returncode not in (0, 1) or not lines or proc.stderr:
        raise RuntimeError(f'{case}: {proc.stdout[-300:]} {proc.stderr[-300:]}')
    wants_log = lines[-1].startswith('log ')
    failures = []
    recovery = None
    if wants_log:
        log = Path(lines[-1][4:])
        try:
            assert stat.S_IMODE(log.stat().st_mode) == 0o600
            lookup = ['rg', '^(FAILED|ERROR) ', str(log)]
            recovered = subprocess.run(lookup, capture_output=True, text=True, check=True)
            failures = recovered.stdout.splitlines()
            recovery = {name: len(enc.encode_ordinary(shlex.join(lookup))) +
                         len(enc.encode_ordinary(recovered.stdout)) for name, enc in encoders.items()}
        finally:
            log.unlink()
    summary = lines[-2 if wants_log else -1]
    diagnoses = [s for s in lines if 'TypeError:' in s]
    return (dict(ms=ms, recovery=recovery, tokens=token_counts(shlex.join(['python', *argv]), proc.stdout, encoders),
                 visible_int=any("'int'" in s for s in diagnoses),
                 visible_float=any("'float'" in s for s in diagnoses),
                 child_rows=sum('compared traceback:' in s for s in lines)),
            (proc.returncode, summary, tuple(failures)))


def measure(name, work, check, args, encoders):
    rows = {'baseline': [], 'candidate': []}
    expected = None
    for i in range(args.samples):
        for arm in (('baseline', 'candidate') if i % 2 == 0 else ('candidate', 'baseline')):
            row, outcome = run(name, work, check, getattr(args, arm), args.python, encoders)
            if expected is None:
                expected = outcome
            assert outcome == expected, (name, arm, outcome[:2], expected[:2])
            rows[arm].append(row)
    status, summary, failures = expected
    if name == 'click_regressions':
        assert len(failures) == 14 and all(r['visible_int'] and r['visible_float'] for r in rows['candidate'])
    if name.startswith('dotenv_'):
        assert len(failures) == (13 if name == 'dotenv_list' else 12)
        assert all(r['child_rows'] == 1 for r in rows['candidate'])
    if name == 'click_passing':
        assert status == 0 and '14 passed' in summary
    result = {'exit': status, 'summary': summary, 'matched_full_log_failures': len(failures)}
    for arm, samples in rows.items():
        result[arm] = {
            'median_ms': round(statistics.median(r['ms'] for r in samples), 2),
            'median_tokens': {enc: [statistics.median(r['tokens'][enc][i] for r in samples)
                                    for i in range(3)] for enc in encoders},
            'recover_all_failure_lines_command_plus_stdout': {
                enc: statistics.median(r['recovery'][enc] for r in samples) for enc in encoders
            } if failures else None,
            'visible_int': samples[0]['visible_int'], 'visible_float': samples[0]['visible_float'],
            'compared_traceback_rows': samples[0]['child_rows'],
        }
    return result


def copy_fixture(src, dst):
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns('.git', '.pytest_cache', '__pycache__', '.venv'))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for opt in ('baseline', 'candidate', 'click', 'dotenv'):
        p.add_argument('--' + opt, type=Path, required=True)
    p.add_argument('--python', default=sys.executable)
    p.add_argument('--samples', type=int, default=5)
    args = p.parse_args()
    if args.samples < 1:
        p.error('samples must be positive')
    args.baseline, args.candidate = args.baseline.resolve(), args.candidate.resolve()
    encoders = {n: tiktoken.get_encoding(n) for n in ('o200k_base', 'cl100k_base')}
    result = {
        'samples_per_condition': args.samples,
        'tokens': ['command', 'returned stdout', 'returned stdout with a common recovery path'],
        'reporter_sha256': {arm: {name: hashlib.sha256((getattr(args, arm)/name).read_bytes()).hexdigest()
                                  for name in ('cops_pytest.py', 'cops_pytest_agent.py')}
                            for arm in ('baseline', 'candidate')},
        'cases': {},
    }
    with tempfile.TemporaryDirectory() as temp:
        click, dotenv = Path(temp)/'click', Path(temp)/'dotenv'
        copy_fixture(args.click, click)
        copy_fixture(args.dotenv, dotenv)
        check = ['tests/test_types.py::test_range']
        result['cases']['click_passing'] = measure('click_passing', click, check, args, encoders)
        types = click/'src/click/types.py'
        body = types.read_text()
        for kind in ('int', 'float'):
            assignment = f'    _number_class = {kind}\n'
            assert body.count(assignment) == 1
            body = body.replace(assignment, '    _number_class = str\n')
        types.write_text(body)
        result['cases']['click_regressions'] = measure('click_regressions', click, check, args, encoders)
        check = ['tests/test_cli.py', '-k', 'rename_check']
        result['cases']['dotenv_list'] = measure('dotenv_list', dotenv, check, args, encoders)
        cli = dotenv/'src/dotenv/cli.py'
        body = cli.read_text()
        assert body.count('policy.get("files"), list)') == 1
        cli.write_text('import builtins\n' + body.replace('policy.get("files"), list)', 'policy.get("files"), builtins.list)'))
        result['cases']['dotenv_set'] = measure('dotenv_set', dotenv, check, args, encoders)
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
