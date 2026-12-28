#!/usr/bin/env -S python3 -S
"""Read named Python definitions and start local source lookups with standard-library imports."""

import os
import sys

TEXT_BUDGET = 4800
PREVIEW_CHARS = 6000


def git_option(p):
    p.add_argument('-G', '--git', action='store_true',
                   help='read explicit files, including REV:FILE and :FILE (Git index)')


def is_git_path(path):
    # A Windows drive prefix can contain a colon even on a local file.
    return ':' in os.path.splitdrive(path)[1]


def add_symbol(commands):
    from cops import output_flags
    p = commands.add_parser('symbol', description='read Python function, method or class bodies by name')
    p.add_argument('names', metavar='NAME[,NAME...]')
    p.add_argument('files', nargs='+', metavar='FILE')
    git_option(p)
    output_flags(p)
    p.set_defaults(handler=symbol)


def decorator_start(node, lines, text):
    first = node.decorator_list[0].lineno if node.decorator_list else node.lineno
    if not node.decorator_list or lines[first - 1].lstrip().startswith('@'):
        return first

    # The AST drops the opening parenthesis in a multiline @(expression).
    import io
    import tokenize
    start = None
    statement = True
    for tok in tokenize.generate_tokens(io.StringIO(text).readline):
        if tok.type in (tokenize.COMMENT, tokenize.NL, tokenize.INDENT, tokenize.DEDENT):
            continue
        if statement:
            start = tok.start[0] if tok.string == '@' else None
        if start and tok.end[0] >= first:
            return start
        statement = tok.type == tokenize.NEWLINE
    return first


def definition_nodes(tree):
    import ast
    named = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
    # Work with statement lists. No need to visit expressions or allocate
    # a separate stack entry for each assignment, return or call.
    stack = [(tree.body, '')]
    while stack:
        nodes, parent = stack.pop()
        for node in nodes:
            cls = type(node)
            if cls in named:
                name = parent + '.' + node.name if parent else node.name
                yield name, node
                stack.append((node.body, name))
            elif 'body' in cls._fields:
                stack.append((node.body, parent))
                if 'orelse' in cls._fields:
                    stack.append((node.orelse, parent))
                    if 'handlers' in cls._fields:
                        stack.append((node.finalbody, parent))
                        stack.append((node.handlers, parent))
            elif 'cases' in cls._fields:
                stack.append((node.cases, parent))


def python_text(data, path=None):
    """Keep tokenize's diagnostics and cookies, avoiding it for ordinary UTF-8."""
    first = data.find(b'\n')
    second = data.find(b'\n', first + 1) if first >= 0 else -1
    end = second if second >= 0 else None
    if (not data.startswith(b'\xef\xbb\xbf') and data.find(b'\0', 0, end) < 0
            and data.find(b'coding:', 0, end) < 0
            and data.find(b'coding=', 0, end) < 0):
        try:
            return data.decode().replace('\r\n', '\n').replace('\r', '\n')
        except UnicodeError:
            pass
    import io
    import tokenize
    raw = io.BytesIO(data)
    if path is not None:
        # Match tokenize.open's path-aware encoding errors for symbol reads.
        raw.name = path
    encoding, _ = tokenize.detect_encoding(raw.readline)
    if path is not None:
        raw.seek(0)
        with io.TextIOWrapper(raw, encoding) as source:
            return source.read()
    return data.decode(encoding).replace('\r\n', '\n').replace('\r', '\n')


def module_assignments(tree):
    """Yield simple module assignments without changing a shared syntax tree."""
    import ast
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            target = node.target
        else:
            continue
        if isinstance(target, ast.Name):
            yield target.id, node


def module_bindings(tree, offset=0):
    """Keep the location, never the value AST."""
    for name, node in module_assignments(tree):
        node.value = None
        yield name, offset + node.lineno, offset + node.end_lineno, node


