"""Measure first-request tokens and edit context in the public COPS history.

Run from a full clone. Each request sees its parent index, never the patch.
Use --runtime with a trusted export to measure an earlier selector.
"""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from workflow_tokens import ROOT, tokenizers


START = '422e3131ffa3bb7c7114600e4e2bc829cd3e91ce'
COUNT = ('c7257a2a1f12c52906614543d7f112c5605efb40', 'a3ee7710578c836fea96f6ffcaf33d4baa054270')


def git(*args):
    return subprocess.check_output(['git', *args], timeout=60).decode('utf-8')


def cases():
    task = (ROOT / 'benchmarks/directory_totals/brief.txt').read_text(encoding='utf-8').strip()
    for budget in (18000, 40000):
        yield f'directory_{budget}', budget, task, *COUNT
    history = git('rev-list', '--first-parent', '--parents', START)
    for index, row in enumerate(history.splitlines()):
        if len(row.split()) != 2:
            continue
        rev, parent = row.split()
        task = re.split(r'(?im)^(?:co-authored-by|signed-off-by|reviewed-by):',
                        git('show', '-s', '--format=%B', rev))[0].strip()
        group = 'long' if len(task) >= 180 else 'short'
        yield 'earlier' if index >= 220 else group, 40000, task, parent, rev


def windows(parent, rev):
    """Previous text of each zero-context hunk plus two surrounding lines."""
    diff = git('diff', '--no-ext-diff', '--no-textconv', '--no-renames', '--diff-filter=M',
               '--src-prefix=a/', '--dst-prefix=b/', '-U0', parent, rev,
               '--', '*.py', '*.inc', '*.c', '*.h', ':!tests', ':!benchmarks', ':!docs')
    result = defaultdict(list)
    anchor = None
    for block in re.split('(?m)^diff --git ', diff)[1:]:
        header = re.search(r'(?m)^--- a/(.+)$', block)
        if not header:
            continue
        path = header[1]
        lines = git('show', parent + ':' + path).splitlines()
        for hunk in re.finditer(r'(?m)^@@ -(\d+)(?:,(\d+))? ', block):
            start, size = int(hunk[1]), int(hunk[2] or 1)
            first = start - int(size > 0)
            if anchor is None:
                anchor = (path, f'{max(1, first - 9)}-{min(len(lines), first + size + 10)}')
            result[path].append('\n'.join(lines[max(0, first - 2):first + size + 2]))
    return result, anchor


def replay(encoders, known=False):
    from checked_task import PROPOSAL, compact_prompt, task_context

    totals = defaultdict(Counter)
    requested = hashlib.sha256()
    for group, budget, task, parent, rev in cases():
        if known and group.startswith('directory_'):
            continue
        expected, anchor = windows(parent, rev)
        if not expected:
            continue
        git('read-tree', parent)
        if known:
            group, budget = 'known', 18000
        paths, files, _ = task_context(task, 10, budget, compact=True, related=not known,
                                       excerpt=[anchor] if known else ())
        prompt = compact_prompt(task, paths, files, guidance=PROPOSAL, clean=True) + '\n'
        shown = {item['path']: item['text'] for item in files}
        if known:
            requested.update(json.dumps([rev, anchor, shown[anchor[0]]]).encode())
        hits = sum(bool(w.strip()) and w in shown.get(path, '')
                   for path, chunks in expected.items() for w in chunks)
        totals[group].update(tasks=1, changed_files=len(expected), bodies=len(shown),
                             changed_files_shown=len(shown.keys() & expected.keys()),
                             hunks=sum(map(len, expected.values())), windows_shown=hits,
                             tasks_with_window=int(hits > 0),
                             **{k: len(enc.encode_ordinary(prompt)) for k, enc in encoders.items()})
    if known:
        return dict(totals, requested_sha256=requested.hexdigest())
    return totals


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runtime', type=Path, default=ROOT)
    parser.add_argument('--known', action='store_true',
                        help='give the first edit range plus ten lines each side to --excerpt')
    args = parser.parse_args()
    sys.path.insert(0, str(args.runtime.resolve() / 'tools'))
    ranks = tokenizers()
    if not ranks:
        parser.error('install tiktoken and cache its rank data before replay')
    os.chdir(ROOT)
    with tempfile.TemporaryDirectory() as tmp:
        os.environ.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1',
                          GIT_INDEX_FILE=str(Path(tmp).resolve() / 'index'), GIT_OPTIONAL_LOCKS='0')
        print(json.dumps(replay(ranks, args.known), indent=2))
