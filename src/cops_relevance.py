"""Find small indexed source excerpts when task words miss the implementation paths."""

from collections import Counter, deque
from heapq import nsmallest
from math import log, log1p
import re

MIB = 1024 * 1024


def implementation(path, languages):
    parts = path.casefold().split('/')
    stem, _, ext = parts[-1].rpartition('.')
    if ext not in languages or stem.startswith('test_') or stem.endswith(('_test', '.min', '.test', '.spec')):
        return False
    return not any(p.startswith('.') or p in {
        'test', 'tests', '__tests__', 'doc', 'docs', 'examples', 'example', 'benchmarks', 'vendor', 'vendored',
        'third_party', 'node_modules', 'dist', 'build',
    } for p in parts)


def task_phrase(task):
    """Only treat a single inline, multiword quote as a literal search."""
    if task.count('`') == 2:
        phrase = task.split('`')[1]
        if 6 <= len(phrase) <= 160 and phrase.isprintable() and re.search(r'\w.* .*\w', phrase):
            return phrase


def task_symbol(task):
    """In longer requests, require an explicitly quoted code identifier."""
    code = task.split('`')[1] if task.count('`') == 2 else task.strip()
    name = code.removesuffix('()').replace('::', '.')
    # Lowercase dotted names normally refer to modules. Leave them to
    # path matching unless the request uses an explicit scope operator.
    if ('.' in name and (name.lstrip('_')[:1].isupper() or '::' in code)
            and all(part.isidentifier() for part in name.split('.'))):
        return name

    def distinctive(name):
        return '_' in name or re.search('[a-z][A-Z]', name)

    long_request = len(task.split()) > 16
    if long_request and '`' not in task:
        return None
    names = {m[0] for m in re.finditer(r'\b[A-Za-z_]\w{2,}\b', task)
             if distinctive(m[0]) or task.startswith('(', m.end())
             or (m.start() and task[m.start() - 1] == '`' and task.startswith('`', m.end()))}
    if len(names) != 1:
        return None
    name = names.pop()
    if long_request and not (distinctive(name) and (f'`{name}`' in task or f'`{name}()`' in task)):
        return None
    return name


def named_spans(path, body, symbol):
    """Use the same parsers as source reads, but only on the indexed bytes."""
    from cops_source import language
    lang = language(path)
    leaf = symbol.rsplit('.', 1)[-1]
    if lang == 'python':
        from cops_brief import python_definitions
        from cops_symbol import decorator_start
        if re.search(r'\b(?:def|class)\s+' + re.escape(leaf) + r'\b', body):
            lines = body.split('\n')
            for name, node in python_definitions(body):
                if symbol in (name, node.name):
                    yield decorator_start(node, lines, body), node.end_lineno, symbol
    elif lang:
        c_family = lang in ('c', 'cpp', 'header')
        if c_family:
            # A simple call or prototype ending in ';' cannot define a body.
            # Leave comments, nested declarators and other syntax to the parser.
            simple = r'[ \t]*\([\w \t,.*&<>+\-]*\)[ \t]*;'
            if not re.search(r'\b' + re.escape(leaf) + r'\b(?!' + simple + ')', body):
                return
        from cops_trees import tree_symbols
        for node in tree_symbols(lang, body.encode(), needle=leaf.encode(), allow_body_errors=c_family):
            if symbol in (node['name'], node['name'].rsplit('.', 1)[-1]) and not node.get('incomplete'):
                start, end = node['start'], node['end']
                yield start, end, f'{start}-{end}'


class AmbiguousSource(Exception):
    """Several indexed locations match. Do not guess by keyword ranking."""


def phrase_source(phrase, sources, limit):
    """Count matching lines, including repeated messages in the same file."""
    from cops_brief import source_lines
    quoted, other, match = [], [], None
    single, double = f"'{phrase}'", f'"{phrase}"'
    for path, data in sources:
        if b'\0' in data:
            continue
        try:
            body = data.decode()
        except UnicodeDecodeError:
            continue
        lines = source_lines(body)
        for n, line in enumerate(lines, 1):
            if phrase not in line:
                continue
            # Whole quoted messages precede fragments, but either can
            # make the result ambiguous. Keep only enough to mark overflow.
            locations = quoted if single in line or double in line else other
            if len(locations) <= limit:
                locations.append(f'{path}:{n}')
            if len(quoted) > limit:
                raise AmbiguousSource(*quoted)
            if match is None:
                match = path, body, {f'{max(1, n - 6)}-{min(len(lines), n + 6)}'}, str(n)
    if len(quoted) + len(other) > 1:
        raise AmbiguousSource(*quoted, *other)
    return match


