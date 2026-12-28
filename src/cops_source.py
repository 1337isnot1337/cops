"""Read declarations, definitions and lexical references without importing the project."""

import os
import sys

OUTLINE_LIMIT, FOCUS_LIMIT, REF_LIMIT = 60, 6, 8

LANGUAGES = {
    ext: language for language, extensions in {
        'python': 'py pyi pyw', 'c': 'c inc', 'header': 'h', 'cpp': 'cc cpp cxx hpp hxx hh',
        'javascript': 'js jsx cjs mjs', 'typescript': 'ts cts mts', 'tsx': 'tsx',
        'java': 'java', 'go': 'go', 'rust': 'rs', 'c_sharp': 'cs', 'ruby': 'rb', 'bash': 'sh bash',
    }.items() for ext in extensions.split()
}
MAX_BYTES = 4 * 1024 * 1024
SOURCE_TYPES = ('--type-add', 'copssrc:*.{' + ','.join(LANGUAGES) + '}', '-t', 'copssrc')
SOURCE_SCAN = ('rg', '--no-config', '--null', '--sort=path', '--no-require-git', *SOURCE_TYPES)


def add_source(commands):
    from cops import output_flags, page_number, positive_int
    from cops_inspect import search_scope_options
    from cops_symbol import git_option
    for name, help_text, limit in [
        ('outline', 'map class, function and method signatures and source ranges', OUTLINE_LIMIT),
        ('focus', 'find named definitions, read bodies and show lexical references across files', FOCUS_LIMIT),
    ]:
        p = commands.add_parser(name, description=help_text)
        detail = p.add_mutually_exclusive_group()
        detail.add_argument('-l', '--locations', action='store_true',
                            help='names and line ranges only, group reference lines by scope')
        detail.add_argument('-c', '--count', action='store_true',
                            help='count matching declarations before paging' if name == 'outline' else
                                 'count definitions and reference lines before paging (-r0 skips references)')
        if name == 'outline':
            detail.add_argument('-t', '--tree', action='store_true', help='indent nested names and omit line ranges')
            p.add_argument('-p', '--prototypes', action='store_true', help='include C and C++ function prototypes')
            p.add_argument('-x', '--expand', action='append', metavar='NAME[,NAME...]',
                           help='include bodies by name or Python @decorator, repeatable')
            p.add_argument('-m', '--match', action='append', default=[], metavar='TEXT[,TEXT...]',
                           help='qualified name contains any term, ignoring case, repeatable')
            p.add_argument('-s', '--skip', type=int, default=0, help='skip this many matching definitions')
        else:
            detail.add_argument('-s', '--signatures', action='store_true',
                                help='show signatures instead of bodies, keeping reference lines')
            detail.add_argument('-d', '--diff', action='store_true',
                                help='compare one definition in OLD NEW (up to 4096 lines each), no references')
            p.add_argument('-e', '--grep', metavar='PATTERN',
                           help='numbered lines matching a Python regex in each definition (-le for numbers only)')
            p.add_argument('-C', '--context', type=page_number, metavar='N',
                           help='N lines per side of references or --grep hits within definitions')
            p.add_argument('-i', '--no-overloads', action='store_true',
                           help='skip Python @overload declarations before applying limits')
            p.add_argument('-p', '--per-name', type=positive_int, metavar='N',
                           help='show the first N definitions per name or prefix before applying --limit')
            p.add_argument('names', metavar='NAME[,NAME...]',
                           help="names, prefixes ending in * or Python module assignments ending in =, "
                                "e.g. 'Client.fetch,test_fetch_*,__all__='")
            refs = p.add_mutually_exclusive_group()
            refs.add_argument('-r', '--refs', type=int,
                              help=f'reference lines outside selected bodies (default {REF_LIMIT}, 0 for none)')
            refs.add_argument('-a', '--all-refs', dest='refs', action='store_const',
                              const=sys.maxsize, help='include all reference lines')
        p.add_argument('paths', nargs='*', metavar='PATH', help='files or directories (default current directory)')
        unit = 'definitions or -d hunks' if name == 'focus' else 'definitions'
        p.add_argument('-n', '--limit', type=positive_int, default=limit, help=f'maximum {unit} (default {limit})')
        git_option(p)
        search_scope_options(p)
        output_flags(p)
        p.set_defaults(handler=source_read)


def plain_source(command, operands, json_mode):
    """Use getopt for common lookups. Delegate unusual syntax or errors to argparse."""
    from types import SimpleNamespace
    focus = command == 'focus'
    argv = list(operands)
    args = SimpleNamespace(command=command, json=json_mode, limit=FOCUS_LIMIT if focus else OUTLINE_LIMIT,
                           refs=REF_LIMIT, match=[], expand=[], skip=0, glob=[], hidden=False, locations=False,
                           signatures=False, count=False, git=False, tree=False)
    if any(word.startswith('-') for word in argv):
        long_flags = ['hidden', 'glob=', 'json', 'locations', 'count', 'limit=', 'git']
        long_flags += (['signatures', 'refs=', 'all-refs', 'per-name=', 'no-overloads', 'context='] if focus else
                       ['match=', 'skip=', 'expand=', 'tree', 'prototypes'])
        allowed = {f.rstrip('=') for f in long_flags}
        if any(word.startswith('--') and word[2:].partition('=')[0] not in allowed for word in argv):
            return None
        from getopt import GetoptError, getopt
        flags = ('Glcn:g:' + ('aisr:p:C:' if focus else 'ptm:s:x:'), long_flags)
        try:
            options, argv = getopt(argv, *flags)
            if focus and argv:
                name = argv.pop(0)
                middle, argv = getopt(argv, *flags)
                options += middle
                argv.insert(0, name)
            # argparse accepts one contiguous group of paths. Options may follow it.
            stop = next((i for i, arg in enumerate(argv) if arg.startswith('-')), len(argv))
            tail, extra = getopt(argv[stop:], *flags)
            if extra:
                return None
            argv = argv[:stop]
            options += tail
        except GetoptError:
            return None
        short = {'--all-refs': '-a', '--refs': '-r', '--limit': '-n', '--match': '-m', '--skip': '-s',
                 '--per-name': '-p', '--context': '-C'}
        options = [(short.get(flag, flag), value) for flag, value in options]
        if {'-r', '-a'} <= {flag for flag, _ in options}:
            return None
        for flag, value in options:
            if value.startswith(('-', '=')):
                return None
            if flag == '-a':
                args.refs = sys.maxsize
            elif flag in ('-G', '--git'):
                args.git = True
            elif flag in ('-l', '--locations'):
                args.locations = True
            elif not focus and flag in ('-t', '--tree'):
                args.tree = True
            elif not focus and flag in ('-p', '--prototypes'):
                args.prototypes = True
            elif flag in ('-c', '--count'):
                args.count = True
            elif focus and flag in ('-i', '--no-overloads'):
                args.no_overloads = True
            elif focus and flag in ('-s', '--signatures'):
                args.signatures = True
            elif flag == '--hidden':
                args.hidden = True
            elif flag == '--json':
                args.json = True
            elif flag in ('-g', '--glob'):
                args.glob.append(value)
            elif flag in ('-x', '--expand'):
                args.expand.append(value)
            elif flag == '-m':
                args.match.append(value)
            elif value.isdecimal() and len(value) <= 10:
                number = int(value)
                if flag in ('-n', '-p') and not number:
                    return None
                key = {'-r': 'refs', '-s': 'skip', '-n': 'limit', '-p': 'per_name', '-C': 'context'}[flag]
                setattr(args, key, number)
            else:
                return None
    if args.locations + args.signatures + args.count + args.tree > 1:
        return None
    if focus:
        if not argv:
            return None
        args.names = argv.pop(0)
    args.paths = argv
    return args


