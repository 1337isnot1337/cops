"""Replay two observed read commands on pinned python-dotenv source with one controlled edit."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import statistics
import subprocess
import tempfile
import time

import tiktoken


REV = 'd6c0b9638349a7dd605d60ee555ff60421c1a594'
MAIN = 'src/dotenv/main.py'
CLI = 'src/dotenv/cli.py'
RANGES = (((222, 390), (120, 170)), ((238, 350), (125, 186)))
REFERENCE = re.compile(rb'^(@\d+(?::\d+-\d+)?)\n', re.MULTILINE)


def run(command, root, env):
    start = time.perf_counter_ns()
    result = subprocess.run(['/bin/bash', '-c', command], cwd=root, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
    return result.stdout, (time.perf_counter_ns() - start) / 1e6


def benchmark(repo, binary, repeat, atomic, style):
    enc = tiktoken.get_encoding('o200k_base')
    name = 'cops-read' if style == 'long' else 'r'

    def tokens(data):
        return len(enc.encode(data.decode() if isinstance(data, bytes) else data,
                              disallowed_special=()))

    files = {name: subprocess.check_output(['git', '-C', repo, 'show', REV + ':' + name])
             for name in (MAIN, CLI)}
    rows = []
    latencies = {kind: [] for kind in ('shell', 'reader', 'one_recovery')}
    with tempfile.TemporaryDirectory(prefix='source-refs-') as tmp:
        root = Path(tmp)
        tool = root / 'bin' / name
        tool.parent.mkdir()
        tool.symlink_to(binary)
        (root / MAIN).parent.mkdir(parents=True)
        for attempt in range(repeat):
            session = root / str(attempt)
            session.mkdir(mode=0o700)
            env = dict(os.environ, COPS_READ_SESSION=str(session),
                       PATH=str(tool.parent) + os.pathsep + os.environ['PATH'])
            for path, data in files.items():
                (root / path).write_bytes(data)
            total_ms = dict(shell=0., reader=0., one_recovery=0.)
            for step, ranges in enumerate(RANGES):
                if step:
                    # Line 251 is blank in the pinned source. Keep line numbers stable.
                    original = files[MAIN].splitlines(keepends=True)
                    assert original[250] == b'\n'
                    original[250] = b'        # Controlled edit for the source-read replay.\n'
                    destination = root / MAIN
                    changed = destination.with_suffix('.new') if atomic else destination
                    changed.write_bytes(b''.join(original))
                    if atomic:
                        changed.replace(destination)
                shell = '; '.join(f"sed -n '{a},{b}p' {path}"
                                  for path, (a, b) in zip((MAIN, CLI), ranges))
                operands = [f'{path} {a} {b}' for path, (a, b) in zip((MAIN, CLI), ranges)]
                reader = (name + ' ' + ' '.join(operands) if style == 'batch' else
                          '; '.join(name + ' ' + operand for operand in operands))
                results = {}
                calls = [('shell', shell), ('reader', reader)]
                for label, command in (reversed(calls) if attempt % 2 else calls):
                    results[label], ms = run(command, root, env)
                    total_ms[label] += ms
                raw, compact = results['shell'], results['reader']
                if REFERENCE.search(raw):
                    raise ValueError('ambiguous literal reference in fixture')

                receipts = []

                def recover(match):
                    command = name + ' ' + match[1].decode()
                    data, _ = run(command, root, env)
                    receipts.append((command, data))
                    return data

                if REFERENCE.sub(recover, compact) != raw:
                    raise ValueError('recovered output differs from sed')
                observation = dict(shell_command=tokens(shell), shell_output=tokens(raw),
                                   reader_command=tokens(reader), reader_output=tokens(compact),
                                   references=len(receipts),
                                   recover_all_tokens=sum(tokens(c) + tokens(b)
                                                          for c, b in receipts))
                if step:
                    # Simulate needing the body of the Click unset command from the abbreviated read.
                    match = next((x for x in receipts if b'def unset(' in x[1]), None)
                    unseen_cli = b''.join(files[CLI].splitlines(keepends=True)[170:186])
                    if match is None or original[250] not in compact or unseen_cli not in compact:
                        raise ValueError('missing CLI reference, literal changed line or unread tail')
                    followup, data = match
                    (root / CLI).write_bytes(b'# Another edit after the read.\n')
                    recovered, ms = run(followup, root, env)
                    if recovered != data:
                        raise ValueError('later edit changed the recoverable bytes')
                    observation['one_recovery'] = dict(command=followup,
                        command_tokens=tokens(followup), output_tokens=tokens(data),
                        bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
                    total_ms['one_recovery'] = ms
                if attempt == 0:
                    rows.append(observation)
                elif observation != rows[step]:
                    raise ValueError('token counts or recovered bytes varied across repetitions')
            for key, value in total_ms.items():
                latencies[key].append(value)
    return dict(steps=rows, median_ms={key: statistics.median(v) for key, v in latencies.items()})


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('dotenv', type=Path, help='local Git clone containing the v1.0.1 commit')
    parser.add_argument('reader', type=Path, help='native cops-read executable')
    parser.add_argument('--repeat', type=int, default=11)
    parser.add_argument('--style', choices=('long', 'short', 'batch'), default='batch',
                        help='long or short single-file commands, or one short batched command')
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error('--repeat must be positive')
    reader = args.reader.resolve(strict=True)
    print(json.dumps(dict(upstream_commit=REV, encoding='o200k_base',
                          reader_sha256=hashlib.sha256(reader.read_bytes()).hexdigest(),
                          repetitions=args.repeat, style=args.style,
                          inplace=benchmark(args.dotenv, reader, args.repeat, False, args.style),
                          atomic=benchmark(args.dotenv, reader, args.repeat, True, args.style)), indent=2))
