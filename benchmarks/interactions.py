"""Score complete visible shell interactions. The built-in trajectories are deterministic replays."""
import argparse
import itertools
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile

import tiktoken

ROOT = Path(__file__).resolve().parents[1]
SHELL = [{'type': 'function', 'function': {'name': 'shell', 'description': 'Run a shell command.',
          'parameters': {'type': 'object', 'properties': {'cmd': {'type': 'string'}}, 'required': ['cmd']}}}]
TASKS = {
    'schema': ('For job-watch ID 502, give the allowed --until values separated by a space.', 'terminal change'),
    'traceback': ('Give the final Python exception headline in crash.log.', 'ValueError: stale receipt'),
    'statement': ('From crash.log, return the final exception headline and its recorded innermost source line, separated by |.', 'ValueError: stale receipt | decode()'),
    'windows': ('Give the inclusive ranges of retry lines within lines 1-30 and 90-120 of build.log, separated by spaces.', '2-20 93-116'),
    'sparse': ('Return lines 2, 32 and 66 of numbers.txt, separated by spaces.', 'item2 item32 item66'),
    'recovery': ('How many consecutive runs and physical lines does stream.log have? Return both counts.', '45 111'),
    'known': ('Give the byte size of note.md.', '8'),
}
PRIMERS = {
    'old': 'c id lists operation IDs. ID --help gives arguments. Shell tools are available.',
    'new': '8 WORDS finds IDs and operands. 8 ID gives options. Shell tools are available.',
}
WARM = {
    'statement': ('20 crash.log reports the location and exception. Read the displayed source from the log.', '25 crash.log reports the location, exception and displayed source.'),
    'windows': ('11 FILE FIRST LAST reads lines.', '24 FILE RANGES folds equal lines into numbered runs.'),
    'sparse': ('sed accepts numbered line selections.', '24 FILE RANGES reads numbered lines.'),
    'recovery': ('uniq -c counts consecutive equal lines.', '24 FILE [N-] folds equal lines; +N means continue there.'),
    'known': ('124 FILE gives its byte size.', '124 FILE gives its byte size.'),
}


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def make_fixtures(directory):
    directory.mkdir(exist_ok=True)
    files = {
        'crash.log': 'Traceback (most recent call last):\n  File "worker.py", line 12, in build\n    decode()\nValueError: stale receipt\nUploading diagnostics\nUpload complete\n',
        'build.log': ''.join('retry\n' if 2 <= n <= 20 or 93 <= n <= 116 else 'poll\n' for n in range(1, 121)),
        'numbers.txt': ''.join(f'item{n}\n' for n in range(1, 67)),
        'stream.log': ''.join((f'phase {n}\n') * (n % 4 + 1) for n in range(45)),
        'note.md': '# Notes\n',
    }
    if any((directory / name).exists() or (directory / name).is_symlink() for name in files):
        raise ValueError('fixture file already exists')
    for name, data in files.items():
        (directory / name).write_bytes(data.encode())


def replay(task, variant, directory, env):
    new = variant == 'new'
    primer = PRIMERS[variant]
    if task in WARM:
        primer += ' ' + WARM[task][int(new)]
    messages = [{'role': 'system', 'content': primer}, {'role': 'user', 'content': TASKS[task][0]}]
    calls = 0

    def shell(cmd, expected=0):
        nonlocal calls
        calls += 1
        cid = f't{calls}'
        messages.append({'role': 'assistant', 'tool_calls': [{'id': cid, 'type': 'function',
                         'function': {'name': 'shell', 'arguments': compact({'cmd': cmd})}}]})
        # Only the fixed fixture trajectories below are executed. --score executes no commands.
        proc = subprocess.run(['sh', '-c', cmd], cwd=directory, env=env, text=True, capture_output=True, timeout=10)
        result = {'exit': proc.returncode, 'stdout': proc.stdout, 'stderr': proc.stderr}
        messages.append({'role': 'tool', 'tool_call_id': cid, 'content': compact(result)})
        if proc.returncode != expected:
            raise ValueError(f'{cmd}: exit {proc.returncode}')
        return proc.stdout

    def runs(cmd, resume_file=None):
        rows = []
        while True:
            output = shell(cmd).splitlines()
            for row in output:
                if row.startswith('+'):
                    continue
                span, text = row.split('\t', 1)
                first, _, last = span.partition('-')
                rows.append((int(first), int(last or first), text))
            if not output or not output[-1].startswith('+'):
                return rows
            resume = int(output[-1][1:])
            if resume_file is None or (rows and resume <= rows[-1][1]):
                raise ValueError('non-advancing continuation')
            cmd = f'24 {resume_file} {resume}-'

    try:
        if task == 'schema':
            out = shell('8 502' if new else '502 --help')
            answer = ' '.join(re.search(r'--until \{([^}]+)\}', out).group(1).split(','))
        elif task == 'traceback':
            index = shell('8 traceback' if new else 'c id')
            found = re.search(r'(?m)^(\d+) .*# tb$' if new else r'(?m)^(\d+) tb\b', index)
            code = int(found.group(1))
            answer = shell(f'{code} crash.log').splitlines()[-1]
        elif task == 'statement':
            if new:
                _, headline, statement = shell('25 crash.log').splitlines()
            else:
                location, headline = shell('20 crash.log').splitlines()
                file, line = location.split(' in ', 1)[0].rsplit(':', 1)
                label = shlex.quote(f'  File "{file}", line {int(line)},')
                statement = shell(f'rg -F -A1 -- {label} crash.log').splitlines()[-1].strip()
            answer = f'{headline} | {statement}'
        elif task == 'windows':
            if new:
                rows = runs('24 build.log 1-30 90-120')
            else:
                values = shell('11 build.log 1 30 && 11 build.log 90 120').splitlines()
                rows = []
                for start, window in ((1, values[:30]), (90, values[30:])):
                    for value, group in itertools.groupby(window):
                        stop = start + len(list(group)) - 1
                        rows.append((start, stop, value))
                        start = stop + 1
            answer = ' '.join(f'{a}-{b}' for a, b, text in rows if text == 'retry')
        elif task == 'sparse':
            if new:
                answer = ' '.join(t for _, _, t in runs('24 numbers.txt 2 32 66'))
            else:
                answer = ' '.join(shell("sed -n '2p;32p;66p' numbers.txt").splitlines())
        elif task == 'recovery':
            if new:
                counts = [b - a + 1 for a, b, _ in runs('24 stream.log', 'stream.log')]
            else:
                counts = [int(line.split()[0]) for line in shell('uniq -c stream.log').splitlines()]
            answer = f'{len(counts)} {sum(counts)}'
        else:
            answer = shell('124 note.md').strip()
    except (ValueError, IndexError, AttributeError) as error:
        answer = f'failed: {error}'
    messages.append({'role': 'assistant', 'content': answer})
    return {'task': task, 'variant': variant, 'tools': SHELL, 'messages': messages}