def language(path):
    return LANGUAGES.get(os.path.splitext(path)[1].lower().lstrip('.'))


def source_paths(args, terms, candidates=None):
    if candidates is not None:
        return source_files(candidates)
    if getattr(args, 'git', False):
        from cops_symbol import is_git_path
        for path in args.paths:
            if not is_git_path(path) and not os.path.isfile(path):
                raise ValueError(f'{path}: -G requires explicit files')
            if not language(path):
                raise ValueError(f'{path}: unsupported source type')
        return list(dict.fromkeys(args.paths))
    for path in args.paths:
        if not os.path.isdir(path):
            if not os.path.isfile(path):
                raise ValueError(f'{path}: expected a regular file or directory')
            if not language(path):
                raise ValueError(f'{path}: unsupported source type (use match for plain text)')
    if args.paths and all(os.path.isfile(path) for path in args.paths):
        return list(dict.fromkeys(args.paths))
    import subprocess
    # Let rg handle ignore files and hidden paths. Focus only parses files
    # containing a requested name, including untracked working-tree edits.
    cmd = list(SOURCE_SCAN)
    if terms:
        cmd += ['--files-with-matches', '-F']
        for term in sorted(terms):
            cmd += ['-e', term]
    else:
        cmd += ['--files']
    if args.hidden:
        cmd.append('--hidden')
    for glob in args.glob:
        cmd.extend(['--glob', glob])
    # A positive type filter also whitelists dotfiles in ripgrep.
    if not args.hidden:
        cmd.append('-g!.*')
    try:
        found = subprocess.run([*cmd, '--', *(args.paths or ['.'])], capture_output=True, timeout=30)
    except subprocess.TimeoutExpired as exc:
        raise TimeoutError(str(exc)) from exc
    if found.returncode not in (0, 1) or found.stderr:
        raise ValueError(found.stderr.decode(errors='replace').strip()[:1200] or f'rg exited {found.returncode}')
    return source_files(found.stdout)


def source_files(data):
    return list(dict.fromkeys(p for p in os.fsdecode(data).split('\0') if p and language(p)))


def python_type(node, ast, simple):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
        return node.value.id + '.' + node.attr
    if isinstance(node, ast.Constant) and node.value is None:
        return 'None'
    return None if simple else ast.unparse(node)


def python_parameters(params, ast, *, simple=False):
    # Importing the AST formatter can dominate a short lookup. Only format
    # names and plain literals ourselves. Leave all expressions to Python.
    if (params.posonlyargs or params.vararg and params.vararg.annotation
            or params.kwarg and params.kwarg.annotation):
        return None if simple else ast.unparse(params)
    if (not params.defaults and not params.kwonlyargs and not params.vararg and not params.kwarg
            and not any(a.annotation for a in params.args)):
        return ', '.join(a.arg for a in params.args)
    parts = []
    first = len(params.args) - len(params.defaults)
    for i, arg in enumerate(params.args + params.kwonlyargs):
        if i == len(params.args):
            parts.append('*' + params.vararg.arg if params.vararg else '*')
        text = arg.arg
        if arg.annotation:
            hint = python_type(arg.annotation, ast, True)
            if hint is None:
                return None if simple else ast.unparse(params)
            text += ': ' + hint
        if i >= first:
            default = (params.defaults[i - first] if i < len(params.args)
                       else params.kw_defaults[i - len(params.args)])
            if default:
                if (not isinstance(default, ast.Constant) or default.kind or
                        type(default.value) not in (str, int, bool, bytes, type(None))):
                    return None if simple else ast.unparse(params)
                if simple and ((isinstance(default.value, int) and default.value.bit_length() > 1024)
                               or isinstance(default.value, (str, bytes)) and len(default.value) > 2048):
                    return None
                text += '=' + repr(default.value)
        parts.append(text)
    if params.vararg and not params.kwonlyargs:
        parts.append('*' + params.vararg.arg)
    if params.kwarg:
        parts.append('**' + params.kwarg.arg)
    return ', '.join(parts)


def python_symbols(nodes, wanted, match, *, simple=False, prefetch=False):
    import ast
    details = wanted is None or bool(wanted)
    for name, start, end, node in nodes:
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            yield dict(name=name, kind='assignment', start=start, end=end, signature=name + ' =')
            continue
        outside = match and match not in name.casefold()
        if (not details or node is None or wanted is not None and node.name not in wanted
                or outside and not prefetch):
            yield dict(name=name, start=start, end=end)
            continue
        cheap = simple or outside
        if isinstance(node, ast.ClassDef):
            sig = 'class ' + name
            if node.bases:
                bases = [python_type(b, ast, cheap) for b in node.bases]
                if None in bases:
                    yield dict(name=name, start=start, end=end)
                    continue
                sig += '(' + ', '.join(bases) + ')'
            kind = 'class'
        else:
            args = python_parameters(node.args, ast, simple=cheap)
            result = python_type(node.returns, ast, cheap) if node.returns else ''
            if args is None or result is None:
                yield dict(name=name, start=start, end=end)
                continue
            sig = ('async ' if isinstance(node, ast.AsyncFunctionDef) else '') + name + '(' + args + ')'
            if result:
                sig += ' -> ' + result
            kind = 'function'
        yield dict(name=name, kind=kind, start=start, end=end, signature=sig)


