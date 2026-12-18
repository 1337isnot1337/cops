"""Count lines and get the first numbered example for each literal in COPS v0.14.2.

Run on Linux with a full Git checkout, Bash and rg. Search the first four distinct
top-level function names in each Python module that has any. These are substring
matches, including comments and longer names. The raw rg union leaves the reader
to count each term. Charge only command text, stdout and stderr.
"""
import argparse
import ast
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile

from command_previews import run
from scoped_queries import REV
from workflow_tokens import ENCODINGS, ROOT, measure, tokenizers


def git(*args):
    return subprocess.check_output(['git', *args], cwd=ROOT, timeout=15).decode()


def cases(root):
    (root / 'src').mkdir()
    for path in git('ls-tree', '--name-only', REV, 'src/').splitlines():
        if not path.endswith('.py'):
            continue
        data = git('show', f'{REV}:{path}')
        terms = list(dict.fromkeys(node.name for node in ast.parse(data).body
                                   if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))))[:4]
        if terms:
            (root / path).write_text(data, encoding='utf-8')
            yield path, terms, data.splitlines()


def comparisons(path, terms, lines):
    matches = {term: [i for i, line in enumerate(lines, 1) if term in line] for term in terms}

    def row(i):
        return f'{i}:{lines[i - 1]}\n'

    def loop(body):
        if len(terms) == 1:
            return body.replace('$q', terms[0])
        return f"for q in {' '.join(terms)};do {body};done"

    counts = ' '.join(f'{term}={len(ids)}' for term, ids in matches.items())
    first = sorted({ids[0] for ids in matches.values()})
    yield 'hits', f"54 {','.join(terms)} {path}", counts + '\n' + ''.join(map(row, first))

    bare = ' '.join(str(len(ids)) for ids in matches.values()) + '\n'
    yield 'bare', f"54 -b {','.join(terms)} {path}", bare + ''.join(map(row, first))

    numbered = []
    for ids in matches.values():
        numbered.append(f'{len(ids)} matches\n' if len(ids) > 1 else '1 match\n')
        numbered.append(row(ids[0]))
        if len(ids) > 1:
            numbered.append('+ -s 1\n')
    yield 'match', loop(f'10 -cn1 $q {path}'), ''.join(numbered)

    paired = ''.join(f'{len(ids)}\n' + row(ids[0]) for ids in matches.values())
    yield 'rg_pair', f'f={path};' + loop('rg -c $q $f;rg -nm1 $q $f'), paired
    union = sorted(set().union(*matches.values()))
    yield 'rg', f"rg -n {shlex.quote('|'.join(terms))} {path}", ''.join(map(row, union))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='validate answers without tiktoken')
    check = parser.parse_args().check
    encoders = {} if check else tokenizers()
    if not check and set(encoders) != set(ENCODINGS):
        parser.error('cache both tiktoken encodings or pass --check')
    os.environ.update(GIT_NO_LAZY_FETCH='1', GIT_NO_REPLACE_OBJECTS='1', PYTHONUTF8='1',
                      PYTHONDONTWRITEBYTECODE='1', LC_ALL='C', RIPGREP_CONFIG_PATH=os.devnull)
    records, report = {}, {}
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        (root / '10').symlink_to(ROOT / 'cops.py')
        (root / 'python3').symlink_to(sys.executable)
        os.environ['PATH'] = temp + os.pathsep + os.environ['PATH']
        for path, terms, lines in cases(root):
            group = report[path] = dict(terms=terms)
            for method, command, expected in comparisons(path, terms, lines):
                cost, reply = run(command, encoders, expected, cwd=root)
                records.setdefault(method, []).append(dict(command=command, stdout=reply, stderr=''))
                group[method] = {unit: cost[unit]['total'] for unit in ('utf8_bytes', *encoders)}
    if len(report) != 24 or sum(len(case['terms']) for case in report.values()) != 88:
        raise ValueError('expected 88 terms across 24 v0.14.2 modules')
    totals = {method: measure(steps, encoders) for method, steps in records.items()}
    # Regression budgets for this corpus. The first run saved 26% and 18% respectively.
    for unit in encoders:
        if totals['bare'][unit]['total'] * 100 > totals['hits'][unit]['total'] * 95:
            raise ValueError(f'{unit}: removing count labels saved less than 5%')
        for baseline, minimum in [('match', 20), ('rg_pair', 10)]:
            if totals['hits'][unit]['total'] * 100 > totals[baseline][unit]['total'] * (100 - minimum):
                raise ValueError(f'{unit}: saved less than {minimum}% against {baseline}')
    print(json.dumps(dict(revision=REV, totals=totals, cases=report), indent=2))


if __name__ == '__main__':
    main()