def section_spans(path, lines, keep, bindings=False, keep_decorators=False):
    """Bound the live AST on large modules, keeping only declaration headers.

    A possible boundary can be inside a string or a continuation. Each
    section must parse independently, otherwise retry the original text.
    """
    import ast
    import cops_index
    boundary = ('def ', 'async def ', 'class ', '@')
    method = tuple('    ' + key for key in boundary)
    start, records, owner = 0, [], None
    oversized = False
    while start < len(lines):
        stop = start + 128
        while stop < len(lines):
            if lines[stop].startswith(boundary) and not lines[stop - 1].startswith('@'):
                break
            if (stop >= start + 256 and lines[stop].startswith(method)
                    and not lines[stop - 1].startswith('    @')):
                break
            stop += 1
        if stop >= len(lines) and not start:
            return None
        section = lines[start:stop]
        offset = start
        if owner is not None:
            # Preserve indentation without editing string literals. Extend
            # the real class's range and omit this synthetic declaration.
            section.insert(0, 'class _:')
            offset -= 1
        source = '\n'.join(section)
        tree = ast.parse(source, filename=path)
        wrapper = None
        if owner is not None:
            wrapper = tree.body[0]
            name, first, _, original = records[owner]
            records[owner] = (name, first, offset + wrapper.end_lineno, original)
            wrapper.name = name
        # Continue only immediately inside an ordinary top-level class.
        if stop < len(lines) and lines[stop].startswith(method):
            if not tree.body or not isinstance(tree.body[-1], ast.ClassDef):
                return None
            last = tree.body[-1]
            if last.body[0].col_offset != 4 or not section[last.body[0].lineno - 1].startswith('    '):
                return None
        else:
            last, owner = None, None
        previous = len(records)
        if bindings:
            records.extend(module_bindings(tree, offset))
        for name, node in definition_nodes(tree):
            if node is wrapper:
                continue
            if node is last:
                owner = len(records)
            first = decorator_start(node, section, source)
            records.append((name, offset + first, offset + node.end_lineno, node))
        if keep and not oversized and cops_index.oversize(records):
            # There is no room for a complete set of headers. Keep the
            # requested signatures and the locations of every declaration.
            oversized = True
            previous = 0
        for i in range(previous, len(records)):
            name, first, end, node = records[i]
            if bindings and isinstance(node, (ast.Assign, ast.AnnAssign)):
                continue
            if oversized and not keep(name):
                records[i] = (name, first, end, None)
            else:
                node.body.clear()
                if not keep_decorators:
                    node.decorator_list.clear()
        start = stop
    return records


def python_spans(path, lines, text, slot, *, keep=None, bindings=False, keep_decorators=False):
    import ast
    if len(text) >= 65536 and len(lines) > 128:
        import warnings
        # Report any diagnostics once, against the complete source.
        with warnings.catch_warnings(record=True) as probe:
            try:
                records = section_spans(path, lines, keep if slot else None, bindings, keep_decorators)
                if records is not None and not probe:
                    return records, slot
                del records
            except (SyntaxError, ValueError, RecursionError):
                pass
    if slot:
        # A hit must not hide a SyntaxWarning normally printed by the parser.
        import warnings
        try:
            with warnings.catch_warnings(record=True) as emitted:
                tree = ast.parse(text, filename=path)
        finally:
            if emitted:
                slot = None
                for warning in emitted:
                    warnings.showwarning(warning.message, warning.category, warning.filename,
                                         warning.lineno, warning.file, warning.line)
    else:
        tree = ast.parse(text, filename=path)
    records = [(name, decorator_start(node, lines, text), node.end_lineno, node)
               for name, node in definition_nodes(tree)]
    if bindings:
        records.extend(module_bindings(tree))
    return records, slot


def signature_hints(records, lines, requested):
    """Give the declarations just requested first pick of the remaining space."""
    import cops_index
    from cops_source import python_symbols
    order = sorted(range(len(records)), key=lambda i: records[i][0] not in requested)
    items = python_symbols((records[i] for i in order), None, '', simple=True)
    for index, item in zip(order, items):
        yield index, cops_index.header_span(item, lines, True)