def decorated_by(node, selectors):
    """Match @name and @module.name, with or without call arguments."""
    import ast
    for decorator in node.decorator_list:
        expr = decorator.func if isinstance(decorator, ast.Call) else decorator
        parts = []
        while isinstance(expr, ast.Attribute):
            parts.append(expr.attr)
            expr = expr.value
        if isinstance(expr, ast.Name):
            parts.append(expr.id)
            if parts[0] in selectors or '.'.join(reversed(parts)) in selectors:
                return True
    return False


def document(path, wanted=None, batch=None, match='', *, focus_name='', ranges=(), bindings=(), prototypes=False,
             decorators=()):
    with open(path, 'rb') as stream:
        data = stream.read(65536)
        if len(data) == 65536:
            data += stream.read(MAX_BYTES + 1 - len(data))
    return source_document(path, data, wanted, batch, match, focus_name=focus_name, ranges=ranges,
                           bindings=bindings, prototypes=prototypes, decorators=decorators)


def source_document(path, data, wanted=None, batch=None, match='', *, focus_name='', ranges=(), bindings=(),
                    prototypes=False, decorators=()):
    """The caller supplies the exact bytes being inspected, including Git blobs."""
    import cops_index
    lang = language(path)
    if len(data) > MAX_BYTES:
        raise ValueError('exceeds 4 MiB source limit')
    prototypes = prototypes and lang in ('c', 'header', 'cpp')
    if lang == 'python':
        from cops_symbol import python_spans, python_text
        text = python_text(data)
    else:
        text = data.decode('utf-8')
        # Tree-sitter names come from source tokens joined by dots. After
        # confirming this grammar works, a missing name rules out the file.
        # Check the size and encoding first. Python still needs diagnostics.
        # Native index reads only skip ASCII files. Keep their Unicode entries
        # warm, but uncached reads can use the same case fold as name matching.
        if (batch and batch.literals and lang in batch.checked
                and (prototypes or not batch.directory or text.isascii())):
            folded = text.casefold()
            if not any(term in folded for term in batch.literals):
                return (), ()
    lines = text.split('\n')
    # The ordinary index has ranges and signatures, not decorator expressions.
    inspect_decorators = bool(decorators) and lang == 'python' and '@' in text
    slot = None if prototypes or inspect_decorators else cops_index.location(data, lang, batch)
    # Python can normalize Unicode identifiers. Only rule out absent names
    # in ASCII files so the ordinary index remains usable in mixed queries.
    bindings = bool(bindings) and lang == 'python' and (not text.isascii() or any(k in text for k in bindings))
    if bindings and slot:
        # Ordinary outlines and line windows must never see the extra spans.
        slot = cops_index.symbol_location(slot, '=')
        focus_name = ''
    previous = cops_index.read(slot, len(lines)) if slot else None
    selector = '?' + match if batch and match else ':' + focus_name if focus_name else ''
    if slot and previous is None and ranges and len(ranges) <= 64:
        ranges = sorted(ranges)
        selector = '@' + ','.join(f'{a}-{b}' for a, b in ranges)
    if previous is None and selector and slot and slot[2]:
        previous = cops_index.read(cops_index.symbol_location(slot, selector), len(lines))
    if (previous is None and slot and lang == 'python' and not bindings and wanted == set()
            and len(data) >= cops_index.COMPACT_MIN):
        previous = cops_index.read(slot, len(lines), compact=data)
    if previous is not None:
        cached = cops_index.symbols(previous, lines, wanted, match)
        if cached is not None:
            if batch and batch.literals:
                batch.checked.add(lang)
            return lines, cached
    oversized = False
    if lang == 'python':
        def keep(name):
            if selector and match:
                return match in name.casefold()
            if focus_name:
                return name == focus_name or name.endswith('.' + focus_name)
            return wanted is None or name.rsplit('.', 1)[-1] in wanted
        records, slot = python_spans(path, lines, text, slot, keep=keep, bindings=bindings,
                                     keep_decorators=inspect_decorators)
        all_records = records
        oversized = slot and cops_index.oversize(records)
        if oversized and (selector and match or focus_name):
            records = (r for r in records if keep(r[0]))
        # Reuse the same parse for a follow-up signature read. On a cheap
        # location lookup skip expressions that would load the AST formatter.
        if slot and wanted is not None and not wanted and (not oversized or match or focus_name):
            nodes = python_symbols(records, None, match, simple=True)
        else:
            nodes = python_symbols(records, wanted, match, prefetch=bool(slot))
    else:
        from cops_trees import tree_symbols
        nodes = tree_symbols(lang, data, prototypes=prototypes)
    symbols = sorted(nodes, key=lambda x: x['start'])
    if inspect_decorators:
        selected = {start for _, start, _, node in records if decorated_by(node, decorators)}
        for symbol in symbols:
            if symbol['start'] in selected:
                symbol['_expand'] = True
    if batch and batch.literals:
        batch.checked.add(lang)
    if slot and not any('incomplete' in s for s in symbols):
        def spans(items):
            for s in items:
                yield s['name'], s['start'], s['end'], cops_index.header_span(s, lines, lang == 'python')
        if oversized or not cops_index.write(slot, spans(symbols), previous):
            if lang == 'python' and not bindings and len(data) >= cops_index.COMPACT_MIN:
                cops_index.write_compact(slot, all_records, data)
            if not selector:
                return lines, symbols
            if ranges:
                # A named scope may surround another. Keep every intersecting
                # declaration so both a range lookup and a diff can choose.
                i = 0
                rows = []
                for s in symbols:
                    while i < len(ranges) and ranges[i][1] < s['start']:
                        i += 1
                    if i == len(ranges):
                        break
                    if ranges[i][0] <= s['end']:
                        rows.append((s['name'], s['start'], s['end'], ''))
                cops_index.write(cops_index.symbol_location(slot, selector), rows)
                return lines, symbols
            elif match:
                selected = (s for s in symbols if match in s['name'].casefold())
            else:
                selected = (s for s in symbols if s['name'] == focus_name or s['name'].endswith('.' + focus_name))
            cops_index.write(cops_index.symbol_location(slot, selector), spans(selected), previous)
    return lines, symbols


