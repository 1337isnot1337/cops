"""Measure released and candidate root discovery with the same process and tokenizer settings."""
import argparse
import json
import os
from pathlib import Path
from statistics import median
import subprocess
import tempfile
import time

import tiktoken


def invoke(path, args, env):
    start = time.perf_counter_ns()
    result = subprocess.run([path, *args], env=env, capture_output=True)
    elapsed = (time.perf_counter_ns() - start) / 1e6
    return (result.returncode, result.stdout, result.stderr), elapsed


def measure(before, after, repeats):
    env = dict(os.environ, LC_ALL='C', COLUMNS='80', NO_COLOR='1', PYTHON_COLORS='0')
    enc = tiktoken.get_encoding('o200k_base')
    def cost(text):
        return len(enc.encode_ordinary(text))
    out = {'encoding': enc.name, 'repeats_per_cell': repeats, 'commands': {}, 'median_ms': {}}
    flags = ['--help', '-h', '-hh']
    baseline_checks = [('job',), ('q', 'fs', 'mode'), ('q', '2'), ('2', '--help'),
                       ('job', 'watch', '--help'), ('--json', '--help'), ('--save',),
                       ('--unknown',), ('--help', '--help')]
    with tempfile.TemporaryDirectory() as temporary:
        programs = {}
        for arm, root in [('before', before), ('after', after)]:
            directory = Path(temporary) / arm
            directory.mkdir()
            python = directory / 'cops'
            python.symlink_to(root.resolve() / 'cops.py')
            programs[arm] = {'python': python, 'native': root.resolve() / 'build/cops'}
        # Keep full-help/error program names identical across backends.
        observations = {}
        for arm, backends in programs.items():
            for runtime, exe in backends.items():
                for args in [(f,) for f in flags] + baseline_checks:
                    observations[arm, runtime, args] = invoke(exe, args, env)[0]
        for args in baseline_checks + [('-hh',)]:
            original = observations['before', 'python', args]
            assert all(observations[a, b, args] == original for a in programs for b in programs[a]), args
        for flag in flags:
            args = (flag,)
            row = {'command_tokens': cost('cops ' + flag)}
            for arm in programs:
                py = observations[arm, 'python', args]
                assert py == observations[arm, 'native', args] and py[0] == 0 and not py[2]
                row[arm + '_stdout_tokens'] = cost(py[1].decode())
            out['commands'][flag] = row
        assert observations['before', 'native', ('--help',)] == observations['after', 'native', ('-hh',)]
        for flag in ('--help', '-hh'):
            for backend in ('native', 'python'):
                timings = {arm: [] for arm in programs}
                for i in range(repeats):
                    for arm in (list(programs) if i % 2 == 0 else reversed(programs)):
                        result, ms = invoke(programs[arm][backend], (flag,), env)
                        assert result == observations[arm, backend, (flag,)]
                        timings[arm].append(ms)
                out['median_ms'][backend + ' ' + flag] = {arm: round(median(times), 3) for arm, times in timings.items()}
        root = out['commands']['--help']
        full = out['commands']['-hh']
        out['full_after_compact_command_plus_stdout'] = (root['command_tokens'] + root['after_stdout_tokens']
                                                          + full['command_tokens'] + full['after_stdout_tokens'])
        out['old_direct_full_command_plus_stdout'] = root['command_tokens'] + root['before_stdout_tokens']
        out['optional_session_instruction'] = 'cops -h lists groups and lookup syntax. cops -hh prints full help.'
        out['optional_session_instruction_tokens'] = cost(out['optional_session_instruction'])
    return out


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('baseline', type=Path)
    p.add_argument('candidate', type=Path)
    p.add_argument('--repeats', type=int, default=31)
    args = p.parse_args()
    if args.repeats < 1:
        p.error('--repeats must be positive')
    print(json.dumps(measure(args.baseline, args.candidate, args.repeats), indent=2))
