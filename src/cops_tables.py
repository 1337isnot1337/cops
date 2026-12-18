"""Inspect JSON structure and project bounded rows from arrays and JSON Lines."""
import json
from pathlib import Path

from cops import CopsError, MAX_JSON_BYTES, bounded, emit, output_flags, positive_int, read_json, select

BLOCK_SIZE = 65536


def add_tables(sub):
    for name, help_text, action in [
        ('shape', 'JSON keys, types and lengths without scalar values', shape),
        ('rows', 'project columns from JSON arrays or JSONL logs, first or last records', rows),
        ('tally', 'count filtered JSON or JSONL records, optionally grouped by a field', tally),
    ]:
        p = sub.add_parser(name, help=help_text)
        p.add_argument('path', metavar='FILE')
        if name == 'shape':
            p.add_argument('field', nargs='?', metavar='FIELD', help='dot path to inspect')
        else:
            if name == 'tally':
                p.add_argument('group', nargs='?', metavar='COLUMN', help='count values at this dot path')
            else:
                p.add_argument('fields', nargs='+', metavar='COLUMN', help='dot paths within each row')
                p.add_argument('-c', '--count', action='store_true',
                               help='scan all records and include the exact number matching the filters')
            p.add_argument('-p', '--path', dest='field', metavar='FIELD', help='dot path to array in JSON')
            p.add_argument('-w', '--where', action='append', default=[], metavar='KEY=VALUE',
                           help='match scalar text exactly, repeat to require all filters')
            p.add_argument('--chars', type=positive_int, default=200, help='preview characters per cell (default 200)')
        p.add_argument('-n', '--limit', type=positive_int, default=12, help='maximum displayed entries (default 12)')
        if name != 'tally':
            p.add_argument('-t', '--tail', action='store_true', help='sample or project from the end')
        p.add_argument('--jsonl', action='store_true', help='read JSON Lines (automatic for .jsonl and .ndjson)')
        output_flags(p)
        p.set_defaults(handler=action)


def is_log(args):
    return args.jsonl or args.path.lower().endswith(('.jsonl', '.ndjson'))


def input_path(args):
    path = Path(args.path).expanduser().absolute()
    if not path.is_file():
        raise CopsError(f'{path}: expected a regular file')
    return path


def _finish_line(pending, part, reverse=False):
    """Join a split line once and release its blocks before yielding to the parser."""
    if not pending:
        return part
    pending.append(part)
    if reverse:
        pending.reverse()
    line = b''.join(pending)
    pending.clear()
    return line


def reverse_lines(f):
    """Yield (byte offset, line) from the end without reading earlier blocks."""
    pos = f.seek(0, 2)
    pending = []
    while pos:
        size = min(BLOCK_SIZE, pos)
        pos -= size
        f.seek(pos)
        data = f.read(size)
        if len(data) != size:
            raise CopsError('file changed while reading its tail')
        end = size
        while (at := data.rfind(b'\n', 0, end)) >= 0:
            yield pos + at + 1, _finish_line(pending, data[at+1:end], reverse=True)
            end = at
        pending.append(data[:end])
        if len(pending) > MAX_JSON_BYTES // BLOCK_SIZE + 1:
            raise CopsError('JSON Lines record exceeds 32 MiB')
    yield 0, _finish_line(pending, b'', reverse=True)


def log_rows(f, tail):
    if tail:
        yield from reverse_lines(f)
        return

    offset = f.tell()
    limit = MAX_JSON_BYTES + 2
    chunk = min(BLOCK_SIZE, limit)
    pending = []
    while part := f.readline(chunk):
        size = len(part)
        while len(part) == chunk and size < limit and not part.endswith(b'\n'):
            pending.append(part)
            part = f.readline(min(chunk, limit - size))
            size += len(part)
        yield offset, _finish_line(pending, part.removesuffix(b'\n'))
        offset += size


def records(path, tail):
    with path.open('rb') as f:
        for offset, line in log_rows(f, tail):
            if len(line) > MAX_JSON_BYTES:
                raise CopsError(f'{path} byte {offset}: JSON Lines record exceeds 32 MiB')
            if line and not line.isspace():
                try:
                    yield json.loads(line)
                except (ValueError, RecursionError) as error:
                    raise CopsError(f'{path} byte {offset}: {error}') from error
            del line


def at(value, field):
    if field is None:
        return value
    try:
        return select(value, field)
    except (IndexError, KeyError):
        raise CopsError(f'missing field: {field}') from None


def describe(value):
    kind = {dict: 'object', list: 'array', str: 'string', int: 'number', float: 'number',
            bool: 'boolean', type(None): 'null'}[type(value)]
    row = {'type': kind}
    if isinstance(value, (dict, list, str)):
        row['length'] = len(value)
    return row


def label(info):
    return info['type'] + (f"[{info['length']}]" if 'length' in info else '')


def shape(args):
    path = input_path(args)
    result = {'file': str(path), 'field': args.field}
    if is_log(args):
        iterator = records(path, args.tail)
        try:
            value = next(iterator)
        except StopIteration:
            raise CopsError('empty JSON Lines input') from None
        finally:
            iterator.close()
        result['record'] = 'last' if args.tail else 'first'
    else:
        value = read_json(path)
    value = at(value, args.field)
    result.update(describe(value))
    heading = (result['record'] + ' ' if 'record' in result else '') + label(result)
    if isinstance(value, list) and value:
        value = value[-1] if args.tail else value[0]
        result['sample'] = describe(value)
        heading += (' last ' if args.tail else ' first ') + label(result['sample'])
    lines = [heading]
    raw = None
    if isinstance(value, dict):
        keys = list(value)
        visible = keys[-args.limit:] if args.tail else keys[:args.limit]
        result['fields'] = {k: describe(value[k]) for k in visible}
        result['more'] = len(value) - len(visible)
        for k, info in result['fields'].items():
            name = k if k and k.isprintable() and not any(c.isspace() for c in k) else json.dumps(k, ensure_ascii=False)
            lines.append(name + ' ' + label(info))
        if result['more']:
            lines.append(f"+{result['more']}")
        if getattr(args, 'save', None):
            raw = dict(result, fields={k: describe(v) for k, v in value.items()}, more=0)
    emit(args, result, lines, raw=raw)
    return 0


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def matches(item, filters):
    for key, wanted in filters:
        try:
            value = select(item, key)
        except (KeyError, IndexError):
            return False
        if isinstance(value, (list, dict)) or (value if isinstance(value, str) else compact(value)) != wanted:
            return False
    return True