def display(path):
    path = path.removeprefix('./')
    if path.isprintable():
        return path
    import json
    return json.dumps(path, ensure_ascii=False)


def plain_output(args, plain_budget, result, text):
    if plain_budget and args.json:
        from cops_symbol import print_json
        print_json(result)
    elif plain_budget and sum(len(row) + 1 for row in text) <= plain_budget:
        if text:
            print('\n'.join(text).encode('utf-8', 'backslashreplace').decode('utf-8'), flush=True)
    else:
        return False
    return True


def plain_scope(operands, json_mode, budget, candidates=None):
    """Common line lookups need neither the general CLI nor pathlib."""
    from types import SimpleNamespace
    grouped = {}
    scope, trailing = None, False
    blobs = None
    if candidates is not None:
        from cops_symbol import captured_blobs, is_git_path
        blobs = captured_blobs(candidates)
    for word in operands:
        if word.startswith('-'):
            trailing = bool(grouped)
            if blobs is not None:
                if word in ('-G', '--git'):
                    continue
                if word in ('-Gs', '-sG', '-Gl', '-lG'):
                    word = word.replace('G', '')
            if word == '--json':
                json_mode = True
            elif not scope and word in ('-s', '--scope', '-l', '--locations'):
                scope = 'body' if word in ('-s', '--scope') else 'locations'
            else:
                return None
            continue
        path, _, numbers = word.rpartition(':')
        if (trailing or not path or path.startswith('~') or '//' in path or path.endswith('/')
                or '.' in path.split('/')):
            return None
        ranges = grouped.setdefault(path, [])
        for pair in numbers.split(','):
            start, dash, end = pair.partition('-')
            if (not pair.isascii() or not start.isdecimal() or dash and not end.isdecimal()
                    or len(pair) > 40):
                return None
            first, last = int(start), int(end or start)
            if not 0 < first <= last:
                return None
            ranges.append((first, last))
    if scope and grouped:
        if blobs is not None and blobs.keys() != {path for path in grouped if is_git_path(path)}:
            return None
        return scope_windows(SimpleNamespace(scope=scope, json=json_mode), grouped, plain_budget=budget,
                             git=blobs.__getitem__ if blobs else None)


def scope_blocks(grouped, body, *, mark=False, git=None, context=None):
    from cops_index import Batch
    if git:
        from cops_symbol import is_git_path
    batch = Batch()
    blocks, errors = [], []
    for path, ranges in grouped.items():
        label = display(path)
        try:
            blob = git and is_git_path(path)
            if not blob and not os.path.isfile(path):
                raise ValueError('expected a regular file')
            lang = language(path)
            if not lang:
                raise ValueError('unsupported source type')
            if blob:
                data = git(path)
                source, symbols = source_document(path, data, set(), batch, ranges=ranges)
                if lang == 'python' and len(source) != data.count(b'\n') + 1:
                    raise ValueError('Python and Git line numbers differ')
            else:
                source, symbols = document(path, set(), batch, ranges=ranges)
        except (SyntaxError, ValueError, OSError, RecursionError) as error:
            errors.append(f'{label}: {error}')
            continue
        count = len(source) - (source[-1] == '')
        requested = max(last for _, last in ranges)
        if requested > count:
            errors.append(f'{label}: {count} lines (requested {requested})')
        # Walk the sorted declarations once. Only containing scopes can
        # still cover a later request, even if that request is shorter.
        seen, active, cursor = {}, [], 0
        for first, last in sorted(ranges):
            if last > count:
                continue
            while cursor < len(symbols) and symbols[cursor]['start'] <= first:
                active.append(symbols[cursor])
                cursor += 1
            active = [s for s in active if s['end'] >= first]
            match = min((s for s in reversed(active) if s['end'] >= last),
                        key=lambda s: s['end'] - s['start'], default=None)
            hit, name = first, None
            if match:
                first, last, name = match['start'], match['end'], match['name']
            key = first, last, name
            if key in seen:
                if mark:
                    seen[key]['matches'].append(hit)
                continue
            block = seen[key] = dict(path=path, first=first, last=last, name=name)
            if match and match.get('incomplete'):
                block['incomplete'] = True
            if mark:
                block['matches'] = [hit]
            if body and context is None:
                block['lines'] = source[first-1:last]
            blocks.append(block)
        if context is not None:
            for block in seen.values():
                block['windows'] = grep_blocks(path, block['first'], block['last'], source,
                                               block['matches'], context)
    batch.flush()
    return blocks, errors


def body_tracker():
    """Remember only the last full body in this rendering, never a previous page."""
    outer = None

    def shown_above(path, first, last, body):
        nonlocal outer
        if outer:
            label, start, end, lines = outer
            if (label == path and start <= first and last <= end
                    and (first != start or last != end)):
                # Focus stores text, scopes store lines. Split a containing body at most once.
                if isinstance(lines, str):
                    lines = lines.split('\n')
                    outer = label, start, end, lines
                nested = body.split('\n') if isinstance(body, str) else body
                if lines[first - start:last - start + 1] == nested:
                    return True
        outer = path, first, last, body
        return False

    return shown_above


def render_scopes(blocks, single):
    shown_above = body_tracker()
    previous = None
    for block in blocks:
        path, first, last, name = (block[k] for k in ('path', 'first', 'last', 'name'))
        if not single and path != previous:
            yield display(path)
            previous = path
        body = 'lines' in block
        span = f'@@{first}-{last}' if body else str(first) if first == last else f'{first}-{last}'
        if block.get('incomplete'):
            span += '?'
        if 'matches' in block and first != last and 'windows' not in block:
            span += ':' + hit_numbers(block['matches'])
        header = f'{span} {display(name) if name else "<module>"}'
        if body and shown_above(path, first, last, block['lines']):
            yield header + ' [above]'
        else:
            yield header
            yield from block.get('lines', ())
            for window in block.get('windows', ()):
                if window['first'] == window['last']:
                    yield f"{window['first']}:{window['lines'][0]}"
                else:
                    from cops_reads import render_blocks
                    yield from render_blocks([window], True)