def definitions(path, names, batch=None, git=None, mismatched_lines=None, previews=None):
    import cops_index
    if git and is_git_path(path):
        try:
            data = git(path)
        except ValueError as exc:
            raise ValueError(f'{path}: {exc}') from None
    else:
        if not os.path.isfile(path):
            raise OSError(f'{path}: expected a regular file')
        with open(path, 'rb') as stream:
            data = stream.read()
    text = python_text(data, path)
    lines = text.split('\n')
    # Python counts a bare CR as a newline. sed and 114 count only LF bytes.
    if mismatched_lines is not None and b'\r' in data and len(lines) != data.count(b'\n') + 1:
        mismatched_lines.add(path)
    matches = []
    slot = cops_index.location(data, batch=batch)
    records = cops_index.read(slot, len(lines)) if slot else None
    single = next(iter(names)) if len(names) == 1 else None
    if records is None and slot and slot[2] and single:
        records = cops_index.read(cops_index.symbol_location(slot, single), len(lines))
        if records is not None:
            previews = None  # The per-name cache omits other declarations.
    if records is None and slot and len(data) >= cops_index.COMPACT_MIN:
        records = cops_index.read(slot, len(lines), compact=data)
    fresh = records is None
    if fresh:
        records, slot = python_spans(path, lines, text, slot, keep=lambda _: False)
    for parent, start, end, _ in records:
        if parent in names or parent.rsplit('.', 1)[-1] in names:
            source = '\n'.join(lines[start - 1:end])
            matches.append(dict(path=path, name=parent, start=start, end=end, source=source))
            if previews is not None and len(source) > 1000 and source.lstrip().startswith('class'):
                # Reuse the complete index. The range also distinguishes repeated class names.
                previews[path, start] = sorted(
                    (a, b, name.rsplit('.', 1)[-1]) for name, a, b, _ in records
                    if start < a <= end and name.rpartition('.')[0] == parent)
    if fresh and slot:
        rows = ((name, start, end, '') for name, start, end, _ in records)
        hints = signature_hints(records, lines, {row['name'] for row in matches})
        if cops_index.oversize(records) or not cops_index.write(slot, rows, hints=hints):
            if len(data) >= cops_index.COMPACT_MIN:
                cops_index.write_compact(slot, records, data)
            if single:
                selected = ((row['name'], row['start'], row['end'], '') for row in matches)
                cops_index.write(cops_index.symbol_location(slot, single), selected)
    return sorted(matches, key=lambda row: row['start'])