ASCII_PRINTABLE = bytes(range(32, 127))


def printable(value):
    if len(value) <= BLOCK_SIZE or not value.isascii():
        return value.isprintable()
    # Large unbroken log fields need only a scan for ASCII control bytes.
    return all(not value[i:i + BLOCK_SIZE].encode().translate(None, ASCII_PRINTABLE)
               for i in range(0, len(value), BLOCK_SIZE))


def cell(value, chars=None):
    if (isinstance(value, str) and value and not value[0].isspace() and not value[-1].isspace()
            and printable(value) and value not in ('?', 'null')):
        text = value
    else:
        # Quoting depends on the entire value, but each input character
        # contributes at least one character to its JSON representation.
        text = compact(value[:chars] if isinstance(value, str) else value)
    return text[:chars] + '…' if chars is not None and len(text) > chars else text


def table_input(args, path, tail=False):
    filters = []
    for test in args.where:
        key, sep, wanted = test.partition('=')
        if not sep or not key:
            raise CopsError('expected KEY=VALUE for each --where')
        filters.append((key, wanted))
    if is_log(args):
        if args.field is not None:
            raise CopsError('use column paths within each JSON Lines record instead of --path')
        source = records(path, tail)
    else:
        array = at(read_json(path), args.field)
        if not isinstance(array, list):
            raise CopsError('expected a JSON array; use -p FIELD for a nested array')
        source = reversed(array) if tail else iter(array)
    return source, filters


def rows(args):
    path = input_path(args)
    source, filters = table_input(args, path, args.tail)
    columns = list(dict.fromkeys(args.fields))
    # A log page can span many very large records. Only a full export needs
    # the unabridged values. SSH workers receive the export flag separately.
    full = [] if getattr(args, 'save', None) or getattr(args, '_full_output', False) else None
    as_json = getattr(args, 'json', False)
    selected, lines, more, total = [], [], False, 0
    try:
        for item in source:
            if not matches(item, filters):
                continue
            total += 1
            if total > args.limit:
                more = True
                if args.count:
                    continue
                break
            row = {}
            for field in columns:
                try:
                    row[field] = select(item, field)
                except (KeyError, IndexError):
                    pass
            if full is not None:
                full.append(row)
            if as_json:
                selected.append({k: bounded(v, args.chars) for k, v in row.items()})
            else:
                lines.append('\t'.join(cell(row[key], args.chars) if key in row else '?' for key in columns))
            # Release the previous projection before reading another large record.
            del row, item
    finally:
        if is_log(args):
            source.close()
    if args.tail:
        selected.reverse()
        lines.reverse()
        if full is not None:
            full.reverse()
    result = dict(file=str(path), columns=columns, rows=selected, more=more)
    if lines:
        lines.insert(0, '\t'.join(map(cell, columns)))
    if more and not as_json:
        lines.insert(1 if args.tail else len(lines), '...')
    if args.count:
        result['total'] = total
        lines.insert(0, f"{total} {'row' if total == 1 else 'rows'}")
    raw = dict(result, rows=full) if full is not None else None
    emit(args, result, lines, raw=raw, end='\n' if lines else '')
    return 0 if total else 1


def group_key(item, field):
    try:
        value = select(item, field)
    except (KeyError, IndexError):
        return '<missing>'
    if isinstance(value, dict):
        return '<object>'
    if isinstance(value, list):
        return '<array>'
    # Canonical JSON keeps true, 1, 1.0, "1", null and missing distinct.
    return compact(value)


def tally(args):
    path = input_path(args)
    source, filters = table_input(args, path)
    total, counts = 0, {}
    try:
        for item in source:
            if not matches(item, filters):
                continue
            total += 1
            if args.group is not None:
                key = group_key(item, args.group)
                counts[key] = counts.get(key, 0) + 1
    finally:
        if is_log(args):
            source.close()
    result = dict(file=str(path), total=total)
    if args.group is None:
        emit(args, result, [str(total)])
        return 0

    def entry(key, clip):
        row = {'count': counts[key]}
        if key.startswith('<'):
            row['type'] = key[1:-1]
        else:
            value = json.loads(key)
            row['value'] = bounded(value, args.chars) if clip else value
        return row

    # Stable ordering breaks ties by first encounter. Only --save needs all rows.
    keys = sorted(counts, key=counts.get, reverse=True)
    visible = keys[:args.limit]
    result.update(field=args.group, groups=[entry(k, True) for k in visible], more=len(keys) - len(visible))
    lines = [f"{total} {'row' if total == 1 else 'rows'}"]
    for key in visible:
        label = key if len(key) <= args.chars else key[:args.chars] + '…'
        lines.append(f'{counts[key]}\t{label}')
    if result['more']:
        lines.append(f"+{result['more']} {'group' if result['more'] == 1 else 'groups'}")
    raw = None
    if getattr(args, 'save', None):
        raw = dict(result, groups=[entry(k, False) for k in keys], more=0)
    emit(args, result, lines, raw=raw)
    return 0