def scope_windows(args, grouped, *, plain_budget=0, git=None):
    blocks, errors = scope_blocks(grouped, args.scope == 'body', git=git)
    return emit_scopes(args, blocks, errors, len(grouped) == 1, grouped, plain_budget)


def searched_scopes(args, hits, single, sources, *, total=None, more=False, full=None, error='', plain_budget=0):
    def expand(rows):
        grouped = {}
        for row in rows:
            grouped.setdefault(row['path'], []).extend((n, n) for n in row['lines'])
        return scope_blocks(grouped, not args.locations, mark=True, context=getattr(args, 'context', None))

    blocks, errors = expand(hits)
    if full is not None:
        if full == hits:
            full = blocks
        else:
            full, all_errors = expand(full)
            errors = list(dict.fromkeys([*errors, *all_errors]))
    if error:
        errors.append(error)
    return emit_scopes(args, blocks, errors, single, sources, plain_budget, total=total, more=more, full=full)


def search_page(args, field, rows, lines, total, more=False):
    """Share search pages between the lightweight reader and the full CLI."""
    result = {field: rows}
    if total is not None:
        result['total'] = total
        singular, plural = ('path', 'paths') if field == 'paths' else ('match', 'matches')
        unit = singular if total == 1 else plural
        lines = [f'{total} {unit}', *lines]
        more = args.limit and (args.skip or 0) + args.limit < total
    if more and hasattr(args, 'skip'):
        result['next'] = (args.skip or 0) + args.limit
        lines = [*lines, f"+ -s {result['next']}"]
    elif more:
        result['more'] = True
        lines = [*lines, f'+ -n {2 * args.limit}']
    found = total > (args.skip or 0) if total is not None and not args.limit else bool(rows)
    return result, lines, 0 if found else 1


def emit_scopes(args, blocks, errors, single, sources, plain_budget, **page):
    lines = [] if getattr(args, 'json', False) else list(render_scopes(blocks, single))
    if plain_budget and not errors:
        result, text, status = search_page(args, 'blocks', blocks, lines, page.get('total'), page.get('more'))
        if plain_output(args, plain_budget, result, text):
            return status
    from cops import CopsError, emit_search
    try:
        return emit_search(args, 'blocks', blocks, lines, sources=sources, error='\n'.join(errors), **page)
    except CopsError as error:
        raise ValueError(str(error)) from None


def tree_lines(rows, single):
    parents = []
    previous = None
    for row in rows:
        if row['path'] != previous:
            parents.clear()
            previous = row['path']
            if not single:
                yield display(previous) + ':'
        start, end, name = row['start'], row['end'], row['name']
        short = name
        while parents:
            first, last, prefix = parents[-1]
            if (first <= start and end <= last and (first, last) != (start, end)
                    and name.startswith(prefix + '.')):
                short = name[len(prefix) + 1:]
                break
            parents.pop()
        yield '  ' * len(parents) + short + ('?' if row.get('incomplete') else '')
        parents.append((start, end, name))


def hit_numbers(numbers):
    """Format ordered hits. Keep pairs explicit, as short as a range."""
    def span(first, last):
        if first == last:
            return str(first)
        return f'{first},{last}' if last == first + 1 else f'{first}-{last}'

    numbers = iter(numbers)
    first = last = next(numbers, None)
    if first is None:
        return ''
    parts = []
    for line in numbers:
        if line != last + 1:
            parts.append(span(first, last))
            first = line
        last = line
    parts.append(span(first, last))
    return ','.join(parts)


def window_header(block, scopes=None):
    """Use the same symmetric context notation as g, including at page edges."""
    first, last, hits = block['first'], block['last'], block['matches']
    radius = hits[0] - first
    if scopes is None:
        groups = [(hit_numbers(hits), None)]
    else:
        from itertools import groupby
        groups = [(hit_numbers(n for n, _ in group), scope)
                  for scope, group in groupby(zip(hits, scopes), key=lambda pair: pair[1])]
    if radius and radius == last - hits[-1] and len(groups) == 1:
        numbers, scope = groups[0]
        return f'@@{numbers}±{radius}' + (' ' + scope if scope else '')
    labels = (numbers + (' ' + scope if scope else '') for numbers, scope in groups)
    return f'@@{first}-{last}:' + ','.join(labels)


def render(rows, refs, single, windows=(), *, outline=False):
    shown_above = body_tracker()
    previous = owner = None
    for row in rows:
        if not single and row['path'] != previous:
            yield display(row['path'])
            previous = row['path']
        span = str(row['start'])
        if row['end'] != row['start']:
            span += f"-{row['end']}"
        if row.get('incomplete'):
            span += '?'
        if 'source' in row:
            if '.' in row['name']:
                span += ' ' + row['name']
            if shown_above(row['path'], row['start'], row['end'], row['source']):
                yield span + ' [above]'
            else:
                yield span + '\n' + row['source']
        elif 'lines' in row:
            yield span + ' ' + row['name'] + ':' + hit_numbers(row['lines'])
        else:
            signature = row.get('signature', row['name'])
            if outline and 'signature' in row:
                # A leading dot refers to the top-level class printed on this page.
                if row.get('kind') == 'class' and '.' not in row['name']:
                    owner = row
                elif (owner and owner['path'] == row['path'] and row['end'] <= owner['end']
                      and owner['start'] < row['start'] and row['name'].startswith(owner['name'] + '.')):
                    signature = signature.replace(owner['name'] + '.', '.', 1)
            yield span + ' ' + signature
            if 'blocks' in row:
                from cops_reads import render_blocks
                yield from render_blocks(row['blocks'], True)
            for hit in row.get('matches', ()):
                yield f"{hit['line']}:{hit['text']}"
    if refs:
        yield 'refs'
    if len({row['path'] for row in rows}) > 1:
        previous = None
    if windows:
        scopes = (ref['scope'] for ref in refs)
        for window in windows:
            if not single and window['path'] != previous:
                yield display(window['path'])
                previous = window['path']
            yield window_header(window, scopes)
            yield from window['lines']
        return
    if refs and 'text' not in refs[0]:
        from itertools import groupby
        for (path, name), group in groupby(refs, key=lambda r: (r['path'], r['scope'])):
            if not single and path != previous:
                yield display(path)
                previous = path
            yield hit_numbers(ref['line'] for ref in group) + (' ' + name if name else '')
        return
    caller = None
    for ref in refs:
        if not single and ref['path'] != previous:
            yield display(ref['path'])
            previous = ref['path']
            caller = None
        scope = ref['scope']
        if scope and scope == caller:
            yield f" {ref['line']}: {ref['text'].strip()}"
        else:
            label = ' ' + scope if scope else ''
            yield f"{ref['line']}{label}: {ref['text'].strip()}"
        caller = scope