def score(traces, encoding):
    enc = tiktoken.get_encoding(encoding)
    def tokens(value):
        return len(enc.encode(compact(value), disallowed_special=()))
    totals = {}
    print(encoding, 'variant task ok calls visible uncached')
    for trace in traces:
        task, variant, msgs = trace['task'], trace['variant'], trace['messages']
        tools = trace['tools']
        last = msgs[-1] if msgs else {}
        answer = last.get('content')
        ok = (last.get('role') == 'assistant' and not last.get('tool_calls') and
              isinstance(answer, str) and answer.strip() == TASKS[task][1])
        visible = tokens({'tools': tools, 'messages': msgs})
        # Estimate re-sending the entire prior context at each assistant turn, without caching.
        uncached = sum(tokens({'tools': tools, 'messages': msgs[:i]}) + tokens(msg)
                       for i, msg in enumerate(msgs) if msg['role'] == 'assistant')
        calls = sum(len(m.get('tool_calls', ())) for m in msgs if m['role'] == 'assistant')
        t = totals.setdefault(variant, [0, 0, 0, 0])
        t[0] += ok
        t[1] += 1
        t[2] += visible
        t[3] += uncached
        print(variant, task, int(ok), calls, visible, uncached)
    for variant, (ok, trials, visible, uncached) in totals.items():
        print(f'{variant}: {ok}/{trials} correct; {visible} visible tokens; '
              f'{visible / ok if ok else float("inf"):.1f} visible and '
              f'{uncached / ok if ok else float("inf"):.1f} uncached tokens per correct task')
    return all(ok == n for ok, n, _, _ in totals.values())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--score', type=Path, help='score real or replayed JSONL traces without executing them')
    mode.add_argument('--fixtures', type=Path, help='write the same task files for agent trials')
    parser.add_argument('--baseline', type=Path, default=ROOT, help='prior checkout (default: named/previous operations in this checkout)')
    parser.add_argument('--save', type=Path, help='write JSONL traces from the deterministic replay')
    args = parser.parse_args()
    if args.fixtures:
        make_fixtures(args.fixtures)
        for task, (prompt, _) in TASKS.items():
            print(task, prompt)
        return 0
    if args.score:
        traces = [json.loads(s) for s in args.score.read_text().splitlines() if s.strip()]
        if not traces:
            parser.error('empty trace file')
    else:
        traces = []
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            directory = root / 'fixtures'
            make_fixtures(directory)
            for variant, source in [('old', args.baseline), ('new', ROOT)]:
                bin_dir = root / variant
                options = ['--native'] if variant == 'new' and (source / 'build/cops').is_file() else []
                subprocess.run([source.resolve() / 'cops.py', 'link', bin_dir, *options],
                               check=True, stdout=subprocess.DEVNULL)
                env = {**os.environ, 'PATH': str(bin_dir) + os.pathsep + os.defpath, 'LC_ALL': 'C', 'NO_COLOR': '1'}
                traces.extend(replay(t, variant, directory, env) for t in TASKS)
        if args.save:
            with args.save.open('x') as out:
                for trace in traces:
                    print(compact(trace), file=out)
    passed = [score(traces, encoding) for encoding in ('o200k_base', 'cl100k_base')]
    return 0 if all(passed) else 1


if __name__ == '__main__':
    raise SystemExit(main())
