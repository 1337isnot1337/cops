"""Measure first-request tokens and edit context in Git history.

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


def cases(upstream=None):
    if upstream:
        history = git('rev-list', '--topo-order', '--max-count=80', '--parents', upstream)
    else:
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
        if upstream:
            if task:
                yield 'upstream', 18000, task, parent, rev
            continue
        group = 'long' if len(task) >= 180 else 'short'
        yield 'earlier' if index >= 220 else group, 40000, task, parent, rev


def source_blocks(item):
    """Use the declared original lines. A header or outline is never source."""
    lines = item['text'].replace('\r\n', '\n').replace('\r', '\n').split('\n')
    if 'partial' not in item:
        if not lines[-1]:
            lines.pop()
        yield 1, lines
    elif item['partial'] in ('selected lines', 'Python definitions'):
        cursor = 0
        while cursor < len(lines):
            header = re.fullmatch(r'(?:\S+ )?L(\d+)-(\d+)', lines[cursor])
            if not header:
                raise ValueError('unexpected excerpt header')
            start, end = map(int, header.groups())
            cursor += 1
            stop = cursor + end - start + 1
            if start < 1 or end < start or stop > len(lines):
                raise ValueError('invalid excerpt length')
            yield start, lines[cursor:stop]
            cursor = stop
            if cursor < len(lines) and not lines[cursor]:  # Earlier versions padded between spans.
                cursor += 1


def contains(blocks, first, rows):
    return any(first >= start and lines[first - start:first - start + len(rows)] == rows
               for start, lines in blocks)


def windows(parent, rev, upstream=False):
    """Previous text of each zero-context hunk plus two surrounding lines."""
    paths = ('*.py', '*.inc', '*.c', '*.h')
    paths += ('*.js', '*.rs') if upstream else (':!tests', ':!benchmarks', ':!docs')
    diff = git('diff', '--no-ext-diff', '--no-textconv', '--no-renames', '--diff-filter=M',
               '--src-prefix=a/', '--dst-prefix=b/', '-U0', parent, rev, '--', *paths)
    result = defaultdict(list)
    anchor = None
    for block in re.split('(?m)^diff --git ', diff)[1:]:
        header = re.search(r'(?m)^--- a/(.+)$', block)
        if not header:
            continue
        path = header[1]
        if upstream:
            from cops_relevance import implementation
            from cops_source import LANGUAGES
            if not implementation(path, LANGUAGES):
                continue
        lines = git('show', parent + ':' + path).replace('\r\n', '\n').replace('\r', '\n').split('\n')
        if not lines[-1]:
            lines.pop()
        for hunk in re.finditer(r'(?m)^@@ -(\d+)(?:,(\d+))? ', block):
            start, size = int(hunk[1]), int(hunk[2] or 1)
            first = start - int(size > 0)
            if anchor is None:
                anchor = (path, f'{max(1, first - 9)}-{min(len(lines), first + size + 10)}')
            lower = max(0, first - 2)
            rows = lines[lower:first + size + 2]
            if not upstream or any(row.strip() for row in rows):
                result[path].append((lower + 1, rows))
    return result, anchor


def replay(encoders, known=False, upstream=None):
    from checked_task import PROPOSAL, compact_prompt, task_context

    totals = defaultdict(Counter)
    requested = hashlib.sha256()
    shown_windows = hashlib.sha256()
    for group, budget, task, parent, rev in cases(upstream):
        if known and group.startswith('directory_'):
            continue
        expected, anchor = windows(parent, rev, bool(upstream))
        if not expected:
            continue
        if upstream:
            requested.update(rev.encode())
        git('read-tree', parent)
        if known:
            group, budget = 'known', 18000
        paths, files, _ = task_context(task, 10, budget, compact=True, related=not known,
                                       excerpt=[anchor] if known else ())
        prompt = compact_prompt(task, paths, files, guidance=PROPOSAL, clean=True) + '\n'
        shown = {item['path']: item for item in files}
        if known:
            requested.update(json.dumps([rev, anchor, shown[anchor[0]]['text']]).encode())
        hits = 0
        for path, chunks in expected.items():
            blocks = list(source_blocks(shown[path])) if path in shown else []
            for first, rows in chunks:
                if any(row.strip() for row in rows) and contains(blocks, first, rows):
                    hits += 1
                    if upstream:
                        shown_windows.update(json.dumps([rev, path, first, rows]).encode())
        totals[group].update(tasks=1, changed_files=len(expected), bodies=len(shown),
                             changed_files_shown=len(shown.keys() & expected.keys()),
                             hunks=sum(map(len, expected.values())), windows_shown=hits,
                             tasks_with_window=int(hits > 0),
                             **{k: len(enc.encode_ordinary(prompt)) for k, enc in encoders.items()})
    if known:
        return dict(totals, requested_sha256=requested.hexdigest())
    if upstream:
        return dict(totals, tip=upstream, revisions_sha256=requested.hexdigest(),
                    windows_sha256=shown_windows.hexdigest())
    return totals


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runtime', type=Path, default=ROOT)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--known', action='store_true',
                       help='give the first edit range plus ten lines each side to --excerpt')
    modes.add_argument('--upstream', metavar='COMMIT',
                       help='test the last 80 revisions at this full commit ID in the current repository')
    args = parser.parse_args()
    if args.upstream is not None and not re.fullmatch(r'[0-9a-f]{40}(?:[0-9a-f]{24})?', args.upstream):
        parser.error('expected a full commit ID')
    sys.path.insert(0, str(args.runtime.resolve() / 'tools'))
    ranks = tokenizers()
    if not ranks:
        parser.error('install tiktoken and cache its rank data before replay')
    os.chdir(git('rev-parse', '--show-toplevel').rstrip('\n') if args.upstream else ROOT)
    with tempfile.TemporaryDirectory() as tmp:
        os.environ.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1', GIT_NO_LAZY_FETCH='1',
                          GIT_INDEX_FILE=str(Path(tmp).resolve() / 'index'), GIT_OPTIONAL_LOCKS='0')
        print(json.dumps(replay(ranks, args.known, args.upstream), indent=2))