def print_json(result):
    import json
    text = json.dumps(result, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    print(text.encode('utf-8', 'backslashreplace').decode('utf-8'), flush=True)


def plain_read(command, operands, candidates=None, *, local_only=False):
    from types import SimpleNamespace
    json_mode = command in ('527', '528', '529')
    if json_mode:
        command = command[1:]
    try:
        if command in ('10', '510', 'match'):
            if candidates is None:
                return None
            from cops_source import searched_scopes
            fields = iter(candidates.split(b'\0'))
            json_mode, locations, single, skip, limit, counted, count = map(int, next(fields).split())
            args = SimpleNamespace(json=json_mode, locations=locations, skip=skip, limit=limit)
            hits = [dict(path=path.decode(), lines=list(map(int, lines.split(b','))))
                    for path, lines in zip(fields, fields, strict=True)]
            return searched_scopes(args, hits, single, (), total=count if counted else None,
                                   more=count > limit, plain_budget=PREVIEW_CHARS)
        if command in ('114', '614', 'windows'):
            from cops_source import plain_scope
            return plain_scope(operands, command == '614', PREVIEW_CHARS, candidates)
        if command not in ('27', 'symbol'):
            from cops_source import plain_source, source_read
            command = 'focus' if command in ('29', 'focus') else 'outline'
            args = plain_source(command, operands, json_mode)
            if args is None or (local_only and args.git):
                return None
            return source_read(args, plain_budget=PREVIEW_CHARS, candidates=candidates)
        values = []
        trailing = git = False
        for word in operands:
            if word in ('--json', '-G', '--git'):
                json_mode |= word == '--json'
                git |= word != '--json'
                trailing = len(values) > 1
            elif trailing or word.startswith('-'):
                return None  # Let argparse diagnose split path lists and unusual options.
            else:
                values.append(word)
        if len(values) < 2 or (local_only and git):
            return None
        args = SimpleNamespace(names=values[0], files=values[1:], json=json_mode, git=git)
        return symbol(args, plain=True, candidates=candidates)
    except BrokenPipeError:
        with open(os.devnull, 'w') as sink:
            os.dup2(sink.fileno(), sys.stdout.fileno())
        return 0
    except (OSError, ValueError) as exc:
        print(f'cops: {exc}', file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


def captured_blobs(data):
    fields = iter(data.split(b'\0')[:-1])
    return {os.fsdecode(name): body for name, body in zip(fields, fields, strict=True)}


def git_sources(paths, candidates, read):
    refs = {p for p in paths if is_git_path(p)}
    if not refs:
        return read(None)
    if candidates is not None:
        blobs = captured_blobs(candidates)
        if blobs.keys() == refs:
            return read(blobs.__getitem__)
    from cops_lookup import read_git_blobs
    from cops import CopsError
    try:
        return read_git_blobs(len(refs), lambda blobs: read(blobs.source))
    except CopsError as error:
        raise ValueError(str(error)) from None


def symbol(args, *, plain=False, candidates=None):
    if getattr(args, 'git', False):
        return git_sources(args.files, candidates, lambda git: read_symbols(args, plain, git))
    return read_symbols(args, plain)


def class_preview(row, entries, room):
    """Fit whole source lines and the location of every method they leave out."""
    if not entries:
        return None
    members = [(end, f'\n{start}-{end} {name}' if end != start else f'\n{start} {name}')
               for start, end, name in entries]
    title = f"\n... more in {row['name']}"
    # Line ranges generally cost more tokens per character than source.
    room -= len(title) + 2 * sum(len(text) for _, text in members)
    # A very long list would leave too little source to be useful.
    if room < 1000:
        return None
    cut = row['source'].rfind('\n', 0, room + 1)
    if cut < 0:
        return None
    body = row['source'][:cut]
    last = row['start'] + body.count('\n')
    later = ''.join(text for end, text in members if end > last)
    return body + title + later if later else None


def read_symbols(args, plain, git=None):
    selectors = args.names.split(',')
    if not all(all(part.isidentifier() for part in name.split('.')) for name in selectors):
        raise ValueError('expected comma-separated Python names such as Parser.read,parse')
    # The Python parser normalizes identifiers, including qualified components.
    if all(name.isascii() for name in selectors):
        names = {name: name for name in selectors}
    else:
        from unicodedata import normalize
        names = {name: normalize('NFKC', name) for name in selectors}
    wanted = set(names.values())
    rows, errors, found = [], [], set()
    mismatched_lines = set()
    previews = None if getattr(args, 'json', False) else {}
    import cops_index
    batch = cops_index.Batch()
    for path in dict.fromkeys(args.files):
        try:
            matches = definitions(path, wanted, batch, git, mismatched_lines, previews)
        except (OSError, UnicodeError, SyntaxError, ValueError, RecursionError) as error:
            if isinstance(error, SyntaxError):
                errors.append(f'{path}:{error.lineno or 1}: {error.msg}')
            else:
                errors.append(str(error))
            continue
        rows.extend(matches)
        for row in matches:
            found.update((row['name'], row['name'].rsplit('.', 1)[-1]))

    batch.flush()
    missing = [name for name, normalized in names.items() if normalized not in found]
    result = dict(definitions=rows)
    if missing:
        result['missing'] = missing
    if errors:
        result['errors'] = errors
    if getattr(args, 'save', None):
        from pathlib import Path
        from cops import overwrites_input
        target = Path(args.save).expanduser().resolve()
        if overwrites_input(target, args.files):
            raise ValueError('--save must not overwrite an input file')

    if plain and args.json:
        print_json(result)
        if errors:
            raise ValueError('\n'.join(errors))
        return 1 if missing else 0

    # Text is for inspection. Keep large classes recoverable by exact source range.
    shown = []
    budget = TEXT_BUDGET
    previous = args.files[0] if len(set(args.files)) == 1 else None
    for row in rows:
        header = str(row['start'])
        if row['end'] != row['start']:
            header += f"-{row['end']}"
        if row['path'] != previous:
            header = f"{row['path']}:{header}"
            previous = row['path']
        if len(header) + 128 > budget:
            shown.append(f'... {len(rows) - len(shown)} more; use --json for all definitions')
            break
        body = row['source']
        if len(header) + len(body) + 2 > budget:
            import shlex
            if row['path'] in mismatched_lines:
                flag = '-G ' if git and is_git_path(row['path']) else ''
                hint = f"\n... 527 {flag}{shlex.quote(row['name'])} -- {shlex.quote(row['path'])}"
            elif git and is_git_path(row['path']):
                selection = f"{row['path']}:{row['start']}-{row['end']}"
                hint = f"\n... 114 -Gb {shlex.quote(selection)}"
            else:
                hint = f"\n... sed -n '{row['start']},{row['end']}p' -- {shlex.quote(row['path'])}"
            room = max(0, budget - len(header) - len(hint) - 2)
            entries = previews and previews.get((row['path'], row['start']))
            body = (class_preview(row, entries, room) or body[:room]) + hint
        rendered = header + '\n' + body
        shown.append(rendered)
        budget -= len(rendered) + 1
    if rows or getattr(args, 'json', False) or getattr(args, 'save', None):
        # Exceptionally long escaped paths can overflow even a clipped preview.
        # Preserve the full CLI's output-artifact handling in that case.
        if plain and sum(len(line) + 1 for line in shown) <= TEXT_BUDGET:
            text = '\n'.join(shown).encode('utf-8', 'backslashreplace').decode('utf-8')
            print(text, flush=True)
        else:
            from cops import emit
            emit(args, result, shown)
    # Name missing definitions even when an unreadable file also fails the read.
    if missing and rows and not getattr(args, 'json', False):
        print('missing: ' + ','.join(missing), file=sys.stderr)
    if errors:
        raise ValueError('\n'.join(errors))
    return 1 if missing else 0


def source_cli():
    sys.path.insert(1, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
    # Native source dispatch skips loading the general CLI and third-party
    # site packages. Non-Python parsers live in this installation's build.
    candidates = None
    fd = os.environ.pop('_COPS_NATIVE_SOURCE_FD', None)
    if fd and '_COPS_NATIVE_ARGV0' in os.environ:
        with os.fdopen(int(fd), 'rb') as paths:
            candidates = paths.read()
    sys.argv[0] = os.environ.pop('_COPS_NATIVE_ARGV0', sys.argv[0])
    name = os.path.basename(sys.argv[0])
    words = [name, *sys.argv[1:]] if name.isdecimal() else sys.argv[1:]
    if len(words) >= 2 and words[0] == '--json':
        # Preserve the discovery or match stream handed off by the native reader.
        command = {'symbol': '527', 'outline': '528', 'focus': '529',
                   'windows': '614', 'match': '510'}.get(words[1])
        if command:
            words = [command, *words[2:]]
    code = None
    if words and words[0] in ('27', '28', '29', '527', '528', '529', 'symbol', 'outline', 'focus',
                              '114', '614', 'windows', '10', '510', 'match'):
        # Most AST nodes have no cycles and are released after each file.
        # Avoid repeatedly scanning a live tree during its construction.
        import gc
        threshold = gc.get_threshold()[0]
        if threshold:
            gc.set_threshold(max(threshold, 260000))
        try:
            code = plain_read(words[0], words[1:], candidates)
        finally:
            gc.set_threshold(threshold)
    if code is None:
        from cops import main
        code = main()
    sys.exit(code)


if __name__ == '__main__':
    sys.modules['cops_symbol'] = sys.modules[__name__]
    source_cli()
