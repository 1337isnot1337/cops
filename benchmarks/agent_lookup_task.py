"""Reconstruct read-only maintenance questions for agents.py from public source and a generated log."""
import ast
import gzip
import json
from pathlib import Path
import random
import subprocess


REV = 'ed79a2c1c856d3e72dc494f63eff919c1c777c30'
TASKS = ('log', 'scope', 'audit')


def source(module):
    return subprocess.check_output(['git', '--no-replace-objects', 'show', f'{REV}:src/cops_{module}.py'],
                                   cwd=Path(__file__).resolve().parents[1], timeout=20)


def case(task, seed):
    rng = random.Random(seed)
    if task == 'log':
        terms = ['ERROR', 'timeout', 'retry', 'cancelled', 'reconnected', 'FATAL']
        events = ['ERROR timeout', 'retry after timeout', 'cancelled', 'reconnected', 'retry retry']
        log = [f'{n:05d} sync started' for n in range(1, 12001)]
        for n in rng.sample(range(len(log)), rng.randint(250, 350)):
            log[n] = f'{n + 1:05d} node-{rng.randrange(100)} {rng.choice(events)}'
        files = {'sync.log.gz': gzip.compress(('\n'.join(log) + '\n').encode(), mtime=0)}
        prompt = ('Prepare a support handoff from sync.log.gz. Count the lines containing each of '
                  + ', '.join(terms) + '. For each term report [line count, last line number, node] '
                  'using the node label on that last matching line. Use null for both missing fields if absent.')
        answer = {}
        for term in terms:
            rows = [(i, line.split()[1]) for i, line in enumerate(log, 1) if term in line]
            answer[term] = [len(rows), *(rows[-1] if rows else (None, None))]
    elif task == 'scope':
        files = {'review.py': source('review'), 'lookup.py': source('lookup')}
        targets = {'review.py': ('review', 'check_untracked'), 'lookup.py': ('read_windows', 'windows')}
        words = rng.sample(['return', 'limit', 'continue', 'append', 'raise', 'errors'], 3)
        prompt = ('Check which lines we need to review in review.py (review, check_untracked) and '
                  'lookup.py (read_windows, windows). For each of the four function names report the '
                  'sorted list of all line numbers within its definition containing any of '
                  + ', '.join(words) + '. Include nested code, variable names, strings and comments. '
                  'Use each line once and [] for no hits.')
        answer = {}
        for path, names in targets.items():
            text = files[path].decode()
            lines = text.splitlines()
            for node in ast.parse(text).body:
                if isinstance(node, ast.FunctionDef) and node.name in names:
                    answer[node.name] = [n for n in range(node.lineno, node.end_lineno + 1)
                                         if any(word in lines[n - 1] for word in words)]
        assert len(answer) == 4
    elif task == 'audit':
        files = {'tables.py': source('tables'), 'reads.py': source('reads'), 'lookup.py': source('lookup')}
        terms = rng.sample(['open_input', 'gzip_input', 'readline', 'seek_tail', 'line_prefix', 'decode',
                            'skip_line_blocks', 'splitlines', 'read_bytes', 'read_text'], 6)
        prompt = ('Audit input handling in tables.py, reads.py, lookup.py in that order. '
                  'For each of ' + ', '.join(terms) + ', report [total matching lines, first filename, '
                  'first line number] across the three files. Use null for both missing fields if absent.')
        answer = {}
        for term in terms:
            rows = [(path, i) for path, data in files.items()
                    for i, line in enumerate(data.decode().splitlines(), 1) if term in line]
            answer[term] = [len(rows), *(rows[0] if rows else (None, None))]
    else:
        raise ValueError(task)
    prompt += (' Use case-sensitive literal substrings and 1-based physical lines. '
               'Batch reads where possible. Leave files unchanged. Return one JSON object only.')
    return prompt, files, answer


def build(task, directory, seed):
    prompt, files, _ = case(task, seed)
    for name, data in files.items():
        (Path(directory) / name).write_bytes(data)
    return prompt


def grade(task, directory, final, *, seed):
    _, files, answer = case(task, seed)
    root = Path(directory)
    if (set(files) != {p.name for p in root.iterdir()} or
            any((root / p).is_symlink() or not (root / p).is_file() or (root / p).read_bytes() != data
                for p, data in files.items())):
        return False, 'workspace changed'

    def unique(items):
        if len(dict(items)) != len(items):
            raise ValueError('duplicate key')
        return dict(items)

    try:
        received = json.loads(final, object_pairs_hook=unique)
    except (ValueError, TypeError, RecursionError):
        return False, 'expected a JSON object'
    if json.dumps(received, sort_keys=True) != json.dumps(answer, sort_keys=True):
        return False, 'wrong records'
    return True, 'correct'
