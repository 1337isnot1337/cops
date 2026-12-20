"""Retrieve Markdown sections by heading, in document order."""
import os
from pathlib import Path
import sys

from cops import CopsError, emit


def sections(text, last):
    local = str(Path(__file__).resolve().parents[1] / 'build/grammars')
    sys.path.insert(0, local)
    try:
        from markdown_it import MarkdownIt
    except ImportError as error:
        root = Path(__file__).resolve().parents[1]
        raise CopsError(f'Markdown parser unavailable. Run python3 native/install_parsers.py in {root}') from error
    finally:
        sys.path.remove(local)
    # The CommonMark block parser handles fenced examples, setext underlines,
    # HTML blocks and container nesting. Inline rendering is unnecessary.
    tokens = MarkdownIt('commonmark').disable('inline').parse(text)
    rows, stack = [], []
    for i, token in enumerate(tokens):
        if token.type != 'heading_open' or token.level:
            continue
        level, first = int(token.tag[1:]), token.map[0] + 1
        while stack and stack[-1]['level'] >= level:
            stack.pop()['last'] = first - 1
        title = ' '.join(tokens[i + 1].content.split())
        row = dict(heading=title, level=level, first=first, last=last)
        rows.append(row)
        stack.append(row)
    return rows


def section(args):
    from cops_symbol import is_git_path
    if args.git and is_git_path(args.file):
        path = args.file
        try:
            captured = getattr(args, 'source_candidates', None)
            if captured is None:
                from cops_lookup import read_git_blobs
                data = read_git_blobs(1, lambda blobs: blobs.source(path))
            else:
                # One path and one blob. Only the name and final terminator frame the data.
                name, _, body = captured.partition(b'\0')
                if os.fsdecode(name) != path or not body.endswith(b'\0'):
                    raise ValueError('invalid Git snapshot')
                data = body[:-1]
            text = data.decode('utf-8-sig').replace('\r\n', '\n').replace('\r', '\n')
        except (CopsError, ValueError) as error:
            raise CopsError(f'{path}: {error}') from None
    else:
        path = Path(args.file).expanduser().absolute()
        if not path.is_file():
            raise CopsError(f'{path}: expected a regular file')
        text = path.read_text(encoding='utf-8-sig')
    lines = text.removesuffix('\n').split('\n')
    headings = sections(text, len(lines))
    result = dict(file=str(path))
    rendered, missing = [], []
    if args.titles:
        selected = set()
        for title in dict.fromkeys(args.titles):
            key = ' '.join(title.split()).casefold()
            if not key:
                raise CopsError('expected a nonempty heading')
            matches = [r for r in headings if key in r['heading'].casefold()]
            exact = [r for r in matches if key == r['heading'].casefold()]
            if not matches:
                missing.append(title)
            selected.update(r['first'] for r in exact or matches)
        headings = [row for row in headings if row['first'] in selected]
    if not args.titles or args.locations or args.tree:
        result['sections'] = headings
        for row in headings:
            if args.tree:
                rendered.append('  ' * (row['level'] - 1) + row['heading'])
            else:
                rendered.append(f"{row['first']}-{row['last']} {'#' * row['level']} {row['heading']}")
    else:
        rows = result['sections'] = []
        for row in headings:
            first, last = row['first'], row['last']
            if rows and first <= rows[-1]['last']:
                continue
            body = '\n'.join(lines[first - 1:last])
            rows.append(dict(row, source=body))
            rendered.append(f'@@{first}-{last}\n{body}')
    if missing:
        result['missing'] = missing
        rendered.append('missing: ' + ', '.join(missing))
    emit(args, result, rendered, end='\n' if rendered else '')
    return 0 if result['sections'] and not missing else 1
