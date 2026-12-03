"""Read named Python definitions without importing the inspected program."""

from pathlib import Path
import sys

from cops import CopsError, emit, output_flags


def add_symbol(commands):
    p = commands.add_parser('symbol', description='read Python function, method or class bodies by name')
    p.add_argument('names', metavar='NAME[,NAME...]')
    p.add_argument('files', nargs='+', metavar='FILE')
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


def definitions(path, names):
    import ast
    import tokenize

    if not Path(path).is_file():
        raise OSError(f'{path}: expected a regular file')
    with tokenize.open(path) as stream:
        text = stream.read()
    tree = ast.parse(text, filename=path)
    lines = text.split('\n')
    stack = [(tree, '')]
    matches = []
    while stack:
        node, parent = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            parent = parent + '.' + node.name if parent else node.name
            if parent in names or node.name in names:
                start = decorator_start(node, lines, text)
                end = node.end_lineno
                matches.append(dict(path=path, name=parent, start=start, end=end,
                                    source='\n'.join(lines[start - 1:end])))
        # Expressions cannot contain another named function or class definition.
        if not isinstance(node, ast.expr):
            stack.extend((child, parent) for child in ast.iter_child_nodes(node))
    return sorted(matches, key=lambda row: row['start'])


def symbol(args):
    names = dict.fromkeys(args.names.split(','))
    if not all(all(part.isidentifier() for part in name.split('.')) for name in names):
        raise CopsError('expected comma-separated Python names such as Parser.read,parse')
    rows, errors, found = [], [], set()
    for path in dict.fromkeys(args.files):
        try:
            matches = definitions(path, names)
        except (OSError, UnicodeError, SyntaxError, ValueError, RecursionError) as error:
            if isinstance(error, SyntaxError):
                errors.append(f'{path}:{error.lineno or 1}: {error.msg}')
            else:
                errors.append(str(error))
            continue
        rows.extend(matches)
        for row in matches:
            found.update((row['name'], row['name'].rsplit('.', 1)[-1]))

    missing = [name for name in names if name not in found]
    result = dict(definitions=rows)
    if missing:
        result['missing'] = missing
    if errors:
        result['errors'] = errors
    if getattr(args, 'save', None):
        target = Path(args.save).expanduser().resolve()
        if any(Path(p).resolve() == target for p in args.files):
            raise CopsError('--save must not overwrite an input file')

    # Text is for inspection. Keep large classes recoverable by exact source range.
    import shlex
    shown = []
    budget = 4800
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
            hint = f"\n... sed -n '{row['start']},{row['end']}p' -- {shlex.quote(row['path'])}"
            body = body[:max(0, budget - len(header) - len(hint) - 2)] + hint
        rendered = header + '\n' + body
        shown.append(rendered)
        budget -= len(rendered) + 1
    if rows or getattr(args, 'json', False) or getattr(args, 'save', None):
        emit(args, result, shown)
    if errors:
        raise CopsError('\n'.join(errors))
    if missing:
        if rows and not getattr(args, 'json', False):
            print('missing: ' + ','.join(missing), file=sys.stderr)
        return 1
    return 0
