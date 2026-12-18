"""Find small indexed source excerpts when task words miss the implementation paths."""

from collections import Counter, deque
from heapq import nsmallest
from math import log1p
import re


def implementation(path, languages):
    parts = path.casefold().split('/')
    stem, _, ext = parts[-1].rpartition('.')
    if ext not in languages or stem.startswith('test_') or stem.endswith(('_test', '.min', '.test', '.spec')):
        return False
    return not any(p.startswith('.') or p in {
        'test', 'tests', '__tests__', 'doc', 'docs', 'examples', 'example', 'benchmarks', 'vendor', 'vendored',
        'third_party', 'node_modules', 'dist', 'build',
    } for p in parts)


def related_sources(task, entries, blob_limit):
    """Search only small, complete repositories. Do not hydrate a partial clone."""
    from cops import run
    from cops_review import review_blobs
    from cops_source import LANGUAGES

    ids, blobs = {}, {}

    def sources():
        if run(['git', 'config', '--name-only', '--get-regexp', r'^(extensions\.partialclone|remote\..*\.promisor)$'],
               check=False).returncode != 1:
            return
        for entry in entries():
            meta, _, raw = entry.partition(b'\t')
            if not meta.startswith(b'100') or not meta.endswith(b' 0'):
                continue
            path = raw.decode('utf-8', 'replace')
            if path.isprintable() and '\ufffd' not in path and implementation(path, LANGUAGES):
                ids[path] = meta.split()[1].decode('ascii')
                if len(ids) > 256:
                    return
        total = 0
        for oid, data in review_blobs('.', sorted(set(ids.values())), blob_limit, require_all=True):
            total += len(data)
            if total > 4 * 1024 * 1024:
                return
            blobs[oid] = data
        seen = set()
        for path, oid in ids.items():
            if oid in blobs and oid not in seen:
                yield path, blobs[oid]
                seen.add(oid)

    for path, ranges, window in rank_sources(task, sources()):
        yield path, blobs[ids[path]].decode(), ranges, window


def declaration(lines, start):
    """Approximate top-level boundaries and keep both ends of long definitions."""
    end = min(len(lines), start + 320)
    for i in range(start + 1, end):
        if lines[i].rstrip() == '}':
            end = i + 1
            break
        if lines[i].startswith(('def ', 'async def ', 'class ', 'fn ', 'func ', 'export ', 'function ')):
            end = i
            break
    first = max(1, start - 5)
    if end - start <= 176:
        return {f'{first}-{end}'}
    return {f'{first}-{start + 128}', f'{end - 47}-{end}'}


def rank_sources(task, indexed):
    """Score overlapping windows of indexed source against the task vocabulary."""
    words = re.compile('[a-z]{4,}')
    identifiers = re.compile(r'\b[A-Za-z_]\w*\b')

    def stems(text):
        for word in words.findall(text.lower()):
            yield word.removesuffix('s')[:5]

    counts = Counter(stems(task))
    short = len(counts) < 16
    weights = {t: log1p(n) for t, n in counts.items() if n > 1}
    # Short requests rarely repeat the useful words. In a longer brief,
    # repeated terms are a better signal than incidental examples.
    if len(weights) < 3 or len(counts) < 48:
        common = {'with', 'from', 'when', 'will', 'that', 'this', 'their', 'only',
                  'what', 'your', 'into', 'have', 'test', 'then'}
        weights.update({t: log1p(n) for t, n in counts.items() if len(t) >= 4 and t not in common})
    if len(weights) < 3:
        return []
    filenames = Counter(words.findall(task.lower()))

    def candidates():
        for path, data in indexed:
            if b'\0' in data:
                continue
            try:
                body = data.decode('utf-8').replace('\r\n', '\n').replace('\r', '\n')
            except UnicodeDecodeError:
                continue
            lines = body.removesuffix('\n').split('\n')
            # Slide a 64-line window four lines at a time. A single repeated
            # identifier is weak evidence, however many times it occurs.
            blocks, counts = deque(maxlen=16), Counter()
            best = start = 0
            for i in range(0, len(lines), 4):
                if len(blocks) == blocks.maxlen:
                    counts -= blocks[0]
                block = Counter(t for t in stems('\n'.join(lines[i:i + 4])) if t in weights)
                blocks.append(block)
                counts.update(block)
                if len(counts) >= 3:
                    score = sum(weights[t] * log1p(n) for t, n in counts.items())
                    if score > best:
                        best, start = score, max(0, i + 4 - 64)
            stem = path.rsplit('/', 1)[-1].rsplit('.', 1)[0].lower()
            score = best + 2 * log1p(filenames[stem])
            if best and score >= (6 if short else 10):
                yield -score, path, max(0, start - 16), lines, len(body)

    # Follow multiword identifiers across the shortlist, for instance a
    # declaration and a definition far away from a matching call site.
    ranked = nsmallest(1 if short else 4, candidates())
    names = {}
    for _, path, start, lines, size in ranked:
        snippet = lines if size <= 6000 else lines[start:start + 128]
        names[path] = {name for name in identifiers.findall('\n'.join(snippet))
                       if len(weights.keys() & set(stems(name))) >= 2}
    result = []
    decl = re.compile(r'^(?=\w).{0,100}?\b([A-Za-z_]\w*)\s*\(')
    for _, path, start, lines, size in ranked[:3]:
        spans = set()
        window = f'{start + 1}-{min(len(lines), start + 80)}'
        if size > 6000 and len(lines) > 128:
            shared = set().union(*(v for p, v in names.items() if p != path))
            focus = {i: m[1] for i, line in enumerate(lines) if (m := decl.match(line))
                     and (start <= i < start + 128 or m[1] in shared)
                     and len(weights.keys() & set(stems(m[1]))) >= 2}
            if focus:
                best = max(focus, key=lambda i: (focus[i] in shared, len(weights.keys() & set(stems(focus[i]))), i))
                spans = declaration(lines, best)
                if not start <= best < start + 128:
                    # Retain evidence from the match even if a cross-file
                    # identifier led to a distant definition.
                    near = max(range(start, min(len(lines), start + 80)),
                               key=lambda i: (len(weights.keys() & set(stems(lines[i]))), i))
                    spans.add(f'{max(1, near - 7)}-{min(len(lines), near + 8)}')
                first = next(i for i in focus if focus[i] == focus[best])
                if first < best - 12:
                    spans.add(f'{max(1, first - 5)}-{first + 6}')
            else:
                spans = {f'{start + 1}-{min(len(lines), start + 128)}'}
        result.append((path, spans, window))
    return result