def symbol_source(symbol, sources, limit):
    """Prefer one parsed definition, otherwise a single exact location."""
    leaf = symbol.rsplit('.', 1)[-1]
    word = re.compile(r'\b' + re.escape(leaf) + r'\b')
    needle = leaf.encode()
    literal = definition = None
    locations = []
    hits = 0
    for path, data in sources:
        if needle not in data or b'\0' in data:
            continue
        try:
            body = data.decode().replace('\r\n', '\n').replace('\r', '\n')
        except UnicodeDecodeError:
            continue
        match = word.search(body)
        if not match:
            continue
        hits += 1
        if symbol == leaf and hits == 1 and not word.search(body, match.end()):
            line = body.count('\n', 0, match.start()) + 1
            end = body.count('\n') + int(not body.endswith('\n'))
            window = f'{max(1, line - 8)}-{min(end, line + 23)}'
            literal = path, body, {window}, window
        try:
            for start, end, term in named_spans(path, body, symbol):
                locations.append(f'{path}:{start}-{end}')
                if len(locations) > limit:
                    raise AmbiguousSource(*locations)
                definition = path, body, {term}, f'{start}-{min(start + 31, end)}'
        except (SyntaxError, ValueError, RecursionError, OverflowError):
            continue  # Missing optional grammar or invalid source.
    if len(locations) > 1:
        raise AmbiguousSource(*locations)
    return definition or (literal if hits == 1 else None)


