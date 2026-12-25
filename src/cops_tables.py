"""Inspect JSON structure and project bounded rows from arrays and JSON Lines."""
import json
from pathlib import Path

from cops import CopsError, MAX_JSON_BYTES, bounded, emit, open_input, output_flags, positive_int, read_json, select

BLOCK_SIZE = 65536


def add_tables(sub):
    for name, help_text, action in [
        ('shape', 'JSON keys, types and lengths without scalar values', shape),
        ('rows', 'project columns from JSON arrays or JSONL logs, first or last records', rows),
        ('tally', 'count filtered JSON or JSONL records, optionally grouped by a field', tally),
        ('stats', 'count, sum, minimum and maximum of numeric JSON or JSONL columns', stats),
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
                if name == 'stats':
                    p.add_argument('-f', '--also', action='append', default=[], metavar='FILE',
                                   help='pool rows from another file, repeatable')
                    p.add_argument('-g', '--group', metavar='FIELD', help='group by this dot path')
                    p.add_argument('-s', '--sum', action='store_true', help='show only sums in text output')
                else:
                    p.add_argument('-b', '--bare', action='store_true', help='omit column headings in text output')
                    p.add_argument('-c', '--count', action='store_true',
                                   help='scan all records and include the exact number matching the filters')
            p.add_argument('-p', '--path', dest='field', metavar='FIELD', help='dot path to array in JSON')
            p.add_argument('-w', '--where', action='append', default=[], metavar='KEY=VALUE',
                           help='match scalar text exactly, repeat to require all filters')
            p.add_argument('--chars', type=positive_int, default=200, help='preview characters per cell (default 200)')
        p.add_argument('-n', '--limit', type=positive_int, default=12, help='maximum displayed entries (default 12)')
        if name in ('shape', 'rows'):
            p.add_argument('-t', '--tail', action='store_true', help='sample or project from the end')
        p.add_argument('--jsonl', action='store_true', help='read JSON Lines (automatic for .jsonl and .ndjson, including .gz)')
        output_flags(p)
        p.set_defaults(handler=action)


def is_log(args, path=None):
    return args.jsonl or str(path or args.path).lower().removesuffix('.gz').endswith(('.jsonl', '.ndjson'))


def forward_tail(args):
    # Backwards seeks would repeatedly inflate the same prefix.
    return args.tail and is_log(args) and args.path.lower().endswith('.gz')


def input_path(name):
    path = Path(name).expanduser().absolute()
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
    with open_input(path) as f:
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
    path = input_path(args.path)
    result = {'file': str(path), 'field': args.field}
    if is_log(args):
        scan = forward_tail(args)
        iterator = records(path, args.tail and not scan)
        try:
            value = next(iterator)
            if scan:
                for value in iterator:
                    pass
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


# json.dumps would build a new encoder for the group key or filter value of every record.
encode = json.JSONEncoder(ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode


def compact(value):
    return repr(value) if type(value) is int else encode(value)


def name_non_finite(item, number, fields):
    """JSON has no NaN or infinity. Name the record and field holding one. Count from the end if number < 0."""
    for field in fields:
        try:
            compact(select(item, field))
        except (KeyError, IndexError):
            pass
        except ValueError:
            place = f'record {number}' if number > 0 else f'record {-number} from the end'
            raise CopsError(f'{place} field {field!r}: non-finite number') from None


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
    if is_log(args, path):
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
    path = input_path(args.path)
    scan = forward_tail(args)
    source, filters = table_input(args, path, args.tail and not scan)
    columns = list(dict.fromkeys(args.fields))

    def page():
        if not scan:
            return []
        from collections import deque
        from sys import maxsize
        return deque(maxlen=min(args.limit, maxsize))

    # A log page can span many very large records. Only a full export needs
    # the unabridged values. SSH workers receive the export flag separately.
    full = page() if getattr(args, 'save', None) or getattr(args, '_full_output', False) else None
    as_json = getattr(args, 'json', False)
    display, total = page(), 0
    number, step = 0, -1 if args.tail and not scan else 1
    try:
        for item in source:
            number += step
            if not matches(item, filters):
                continue
            total += 1
            if total > args.limit and not scan:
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
                display.append({k: bounded(v, args.chars) for k, v in row.items()})
            else:
                display.append('\t'.join(cell(row[key], args.chars) if key in row else '?' for key in columns))
            # Release the previous projection before reading another large record.
            del row, item
    except ValueError:
        name_non_finite(item, number, [key for key, _ in filters] + columns)
        raise
    finally:
        if is_log(args):
            source.close()
    if scan:
        display = list(display)
        if full is not None:
            full = list(full)
    elif args.tail:
        display.reverse()
        if full is not None:
            full.reverse()
    selected, lines = (display, []) if as_json else ([], display)
    more = total > args.limit
    result = dict(file=str(path), columns=columns, rows=selected, more=more)
    if more and not as_json:
        lines.insert(0 if args.tail else len(lines), '...')
    if lines and not args.bare:
        lines.insert(0, '\t'.join(map(cell, columns)))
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


def group_entry(key, count, chars=None):
    row = {'count': count}
    if key.startswith('<'):
        row['type'] = key[1:-1]
    else:
        value = json.loads(key)
        row['value'] = bounded(value, chars) if chars is not None else value
    return row


def tally(args):
    path = input_path(args.path)
    source, filters = table_input(args, path)
    total, counts = 0, {}
    try:
        for number, item in enumerate(source, 1):
            if not matches(item, filters):
                continue
            total += 1
            if args.group is not None:
                key = group_key(item, args.group)
                counts[key] = counts.get(key, 0) + 1
    except ValueError:
        name_non_finite(item, number, [key for key, _ in filters] + [args.group] * (args.group is not None))
        raise
    finally:
        if is_log(args):
            source.close()
    result = dict(file=str(path), total=total)
    if args.group is None:
        emit(args, result, [str(total)])
        return 0

    # Stable ordering breaks ties by first encounter. Only --save needs all rows.
    keys = sorted(counts, key=counts.get, reverse=True)
    visible = keys[:args.limit]
    result.update(field=args.group, groups=[group_entry(k, counts[k], args.chars) for k in visible],
                  more=len(keys) - len(visible))
    lines = [f"{total} {'row' if total == 1 else 'rows'}"]
    for key in visible:
        label = key if len(key) <= args.chars else key[:args.chars] + '…'
        lines.append(f'{counts[key]}\t{label}')
    if result['more']:
        lines.append(f"+{result['more']} {'group' if result['more'] == 1 else 'groups'}")
    raw = None
    if getattr(args, 'save', None):
        raw = dict(result, groups=[group_entry(k, counts[k]) for k in keys], more=0)
    emit(args, result, lines, raw=raw)
    return 0


def stats(args):
    from math import isfinite

    from cops import check_search_output

    paths = [input_path(name) for name in [args.path, *args.also]]
    check_search_output(args, paths, '', True)
    columns = list(dict.fromkeys(args.fields))

    def empty():
        return {field: dict(count=0, sum=0, min=None, max=None) for field in columns}

    grouped = args.group is not None
    groups = {} if grouped else {None: empty()}
    total = 0

    def consume(path):
        nonlocal total
        source, filters = table_input(args, path)
        try:
            for number, item in enumerate(source, 1):
                if not matches(item, filters):
                    continue
                total += 1
                key = group_key(item, args.group) if grouped else None
                if key not in groups:
                    groups[key] = empty()
                for field, col in groups[key].items():
                    try:
                        value = select(item, field)
                    except (KeyError, IndexError):
                        raise CopsError(f'record {number}: missing field {field!r}') from None
                    if type(value) not in (int, float):
                        kind = describe(value)['type']
                        raise CopsError(f'record {number} field {field!r}: expected a number, got {kind}')
                    if isinstance(value, float) and not isfinite(value):
                        raise CopsError(f'record {number} field {field!r}: non-finite number')
                    try:
                        col['sum'] += value
                        if isinstance(col['sum'], float) and not isfinite(col['sum']):
                            raise OverflowError
                    except OverflowError:
                        raise CopsError(f'record {number} field {field!r}: sum overflow') from None
                    if not col['count'] or value < col['min']:
                        col['min'] = value
                    if not col['count'] or value > col['max']:
                        col['max'] = value
                    col['count'] += 1
        except ValueError:
            name_non_finite(item, number, [key for key, _ in filters] + [args.group] * grouped)
            raise
        finally:
            if is_log(args, path):
                source.close()

    for path in paths:
        try:
            consume(path)
        except CopsError as exc:
            if len(paths) == 1:
                raise
            raise CopsError(f'{path}: {exc}') from exc
    result = dict(file=str(paths[0])) if len(paths) == 1 else dict(files=list(map(str, paths)))
    result['total'] = total
    raw = None
    if grouped:
        # Every matching record contributes exactly once to each column.
        def count(key):
            return groups[key][columns[0]]['count']

        def entry(key, chars=None):
            return dict(group_entry(key, count(key), chars), columns=groups[key])

        keys = sorted(groups, key=count, reverse=True)
        visible = keys[:args.limit]
        result.update(field=args.group, groups=[entry(k, args.chars) for k in visible], more=len(keys) - len(visible))
        if getattr(args, 'save', None) or getattr(args, '_full_output', False):
            raw = dict(result, groups=[entry(k) for k in keys], more=0)
    else:
        visible = [None]
        result['columns'] = groups[None]

    heading = (cell(args.group) + '\t' if grouped else '')
    if args.sum:
        lines = [heading + '\t'.join(map(cell, columns))] if len(columns) > 1 else []
    else:
        lines = [heading + 'column\tcount\tsum\tmin\tmax']
    for key in visible:
        prefix = ''
        if grouped:
            prefix = (key if len(key) <= args.chars else key[:args.chars] + '…') + '\t'
        if args.sum:
            lines.append(prefix + '\t'.join(compact(col['sum']) for col in groups[key].values()))
            continue
        for field, col in groups[key].items():
            lines.append(prefix + cell(field) + '\t' + '\t'.join(map(compact, col.values())))
    if result.get('more'):
        lines.append(f"+{result['more']} {'group' if result['more'] == 1 else 'groups'}")
    emit(args, result, lines, raw=raw)
    return 0