def reference_search(terms, dollar, prefixes=()):
    if len(terms) > 1 or prefixes:
        import re
        edge = r'[\w$]' if dollar else r'\w'
        words = '|'.join(re.escape(t) + ('' if t in prefixes else f'(?!{edge})') for t in sorted(terms))
        return re.compile(f'(?<!{edge})(?:{words})').search

    # Match the same Unicode word boundary without compiling a regex for a
    # single literal. An embedded occurrence can precede a standalone one.
    needle, = terms
    extra = '_$' if dollar else '_'

    def search(line):
        pos = line.find(needle)
        while pos >= 0:
            stop = pos + len(needle)
            if ((not pos or (line[pos - 1] not in extra and not line[pos - 1].isalnum()))
                    and (stop == len(line) or (line[stop] not in extra and not line[stop].isalnum()))):
                return True
            pos = line.find(needle, pos + 1)
        return False
    return search


def collect_references(path, lines, symbols, selected, search, refs, limit, locations):
    # A selected declaration excludes its whole body, including nested scopes.
    # Beyond the displayed page we only need the count, not the enclosing name.
    active = []
    context_end = None
    index = excluded = count = 0
    for n, line in enumerate(lines, 1):
        if n <= excluded or not search(line):
            continue
        while index < len(symbols) and symbols[index]['start'] <= n:
            item = symbols[index]
            if id(item) in selected:
                excluded = max(excluded, item['end'])
            elif len(refs) < limit and item['end'] >= n:
                active.append(item)
            index += 1
        if n <= excluded:
            continue
        count += 1
        if len(refs) >= limit:
            if context_end is None:
                context_end = n - 1
            continue
        while active and active[-1]['end'] < n:
            active.pop()
        scope = active[-1]['name'] if active else None
        row = dict(path=path, line=n, scope=scope)
        if not locations:
            row['text'] = line
        refs.append(row)
    return count, context_end


def focus_diff(args, rows):
    """Compare complete declaration lines with file coordinates, including zero-length anchors."""
    from difflib import SequenceMatcher
    import json
    from cops import emit

    def span(start, lines):
        return str(start) if len(lines) == 1 else f'{start},{len(lines)}'

    old, new = rows
    before, after = old.pop('lines'), new.pop('lines')
    hunks = []
    for op, i, j, k, l in SequenceMatcher(None, before, after).get_opcodes():
        if op != 'equal':
            hunks.append(dict(old_start=old['start'] + i - (i == j), new_start=new['start'] + k - (k == l),
                              deleted=before[i:j], added=after[k:l]))
    shown = hunks[:args.limit]
    result = dict(definitions=rows, hunks=shown)
    text = [f"{sign} {json.dumps(row['path'], ensure_ascii=False)} {row['start']}-{row['end']} {row['name']}"
            for sign, row in zip('-+', rows)]
    for hunk in shown:
        deleted, added = hunk['deleted'], hunk['added']
        text.append(f"@@ -{span(hunk['old_start'], deleted)} +{span(hunk['new_start'], added)} @@")
        text.extend('-' + line for line in deleted)
        text.extend('+' + line for line in added)
    if not hunks:
        text.append('unchanged')
    if extra := len(hunks) - len(shown):
        result['more_hunks'] = extra
        text.append(f'+{extra} hunk' if extra == 1 else f'+{extra} hunks')
    emit(args, result, text, raw=dict(definitions=rows, hunks=hunks))
    return 0


def grep_blocks(path, start, end, lines, matches, radius, excluded=None):
    blocks = []
    # Grep matches already use normalized lines. References share the raw
    # Tree-sitter input with definition bodies, so trim only the output slice.
    trim_cr = excluded is not None and language(path) != 'python'
    excluded = iter(excluded or ())
    following = next(excluded, None)
    for n in matches:
        # References lie between selected definitions, including those off the page.
        while following and following['start'] <= n:
            start = max(start, following['end'] + 1)
            following = next(excluded, None)
        first, last = max(start, n - radius), min(end, n + radius)
        if following:
            last = min(last, following['start'] - 1)
        if not blocks or first > blocks[-1]['last'] + 1:
            blocks.append(dict(path=path, first=first, matches=[]))
        blocks[-1]['matches'].append(n)
        blocks[-1]['last'] = last
    for block in blocks:
        block['lines'] = lines[block['first'] - 1:block['last']]
        if trim_cr:
            for i in range(len(block['lines']) - (block['last'] == len(lines))):
                block['lines'][i] = block['lines'][i].removesuffix('\r')
    return blocks


def python_overload(lines, item):
    # Inspect decorator lines even when the definition came from a cached range.
    for index in range(item['start'] - 1, item['end']):
        text = lines[index].strip(' \t\f')
        if not text or text.startswith('#'):
            continue
        if not text.startswith('@'):
            break
        if text[1:].partition('#')[0].strip(' \t\f').split('.')[-1] == 'overload':
            return True
    return False


def source_read(args, *, plain_budget=0, candidates=None):
    if getattr(args, 'context', None) is not None:
        if args.locations or args.count or getattr(args, 'diff', False):
            raise ValueError('--context does not accept --locations, --count or --diff')
        if args.refs == 0 and getattr(args, 'grep', None) is None:
            raise ValueError('--context requires references or --grep')
    if getattr(args, 'grep', None) is not None and (args.diff or args.signatures or args.count):
        raise ValueError('--grep does not accept --diff, --signatures or --count')
    if getattr(args, 'diff', False):
        if getattr(args, 'per_name', None):
            raise ValueError('--diff does not accept --per-name')
        if (',' in args.names or '*' in args.names or len(args.paths) != 2 or args.paths[0] == args.paths[1]
                or args.glob or args.hidden or (not args.git and any(map(os.path.isdir, args.paths)))):
            raise ValueError('--diff requires one name and two distinct files OLD NEW')
        if args.refs not in (None, 0):
            raise ValueError('--diff does not show references')
        args.refs = 0
    elif getattr(args, 'grep', None) is not None:
        if args.refs is not None:
            raise ValueError('--grep does not accept --refs or --all-refs')
        import re
        try:
            args.grep = re.compile(args.grep)
        except (re.error, OverflowError, RecursionError) as error:
            raise ValueError(f'invalid --grep pattern: {error}') from None
        args.refs = 0
    elif args.command == 'focus' and args.refs is None:
        args.refs = REF_LIMIT
    if getattr(args, 'git', False):
        if not args.paths or args.hidden or args.glob:
            raise ValueError('-G requires explicit files without --hidden or --glob')
        from cops_symbol import git_sources
        return git_sources(args.paths, candidates, lambda git: read_sources(args, plain_budget, None, git))
    return read_sources(args, plain_budget, candidates)