def related_sources(task, entries, blob_limit, limit, symbol, phrase):
    """Bound indexed reads. Never hydrate a partial clone."""
    from cops import run
    from cops_review import blob_sizes, read_blobs
    from cops_source import LANGUAGES, MAX_BYTES

    if run(['git', 'config', '--name-only', '--get-regexp', r'^(extensions\.partialclone|remote\..*\.promisor)$'],
           check=False).returncode != 1:
        return
    needle = (symbol.rsplit('.', 1)[-1] if symbol else phrase or '').encode()
    ids, blobs = {}, {}
    for entry in entries():
        meta, _, raw = entry.partition(b'\t')
        if not meta.startswith(b'100') or not meta.endswith(b' 0'):
            continue
        path = raw.decode('utf-8', 'replace')
        if path.isprintable() and '\ufffd' not in path and implementation(path, LANGUAGES):
            ids[path] = meta.split()[1].decode('ascii')
            if len(ids) > (16384 if needle else 256):
                return
    # Charge copies against the limit even though Git reads each blob once.
    copies = Counter(ids.values())
    # A literal search never parses the file. Use the source reader's
    # larger size limit so a big sibling cannot hide a duplicate.
    sizes = blob_sizes('.', sorted(copies), MAX_BYTES if phrase else blob_limit, require_all=True)
    total = sum(copies[oid] * size for oid, size in sizes.items())
    if total > (128 if needle else 4) * MIB:
        return
    rank = not phrase and len(ids) <= 256 and total <= 4 * MIB
    matched = 0
    for oid, data in read_blobs('.', sizes, 4 * MIB):
        if needle and needle in data:
            matched += copies[oid] * len(data)
            if matched > 16 * MIB:
                return
        elif not rank:
            # Only the small-index word ranker needs nonmatching source.
            continue
        blobs[oid] = data

    def sources():
        return ((path, blobs[oid]) for path, oid in ids.items() if oid in blobs)

    if phrase:
        if match := phrase_source(phrase, sources(), limit):
            yield match
        return
    if symbol and (match := symbol_source(symbol, sources(), limit)):
        yield match
        return
    if rank and not (symbol and '.' in symbol):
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
    short = len(task.split()) <= 16
    words = re.compile('[a-z]{3,}' if short else '[a-z]{4,}')
    identifiers = re.compile(r'\b[A-Za-z_]\w*\b')
    common = {'the', 'and', 'for', 'but', 'you', 'let', 'use', 'all', 'new', 'add', 'with', 'from',
              'when', 'will', 'that', 'this', 'their', 'only', 'what', 'your', 'into', 'have', 'test', 'then'}

    def stems(text):
        for word in words.findall(text.lower()):
            if not short or word not in common:
                yield word.removesuffix('s')[:5]

    query = Counter(stems(task))
    if len(query) < 2:
        return []

    def decoded(data):
        return data.decode().replace('\r\n', '\n').replace('\r', '\n')

    def vocabulary(text):
        # Lowercasing a large Unicode file and collecting every match at once
        # can cost several times its size. Split only between whole lines.
        distinct = set()
        start = 0
        while start < len(text):
            end = text.find('\n', start + 32768) + 1 or len(text)
            distinct.update(words.findall(text[start:end].lower()))
            start = end
        return distinct

    files, frequency, seen, wanted = [], Counter(), set(), {}
    file_count = 0
    for path, data in indexed:
        if b'\0' in data or (not short and data in seen):
            continue
        stem = path.rsplit('/', 1)[-1].rsplit('.', 1)[0].lower()
        if not short:
            # Long briefs use task frequencies alone. Decode only when scoring.
            seen.add(data)
            files.append((path, stem, data))
            continue
        try:
            tokens = vocabulary(stem + '\n' + decoded(data))
        except UnicodeDecodeError:
            continue
        file_count += 1
        # Stem each distinct word once. Later passes only look up the few
        # spellings that match the task.
        found = set()
        for word in tokens:
            term = word.removesuffix('s')[:5]
            if term in query and word not in common:
                wanted[word] = term
                found.add(term)
        frequency.update(found)
        if len(found) >= 2:
            files.append((path, stem, data))

    if short:
        # A one-line request rarely repeats a key word. Favor distinctive
        # terms in this index, including in the filename.
        weights = {w: max(0.5, log((file_count + 1) / (n + 0.5))) for w, n in frequency.items()}
        width, step, threshold = 32, 16, min(5, file_count + 1)
    else:
        # Repetition in a longer brief distinguishes the change from examples.
        weights = {t: log1p(n) for t, n in query.items() if n > 1}
        if len(weights) < 3 or len(query) < 48:
            weights.update({t: log1p(n) for t, n in query.items() if len(t) >= 4 and t not in common})
        filenames = Counter(words.findall(task.lower()))
        width, step, threshold = 64, 4, 10

    def candidates():
        for path, stem, data in files:
            try:
                body = decoded(data)
            except UnicodeDecodeError:
                continue
            lines = body.removesuffix('\n').split('\n')
            name = set(stems(stem)) & weights.keys() if short else set()
            bonus = sum(weights[t] for t in sorted(name)) if short else 2 * log1p(filenames[stem])
            blocks, counts = deque(maxlen=width // step), Counter()
            best = start = 0
            for i in range(0, len(lines), step):
                if len(blocks) == blocks.maxlen and blocks[0]:
                    counts -= blocks[0]
                tokens = words.findall('\n'.join(lines[i:i + step]).lower())
                if short:
                    matches = [wanted[word] for word in tokens if word in wanted]
                else:
                    matches = [term for word in tokens if (term := word.removesuffix('s')[:5]) in weights]
                if not matches:
                    # Without new evidence, the previous window scored at least as high.
                    blocks.append(None)
                    continue
                block = Counter(matches)
                blocks.append(block)
                counts.update(block)
                if len(counts.keys() | name) < 2 if short else len(counts) < 3:
                    continue
                # Saturate short-query evidence so repeated boilerplate cannot
                # outweigh a pair of distinctive terms in another file.
                score = bonus + sum(weights[t] * (2 * n / (n + 1) if short else log1p(n))
                                    for t, n in counts.items())
                if score > best:
                    best, start = score, max(0, i + step - width)
            if best >= threshold:
                yield -best, path, max(0, start - width // 4), lines, len(body)

    if short:
        match = min(candidates(), default=None)
        if not match:
            return []
        _, path, start, lines, _ = match
        section = f'{start + 1}-{min(len(lines), start + 48)}'
        return [(path, {section} if len(lines) > 48 else set(), section)]

    # Follow multiword identifiers across the shortlist, for instance a
    # declaration and a definition far away from a matching call site.
    ranked = nsmallest(4, candidates())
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
                spans = {window}
        result.append((path, spans, window))
    return result