def source_errors(errors):
    # A missing grammar can otherwise use every line of the diagnostic.
    groups = {}
    for path, message in errors:
        groups.setdefault(message, []).append(path)
    lines = []
    shown = 0
    for message, paths in groups.items():
        if len(lines) == 4:
            break
        label = ', '.join(paths[:2])
        if len(paths) > 2:
            extra = len(paths) - 2
            label += f' (+{extra} file{"s" if extra != 1 else ""})'
        lines.append(f'{label}: {message}')
        shown += len(paths)
    omitted = len(errors) - shown
    if omitted:
        lines.append(f'+{omitted} error{"s" if omitted != 1 else ""}')
    return '\n'.join(lines)


def read_sources(args, plain_budget, candidates, git=None):
    focus = args.command == 'focus'
    diff = getattr(args, 'diff', False)
    grep = getattr(args, 'grep', None)
    ref_context = getattr(args, 'context', None) if grep is None else None
    tree = getattr(args, 'tree', False)
    locations = args.locations or tree or grep is not None
    counting = args.count
    signatures = focus and args.signatures
    expand = getattr(args, 'expand', None)
    decorators = ()
    if expand:
        if tree:
            raise ValueError('--tree cannot be combined with --expand')
        selectors = ','.join(expand).split(',')
        decorators = {key[1:] for key in selectors if key.startswith('@')}
        expanded_names = {key for key in selectors if not key.startswith('@')}
        if any(not part.isidentifier() for key in decorators for part in key.split('.')):
            raise ValueError('--expand expects @name or @module.name for Python decorators')
        if counting or any(not part.replace('$', '_').isidentifier()
                           for key in expanded_names for part in key.split('.')):
            raise ValueError('--expand requires symbol names and cannot be used with --count')
        suffixes = tuple('.' + key for key in expanded_names)
    filters = ','.join(args.match).casefold().split(',') if not focus and args.match else []
    if '' in filters:
        raise ValueError('--match requires nonempty comma-separated terms')
    names, terms, patterns, bindings = [], set(), {}, set()
    if focus:
        names = list(dict.fromkeys(args.names.replace('::', '.').split(',')))
        prefixes = set()
        for key in names:
            if key.endswith('=') and key[:-1].isidentifier():
                bindings.add(key[:-1])
                terms.add(key[:-1])
                continue
            name = key.removesuffix('*')
            if any(not part.replace('$', '_').isidentifier() for part in name.split('.')):
                raise ValueError('expected comma-separated symbol names, e.g. Client.fetch,parse')
            term = name.rsplit('.', 1)[-1]
            terms.add(term)
            if key != name:
                import re
                prefixes.add(term)
                patterns[key] = re.compile(r'(?:^|\.)' + re.escape(name) + r'[^.]*\Z').search
        if args.refs < 0:
            raise ValueError('refs must be nonnegative')
        if args.refs:
            pattern = reference_search(terms, False, prefixes)
            dollar = reference_search(terms, True, prefixes)
    elif args.skip < 0:
        raise ValueError('skip must be nonnegative')
    save = getattr(args, 'save', None)
    try:
        paths = source_paths(args, terms, candidates)
        if save:
            from pathlib import Path
            from cops import overwrites_input
            dest = Path(save).expanduser().resolve()
            # A file without a match was still an input to the search.
            aliases = terms and dest.is_file() and (language(dest) or dest.stat().st_nlink > 1)
            inputs = source_paths(args, set()) if aliases else paths
            if overwrites_input(dest, [*inputs, *args.paths]):
                raise ValueError('--save must not overwrite an input file')
    except TimeoutError as exc:
        print(f'cops: {exc}', file=sys.stderr)
        return 124
    rows, refs, errors, found = [], [], [], set()
    windows, all_windows = [], []
    per_name = getattr(args, 'per_name', None)
    remaining = dict.fromkeys(names, per_name) if per_name else {}
    sample = []
    shown_names = set()
    total_rows = total_refs = 0
    wanted = terms if save or signatures or getattr(args, 'json', False) else set()
    if diff or locations or (counting and not save):
        wanted = set()
    elif not focus or (patterns and wanted):
        wanted = None
    # Only a single filter can use a cached subset of the declarations.
    match = filters[0] if len(filters) == 1 else ''
    # Reference scope labels require all declarations, even for one name.
    focus_name = names[0] if focus and not args.refs and len(names) == 1 and not patterns else ''
    if git:
        from cops_symbol import is_git_path
    import cops_index
    batch = cops_index.Batch(filters)
    prototypes = getattr(args, 'prototypes', False)
    for path in paths:
        try:
            if git and is_git_path(path):
                lines, symbols = source_document(path, git(path), wanted, batch, match,
                                                 focus_name=focus_name, bindings=bindings, prototypes=prototypes,
                                                 decorators=decorators)
            else:
                lines, symbols = document(path, wanted, batch, match, focus_name=focus_name,
                                          bindings=bindings, prototypes=prototypes, decorators=decorators)
        except (SyntaxError, ValueError, OSError, RecursionError) as error:
            if diff:
                raise ValueError(f'{display(path)}: {error}') from None
            errors.append((display(path), str(error)))
            continue
        skip_overloads = getattr(args, 'no_overloads', False) and language(path) == 'python'
        if diff:
            if bindings:
                matches = [s for s in symbols if s.get('kind') == 'assignment' and s['name'] in bindings]
            else:
                matches = [s for s in symbols if s['name'] == focus_name or s['name'].endswith('.' + focus_name)]
            if skip_overloads:
                matches = [s for s in matches if not python_overload(lines, s)]
            if not matches:
                print(f'{display(path)}: missing {focus_name}', file=sys.stderr)
                return 1
            if len(matches) != 1:
                raise ValueError(f'{display(path)}: ambiguous definition {focus_name}')
            item = matches[0]
            if item.get('incomplete'):
                raise ValueError(f'{display(path)}: incomplete definition {focus_name}')
            start, end = item['start'], item['end']
            # Bound the worst case for matching highly repetitive source.
            if end - start + 1 > 4096:
                raise ValueError(f'{display(path)}: definition exceeds 4096 lines for --diff')
            rows.append(dict(path=path, start=start, end=end, name=item['name'], lines=lines[start - 1:end]))
            continue
        if grep is not None and language(path) != 'python':
            # Tree-sitter needs original bytes. Exclude the CR of CRLF only
            # after parsing, and preserve a final CR without a newline.
            for i in range(len(lines) - 1):
                lines[i] = lines[i].removesuffix('\r')
        chosen = {}
        for item in symbols:
            name = item['name']
            if focus:
                if item.get('kind') == 'assignment':
                    matches = [name + '='] if name in bindings else []
                else:
                    matches = [key for key in names if name == key or name.endswith('.' + key)]
                    if patterns:
                        matches.extend(key for key, hit in patterns.items() if hit(name))
                if not matches:
                    continue
                chosen[id(item)] = item
                if skip_overloads and python_overload(lines, item):
                    continue
                found.update(matches)
                total_rows += 1
                if per_name:
                    eligible = [key for key in matches if remaining[key]]
                    for key in eligible:
                        remaining[key] -= 1
                    show = bool(eligible) and len(sample) < args.limit
                else:
                    show = total_rows <= args.limit
                if show and len(names) > 1:
                    shown_names.update(matches)
                if not save and (counting or not show):
                    continue
                if not locations and not signatures:
                    item['source'] = '\n'.join(lines[item['start'] - 1:item['end']])
            else:
                if filters:
                    folded = name.casefold()
                    if not any(term in folded for term in filters):
                        continue
                total_rows += 1
                if counting and not save:
                    continue
            decorated = bool(decorators) and item.pop('_expand', False)
            if locations:
                item = {k: v for k, v in item.items() if k in ('name', 'start', 'end', 'incomplete')}
            if (expand and (save or args.skip < total_rows <= args.skip + args.limit)
                    and (decorated or name in expanded_names or name.endswith(suffixes))):
                item['source'] = '\n'.join(lines[item['start'] - 1:item['end']])
            if grep is not None:
                matches = (n for n in range(item['start'], item['end'] + 1) if grep.search(lines[n - 1]))
                if args.locations:
                    item['lines'] = list(matches)
                elif args.context:
                    item['blocks'] = grep_blocks(path, item['start'], item['end'], lines, matches, args.context)
                else:
                    item['matches'] = [dict(line=n, text=lines[n - 1]) for n in matches]
            rows.append(dict(path=path, **item))
            if per_name and show:
                sample.append(rows[-1])
        if focus and args.refs:
            expr = dollar if language(path) in ('javascript', 'typescript', 'tsx', 'java') else pattern
            limit = sys.maxsize if save else 0 if counting else args.refs
            before = len(refs)
            count, last = collect_references(path, lines, symbols, chosen, expr, refs, limit,
                                             locations or ref_context)
            total_refs += count
            if ref_context and before < len(refs):
                if last is None:
                    last = len(lines) - (lines[-1] == '')
                numbers = [ref['line'] for ref in refs[before:]]
                blocks = grep_blocks(path, 1, last, lines, numbers, ref_context, chosen.values())
                all_windows.extend(blocks)
                if len(refs) <= args.refs:
                    windows.extend(blocks)
                elif before < args.refs:
                    # With --save only one file can straddle the visible reference limit.
                    cut = args.refs - before
                    windows.extend(grep_blocks(path, 1, numbers[cut] - 1, lines, numbers[:cut],
                                               ref_context, chosen.values()))
        if not focus and not save and not counting and len(rows) > args.limit + args.skip:
            break
    batch.flush()
    if diff:
        return focus_diff(args, rows)
    single = len(args.paths) == 1 and (git is not None or os.path.isfile(args.paths[0]))
    offset = 0 if focus else args.skip
    shown = sample if per_name else rows[offset:offset + args.limit]
    field = 'definitions' if focus else 'symbols'
    if counting:
        result = {field: total_rows}
        if focus and args.refs:
            result['references'] = total_refs
        text = [', '.join(f'{n} {key[:-1] if n == 1 else key}' for key, n in result.items())
                if focus else str(total_rows)]
    else:
        result = {field: shown}
        page_refs = refs[:args.refs] if focus else []
        text = [] if getattr(args, 'json', False) else list(
            tree_lines(shown, single) if tree else render(shown, page_refs, single, windows, outline=not focus))
        if focus:
            result['references'] = page_refs
            if ref_context:
                result['reference_windows'] = windows
            for key, count in [('definitions', total_rows), ('references', total_refs)]:
                extra = count - len(result[key])
                if extra:
                    result['more_' + key] = extra
                    text.append(f'+{extra} {key}')
        elif len(rows) > offset + args.limit:
            result['next'] = offset + args.limit
            text.append(f"+ -s {result['next']}")
    if focus:
        if 'more_definitions' in result and len(names) > 1:
            omitted = [key for key in names if key in found and key not in shown_names]
            if omitted:
                result['omitted_names'] = omitted
                text.append('omitted: ' + ','.join(omitted))
        missing = [key for key in names if key not in found]
        if missing:
            result['missing'] = missing
            text.append('missing: ' + ','.join(missing))
    if errors:
        result.update(partial=True, errors=[f'{path}: {message}' for path, message in errors])
    raw = {field: rows}
    if focus:
        raw['references'] = refs
        if ref_context:
            raw['reference_windows'] = all_windows
    raw.update({key: result[key] for key in ('missing', 'partial', 'errors') if key in result})
    if not plain_output(args, plain_budget, result, text):
        from cops import emit
        emit(args, result, text, raw=raw, end='\n' if text else '')
    if errors:
        raise ValueError(source_errors(errors))
    return 0 if (total_rows if counting else shown) and 'missing' not in result else 1
