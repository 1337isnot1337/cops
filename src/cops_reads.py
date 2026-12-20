"""Short, read-only commands for source text, Git objects, and HTTP response codes."""

import argparse
import codecs
from collections import deque
from contextlib import contextmanager, ExitStack
from itertools import chain, groupby, islice
import json
import os
from pathlib import Path
import signal
import subprocess
import sys

from cops import (CopsError, emit, emit_search, gzip_input, open_input, output_flags, page_number, positive_float,
                  positive_int, run, skip_line_blocks, slice_lines, stderr_file)


def add_peek(commands):
    p = commands.add_parser('peek', help='head and tail of files or stdin')
    p.add_argument('files', nargs='*', metavar='FILE', help='files (.gz accepted), default stdin')
    p.add_argument('-n', '--head', type=page_number, default=3, metavar='N', help='first N lines (default 3)')
    p.add_argument('-t', '--tail', type=page_number, default=3, metavar='N', help='last N lines (default 3)')
    p.add_argument('-W', '--width', type=positive_int, default=160, metavar='N',
                   help='clip text lines after N characters (default 160), JSON retains selected lines')
    output_flags(p)
    p.set_defaults(handler=peek)


def add_reads(commands):
    from cops_inspect import search_scope_options
    p = commands.add_parser('match', help='matches by path')
    p.add_argument('pattern', help='ripgrep search pattern')
    p.add_argument('-F', '--fixed-strings', action='store_true', help='search for literal text')
    p.add_argument('-w', '--word-regexp', action='store_true', help='match whole words')
    output = p.add_mutually_exclusive_group()
    output.add_argument('-C', '--context', type=int, metavar='N',
                        help='merge overlapping ranges with N lines before and after each hit')
    output.add_argument('-l', '--locations', action='store_true',
                        help='group matching line numbers as FILE:LINES for windows (114)')
    output.add_argument('-L', '--ranges', action='store_true',
                        help='group consecutive matching lines as FILE:2-8,12 for windows (114)')
    output.add_argument('-f', '--files-with-matches', action='store_true',
                        help='list paths containing a match, counting and paging by file')
    output.add_argument('-W', '--window', type=positive_int, metavar='N',
                        help='show 1-based byte column, N characters before and N from the first hit')
    p.add_argument('-S', '--scope', action='store_true',
                   help='enclosing declarations (-Sl names and ranges, -SC1 one line around each hit)')
    p.add_argument('-c', '--count', action='store_true', help='count every matching line and show one page')
    p.add_argument('-p', '--per-file', type=positive_int, metavar='N',
                   help='take the first N matching lines per file before counting or paging')
    p.add_argument('-t', '--tail', action='store_true',
                   help='take the last matching lines or paths, preserving order')
    p.add_argument('-s', '--skip', type=int, help='skip N matches (from the end with --tail, implies --count)')
    search_scope_options(p)
    p.add_argument('paths', nargs='*', metavar='PATH')
    p.add_argument('-i', '--ignore-case', action='store_true')
    p.add_argument('-n', '--limit', type=page_number, default=20,
                   help='maximum matching lines (default 20, 0 for count only)')
    output_flags(p)
    p.set_defaults(handler=text_match)
    p = commands.add_parser('hits', help='literal counts and samples')
    p.add_argument('terms', metavar='TERM[,TERM...]', help='comma-separated literal strings')
    p.add_argument('paths', nargs='*', metavar='PATH', help='files (.gz accepted), - for stdin or directories (default .)')
    p.add_argument('-n', '--limit', type=page_number, default=1, metavar='N',
                   help='first N matching lines per term (default 1, 0 for counts only)')
    p.add_argument('-t', '--tail', action='store_true', help='last N per term, in input order')
    p.add_argument('-b', '--bare', action='store_true', help='unlabeled counts in term order, including repeats')
    p.add_argument('-i', '--ignore-case', action='store_true', help='case-insensitive matching')
    samples = p.add_mutually_exclusive_group()
    samples.add_argument('-l', '--locations', action='store_true', help='show sample locations for 114 instead of text')
    samples.add_argument('-L', '--ranges', action='store_true',
                         help='merge consecutive sample locations as FILE:2-8,12 for 114')
    samples.add_argument('-W', '--window', type=positive_int, metavar='N',
                         help='show each literal’s first hit on sampled lines with N characters on both sides')
    search_scope_options(p)
    output_flags(p)
    p.set_defaults(handler=hits)
    p = commands.add_parser('lines', help='inclusive line range')
    p.add_argument('file')
    p.add_argument('-t', '--tail', type=positive_int, metavar='N', help='read the last N lines, in file order')
    line_options(p)
    p.set_defaults(handler=file_lines)
    add_peek(commands)
    p = commands.add_parser('fold', help='fold repeated log lines')
    p.add_argument('file', metavar='FILE')
    p.add_argument('ranges', nargs='*', metavar='N[-M]', type=line_range)
    p.add_argument('-n', '--limit', type=positive_int, default=40, help='maximum runs (default 40)')
    output_flags(p)
    p.set_defaults(handler=fold_lines)
    http = commands.add_parser('http', help='HTTP response status')
    p = http.add_subparsers(required=True).add_parser('status', help='GET one URL and show final HTTP status')
    p.add_argument('url')
    p.add_argument('--timeout', type=positive_float, default=15)
    p.add_argument('--effective', action='store_true', help='also print the final URL')
    output_flags(p)
    p.set_defaults(handler=http_status)


def line_options(p):
    p.add_argument('first', nargs='?', type=positive_int, help='single line or start of range (default entire file)')
    p.add_argument('last_line', nargs='?', type=positive_int, metavar='last', help='inclusive end of range')
    p.add_argument('-n', '--number', action='store_true', help='include source line numbers')
    output_flags(p)


def line_bounds(args):
    if args.first is None:
        args.first, args.last_line = 1, sys.maxsize
    elif args.last_line is None:
        args.last_line = args.first
    elif args.first > args.last_line:
        raise CopsError('first line must be at most the last line')


def add_repo_reads(sub):
    p = sub.add_parser('lines', help='read an inclusive line range directly from a Git blob')
    p.add_argument('blob', metavar='REV:PATH')
    line_options(p)
    p.add_argument('-r', '--raw', action='store_true',
                   help='write exact bytes including original line endings, without a preview limit')
    p.set_defaults(handler=blob_lines)
    p = sub.add_parser('last', help='commit hash and subject for a revision')
    p.add_argument('ref', nargs='?', default='HEAD')
    p.add_argument('--full', action='store_true', help='print the full object ID')
    output_flags(p)
    p.set_defaults(handler=last_commit)
    p = sub.add_parser('changed', help='Git diff paths for the worktree, index, or revisions')
    p.add_argument('refs', nargs='*', metavar='REV')
    p.add_argument('--staged', action='store_true')
    p.add_argument('--filter', metavar='STATUS', help='Git diff-filter letters, e.g. U for unmerged')
    output_flags(p)
    p.set_defaults(handler=changed_paths)


def emit_lines(args, lines, *, raw=None, **source):
    rendered = [f'{n}\t{s}' for n, s in enumerate(lines, args.first)] if args.number else lines
    if lines or getattr(args, 'json', False) or getattr(args, 'save', None):
        emit(args, {**source, 'first': args.first, 'lines': lines}, rendered, raw=raw)
    return 0


def line_prefix(stream, width):
    """Drain a physical line, keeping enough UTF-8 for width characters and lookahead."""
    limit = min(4 * (width + 1), sys.maxsize)
    raw = stream.readline(limit)
    if len(raw) == limit and not raw.endswith(b'\n'):
        while chunk := stream.readline(65536):
            if chunk.endswith(b'\n'):
                break
    return raw


def clip_line(text, width):
    if len(text) <= width or len(text) == width + 1 and text.endswith('\r'):
        return text
    return text[:width] + '…'


def stream_edges(blocks, head, tail, width=None):
    """Keep the ends of a pipe or compressed stream. Count the gap in blocks."""
    first, last = [], deque(maxlen=min(tail, sys.maxsize))
    limit = sys.maxsize if width is None else 4 * (width + 1)
    pending = bytearray()
    total = 0
    for block in blocks:
        start = 0
        # Long log records often fill whole blocks without a newline.
        lines = block.count(b'\n') if b'\n' in block else 0
        total += lines
        while lines:
            if len(first) == head and lines > tail:
                # Only the final tail complete rows can survive this block.
                end = len(block)
                for _ in range(tail + 1):
                    end = block.rfind(b'\n', 0, end)
                start = end + 1
                pending.clear()
                lines = tail
                continue
            end = block.index(b'\n', start) + 1
            row = bytes(pending) + block[start:min(end, start + limit - len(pending))]
            (first if len(first) < head else last).append(row)
            pending.clear()
            start = end
            lines -= 1
        # A partial row can span any number of blocks. With no tail we
        # only need to know whether the stream ended mid-row.
        if not tail and len(first) == head:
            limit = 1
        pending.extend(block[start:start + limit - len(pending)])
    if pending:
        total += 1
        (first if len(first) < head else last).append(bytes(pending))
    return total, first, last


def peek_file(args, path, source):
    full = getattr(args, 'json', False) or getattr(args, 'save', None)
    if not path or not source.seekable() or path.name.lower().endswith('.gz'):
        blocks = iter(lambda: source.read(65536), b'')
        total, first, last = stream_edges(blocks, args.head, args.tail, None if full else args.width)
    else:
        read = source.readline if full else lambda: line_prefix(source, args.width)
        first = list(islice(iter(read, b''), min(args.head, sys.maxsize)))
        last = deque(maxlen=min(args.tail, sys.maxsize))
        total = len(first)
        if args.tail:
            start = source.tell()
            skipped = seek_tail(source, args.tail, True)
            if source.tell() > start:
                total = skipped
            else:
                source.seek(start)
        else:
            total += skip_line_blocks(source, sys.maxsize)
        for row in iter(read, b''):
            last.append(row)
            total += 1

    def decode(rows):
        return [row.removesuffix(b'\n').decode('utf-8', 'surrogateescape') for row in rows]

    return dict(path=str(path) if path else '-', total=total, omitted=total - len(first) - len(last),
                head=decode(first), tail=decode(last))


def peek(args):
    from cops import check_search_output
    paths = [Path(name).expanduser() for name in args.files]
    check_search_output(args, paths, '', True)
    files, lines = [], []
    if not paths:
        if sys.stdin.isatty():
            raise CopsError('provide files or pipe text into peek')
        files.append(peek_file(args, None, sys.stdin.buffer))
    for path in paths:
        with open_input(path) as source:
            files.append(peek_file(args, path, source))
    for item in files:
        if len(files) > 1:
            from cops_lookup import display
            lines.append(display(item['path']))
        lines.extend(clip_line(row, args.width) for row in item['head'])
        if item['omitted']:
            lines.append(f"... {item['omitted']} more")
        lines.extend(clip_line(row, args.width) for row in item['tail'])
    emit(args, dict(files=files), lines, end='\n' if lines else '')
    return 0


def seek_tail(source, count, numbered, *, fallback=0):
    """Return skipped lines, or fallback if the caller still needs to filter the tail."""
    if gzip_input(source):
        return fallback
    end = os.fstat(source.fileno()).st_size
    if end <= 65536 or not source.seekable():
        return fallback
    pos, left = end, count
    while pos:
        size = min(pos, 65536)
        pos -= size
        source.seek(pos)
        data = source.read(size)
        if len(data) != size:
            source.seek(0)
            return fallback
        # A final newline terminates the last line without starting a new one.
        if pos + size == end and data.endswith(b'\n'):
            left += 1
        n = data.count(b'\n')
        if n >= left:
            stop = len(data)
            for _ in range(left):
                stop = data.rindex(b'\n', 0, stop)
            offset = pos + stop + 1
            skipped = 0
            if numbered:
                skipped = n - left + 1
                source.seek(0)
                while pos:
                    chunk = source.read(min(pos, 262144))
                    if not chunk:
                        raise CopsError('file changed while reading its tail')
                    skipped += chunk.count(b'\n')
                    pos -= len(chunk)
            source.seek(offset)
            return skipped
        left -= n
    source.seek(0)
    return 0


class _TailGrew(Exception):
    """The suffix acquired additional lines after the backward scan."""


def plain_file(stream, tail=None):
    """Stream text from the current offset to EOF, including a single giant line."""
    from io import TextIOWrapper
    from cops import HUMAN_OUTPUT_CHARS, artifact_preview, new_artifact
    reader = TextIOWrapper(stream, encoding='utf-8', errors='surrogateescape', newline='\n')
    try:
        def chunk():
            nonlocal tail
            text = reader.read(65536)
            if tail is not None and text:
                tail -= text.count('\n')
                if tail < 0 or (not tail and not text.endswith('\n')):
                    raise _TailGrew
            return text if text.isascii() else text.encode('utf-8', 'backslashreplace').decode()

        head = chunk()
        if len(head.removesuffix('\n')) < HUMAN_OUTPUT_CHARS:
            if head:
                print(head.removesuffix('\n'), flush=True)
            return 0
        length = 0
        with new_artifact() as (output, name):
            current = head
            while current:
                following = chunk()
                if not following:
                    # Joining physical lines removes exactly one final LF.
                    current = current.removesuffix('\n')
                output.write(current.encode())
                length += len(current)
                current = following
    finally:
        reader.detach()
    print(artifact_preview(head, length, name), flush=True)
    return 0


@contextmanager
def open_log(path):
    with ExitStack() as stack:
        try:
            source = stack.enter_context(open_input(path))
        except FileNotFoundError:
            from cops_lookup import missing_file
            raise missing_file(path) from None
        yield source


def file_lines(args):
    path = Path(args.file).expanduser()
    if args.tail and args.first is not None:
        raise CopsError('--tail cannot be combined with a positional line range')
    if args.first is None and path.exists() and not path.is_file():
        raise CopsError(f'{path}: expected a regular file')
    with open_log(path) as source:
        numbered = args.number or getattr(args, 'json', False) or getattr(args, 'save', None)
        # A complete scan can legitimately select the whole file (zero skipped).
        skipped = seek_tail(source, args.tail, numbered, fallback=None) if args.tail else 0
        if skipped is not None and args.first is None and not numbered:
            from cops import REMOTE_CHANNEL
            if REMOTE_CHANNEL is None:
                start = source.tell() if args.tail else 0
                try:
                    return plain_file(source, args.tail)
                except _TailGrew:
                    # Reapply the exact line limit to the now longer suffix.
                    source.seek(start)
        if args.tail:
            page = deque(enumerate(source, (skipped or 0) + 1), maxlen=min(sys.maxsize, args.tail))
            args.first = page[0][0] if page else 1
            lines = [s.removesuffix(b'\n').decode('utf-8', 'surrogateescape') for _, s in page]
            return emit_lines(args, lines, file=str(path.absolute()))
        line_bounds(args)
        return emit_lines(args, slice_lines(args, source), file=str(path.absolute()))


def line_range(value):
    first, dash, last = value.partition('-')
    if first.isascii() and first.isdecimal() and int(first) > 0:
        if not dash:
            return int(first), int(first)
        if not last:
            return int(first), None
        if last.isascii() and last.isdecimal() and int(last) >= int(first):
            return int(first), int(last)
    raise argparse.ArgumentTypeError('expected N, N-M or N- with positive, ordered line numbers')


def selected_lines(stream, ranges):
    # Consume the union once in file order, including overlapping ranges only once.
    cursor = 1
    for first, last in sorted(ranges or [(1, None)], key=lambda r: r[0]):
        first = max(first, cursor)
        if last is not None and last < first:
            continue
        cursor += skip_line_blocks(stream, first - cursor)
        chunk = islice(stream, first - cursor, None if last is None else last - cursor + 1)
        yield from enumerate(chunk, first)
        if last is None:
            break
        cursor = last + 1


def fold_lines(args):
    path = Path(args.file).expanduser()
    runs, previous, resume = [], None, None
    with open_log(path) as source:
        for num, raw in selected_lines(source, args.ranges):
            if raw == previous and runs[-1][1] == num - 1:
                runs[-1][1] = num
            elif len(runs) == args.limit:
                resume = num
                break
            else:
                runs.append([num, num, raw.removesuffix(b'\n').decode('utf-8', 'surrogateescape')])
            previous = raw
    lines = [f'{first}-{last}\t{line}' if first != last else f'{first}\t{line}'
             for first, last, line in runs]
    if resume is not None:
        lines.append(f'+{resume}')
    emit(args, {'file': str(path.absolute()), 'runs': runs, 'next': resume}, lines,
         end='\n' if lines else '')
    return 0


def blob_lines(args):
    if ':' not in args.blob or args.blob.startswith('-'):
        raise CopsError('expected REV:PATH')
    if args.raw and (args.number or getattr(args, 'json', False) or getattr(args, 'save', None) is not None):
        raise CopsError('raw Git lines cannot be numbered, saved or rendered as JSON')
    line_bounds(args)
    with stderr_file() as errors, subprocess.Popen(
        ['git', 'cat-file', 'blob', args.blob], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=errors, env={**os.environ, 'GIT_OPTIONAL_LOCKS': '0'},
    ) as proc:
        with proc.stdout:
            if args.raw:
                count = 0
                for line in islice(proc.stdout, args.first - 1, args.last_line):
                    sys.stdout.buffer.write(line)
                    count += 1
                sys.stdout.buffer.flush()
            else:
                lines = slice_lines(args, proc.stdout)
                count = len(lines)
            # Git for Windows cannot signal an intentional short read via
            # SIGPIPE. Drain the pipe in bounded chunks to preserve its status.
            if os.name == 'nt':
                while proc.stdout.read(131072):
                    pass
        code = proc.wait()
        if code and not (-code == getattr(signal, 'SIGPIPE', None) and count == args.last_line - args.first + 1):
            errors.seek(0)
            raise CopsError(errors.read(1200).decode(errors='replace').strip() or f'git exited {code}')
    return 0 if args.raw else emit_lines(args, lines, blob=args.blob)


def rg_text(field, *, path=False):
    if 'text' in field:
        return field['text']
    import base64
    data = base64.b64decode(field['bytes'])
    # File contents may have arbitrary bytes even on a Unicode filesystem.
    return os.fsdecode(data) if path else data.decode('utf-8', 'surrogateescape')


def render_blocks(blocks, single_file):
    previous = None
    for block in blocks:
        path = block['path']
        if not single_file and path != previous:
            yield path if path.isprintable() else json.dumps(path, ensure_ascii=False)
            previous = path
        yield f"@@{block['first']}-{block['last']}:" + ','.join(map(str, block['matches']))
        yield from block['lines']


def add_match(rows, field, path, number, line, match):
    if field == 'ranges':
        if not rows or rows[-1]['path'] != path:
            rows.append(dict(path=path, ranges=[]))
        spans = rows[-1]['ranges']
        if spans and spans[-1][1] == number - 1:
            spans[-1][1] = number
        else:
            spans.append([number, number])
    elif field == 'locations':
        if not rows or rows[-1]['path'] != path:
            rows.append(dict(path=path, lines=[]))
        rows[-1]['lines'].append(number)
    elif field == 'blocks':
        if not rows or path != rows[-1]['path'] or number != rows[-1]['last'] + 1:
            rows.append(dict(path=path, first=number, last=number, matches=[], lines=[]))
        rows[-1]['last'] = number
        rows[-1]['lines'].append(line)
        if match:
            rows[-1]['matches'].append(number)
    else:
        rows.append(dict(path=path, line=number, text=line))


def render_matches(rows, field, single):
    if field == 'blocks':
        yield from render_blocks(rows, single)
        return
    previous = None
    for row in rows:
        path = row['path']
        if field in ('locations', 'ranges'):
            name = path if path.isprintable() else json.dumps(path, ensure_ascii=False)
            if field == 'ranges':
                parts = (str(a) if a == b else f'{a}-{b}' for a, b in row['ranges'])
            else:
                parts = map(str, row['lines'])
            yield name + ':' + ','.join(parts)
        else:
            if not single and path != previous:
                yield path if path.isprintable() else json.dumps(path, ensure_ascii=False)
                previous = path
            column = f"{row['column']}:" if 'column' in row else ''
            yield f"{row['line']}:{column}{row['text']}"


def hit_files(args):
    """Use ripgrep's ignore rules for a tree. Explicit files need only Python."""
    paths = args.paths
    if '-' in paths:
        if paths != ['-'] or args.glob or args.hidden:
            raise CopsError('use - alone for stdin, without --glob or --hidden')
        return paths, False
    # An absolute path may spell the working directory via /var on macOS
    # or a short name on Windows. Resolve each parent once when combining
    # absolute and relative inputs. Keep the original name for display.
    mixed = len({os.path.isabs(path) for path in paths}) > 1
    parents = {}

    def path_key(path):
        p = Path(path)
        if not mixed:
            return p
        parent = p.parent
        if parent not in parents:
            parents[parent] = parent.resolve()
        return parents[parent] / p.name

    named = {}
    for path in paths:
        named.setdefault(path_key(path), path)
    if paths and not args.glob and not args.hidden and not any(Path(p).is_dir() for p in paths):
        return list(named.values()), False
    from cops_inspect import search_scope_args
    cmd = ['rg', '--no-config', '--files', '--null', '--sort=path', *search_scope_args(args)]
    result = run([*cmd, '--', *(paths or ['.'])], check=False, binary=True)
    if result.returncode not in (0, 1) or result.stderr:
        raise CopsError(result.stderr.strip()[:1200] or 'cannot list files with rg')
    found = (os.fsdecode(p) for p in result.stdout.split(b'\0') if p)
    if len(paths) <= 1:
        return list(found), True
    files = {}
    for path in found:
        key = path_key(path)
        files.setdefault(key, named.get(key, path))
    return list(files.values()), True


def hit_line_parts(stream, raw):
    """Continue an oversized physical line without splitting a UTF-8 character."""
    decoder = codecs.getincrementaldecoder('utf-8')('surrogateescape')
    while True:
        end = not raw or raw.endswith(b'\n')
        yield decoder.decode(raw, final=end), end
        if end:
            return
        raw = stream.readline(65536)


def hit_windows(parts, needles, args):
    """Count a term once per line. Keep just its first complete window when requested."""
    radius = args.window if args.limit and args.window else 0
    overlap = max(len(needle) for _, needle in needles) + 2 * radius
    found, spans = set(), []
    carry, length = '', 0
    for text, end in parts:
        base = length - len(carry)
        block = carry + text
        if end:
            block = block.removesuffix('\n').removesuffix('\r')
        length = base + len(block)
        folded = block.casefold() if args.ignore_case else block
        indices = None
        for term, needle in needles:
            if term in found or (i := folded.find(needle)) < 0:
                continue
            if radius:
                j = i + len(needle)
                if len(folded) != len(block):
                    # A single original character can expand, e.g. ß to ss.
                    if indices is None:
                        indices = [k for k, char in enumerate(block) for _ in char.casefold()]
                    i, j = indices[i], indices[j - 1] + 1
                if not end and j + radius >= len(block):
                    continue  # The right edge needs more input.
                a, b = max(0, i - radius), min(len(block), j + radius)
                spans.append((base + a, base + b, block[a:b]))
            found.add(term)
        carry = block[-overlap:]
    pieces, stop = [], 0
    for a, b, text in sorted(spans):
        if b <= stop:
            continue
        if a > stop:
            pieces.append('…')
        pieces.append(text[max(0, stop - a):])
        stop = b
    if spans and stop < length:
        pieces.append('…')
    return found, ''.join(pieces)


def collect_hits(stream, index, args, needles, counts, pages, discovered):
    """Keep samples per term. Yield each matching line once for an optional save."""
    saving = hasattr(args, 'save')
    locations = args.locations or args.ranges
    need_text = not locations and (saving or (args.limit and not args.window))
    offset = 0
    while raw := stream.read(65536):
        if discovered and not offset and b'\0' in raw:
            return
        # Keep split UTF-8 characters and split terms on the same physical line.
        fragment = None
        if not raw.endswith(b'\n'):
            raw += stream.readline(-1 if need_text else 65536)
            if not need_text and not raw.endswith(b'\n'):
                cut = raw.rfind(b'\n') + 1
                raw, fragment = raw[:cut], raw[cut:]
        block = raw.decode('utf-8', 'surrogateescape')
        folded = block.casefold() if args.ignore_case else block
        lines = None
        save = set() if saving else None
        previews = {} if args.window else None
        for term, needle in needles:
            if needle not in folded:
                continue
            if lines is None:
                lines = block.removesuffix('\n').split('\n')
                search = folded.removesuffix('\n').split('\n') if args.ignore_case else lines
            hits = [n for n, line in enumerate(search) if needle in line]
            if saving:
                save.update(hits)
            left = max(0, args.limit - counts[term])
            counts[term] += len(hits)
            if args.limit:
                for n in hits[-args.limit:] if args.tail else hits[:left]:
                    if args.window:
                        if n not in previews:
                            line = lines[n]
                            # Saved rows can be arbitrarily long. Map fold expansions one chunk at a time.
                            pieces = ((line[i:i + 65536], i + 65536 >= len(line))
                                      for i in range(0, len(line), 65536))
                            previews[n] = hit_windows(pieces, needles, args)[1]
                        text = previews[n]
                    else:
                        text = '' if locations else lines[n].removesuffix('\r')
                    pages[term].append((index, offset + n + 1, text))
        if save:
            for n in sorted(save):
                yield offset + n + 1, lines[n].removesuffix('\r')
        offset += block.count('\n')
        if fragment:
            found, text = hit_windows(hit_line_parts(stream, fragment), needles, args)
            offset += 1
            for term in found:
                counts[term] += 1
                if args.limit and (args.tail or counts[term] <= args.limit):
                    pages[term].append((index, offset, text))
            if found and saving:
                yield offset, ''


def saved_hit_locations(matches, ranges):
    """Stream the full set, keeping only one pending range per file."""
    first = last = None
    for number, _ in matches:
        if not ranges:
            yield str(number)
            continue
        if last is None:
            first = number
        elif number != last + 1:
            yield f'[{first},{last}]'
            first = number
        last = number
    if last is not None:
        yield f'[{first},{last}]'


def hits(args):
    """Count lines per literal and take the union of their separate sample pages."""
    from contextlib import nullcontext
    from cops import check_search_output, json_output, render_output
    terms = list(dict.fromkeys(args.terms.split(',')))
    if any(not term or '\n' in term or '\r' in term for term in terms):
        raise CopsError('expected comma-separated nonempty single-line terms')
    paths, walk = hit_files(args)
    needles = [(term, term.casefold() if args.ignore_case else term) for term in terms]
    counts = dict.fromkeys(terms, 0)
    pages = {term: deque(maxlen=min(args.limit, sys.maxsize)) for term in terms}
    field = 'locations' if args.locations or args.ranges else 'matches'
    output = nullcontext((None, None))
    if hasattr(args, 'save'):
        if paths == ['-']:
            dest = Path(args.save).expanduser()
            if dest.exists() and os.path.samestat(dest.stat(), os.fstat(sys.stdin.fileno())):
                raise CopsError('--save must not overwrite an input file')
        else:
            check_search_output(args, paths, '', counts)
        output = json_output(args.save, compressed=hasattr(args, 'save_gz'))

    # Discover inputs before creating the temporary output in the searched tree.
    named = set(args.paths)
    with output as (writer, saved_to):
        if writer:
            writer.write('{"' + field + '":[')
            separator = ''
        for index, path in enumerate(paths):
            source = Path(path)
            discovered = walk and path not in named
            if discovered and source.name.lower().endswith('.gz'):
                continue
            with nullcontext(sys.stdin.buffer) if path == '-' else open_input(source) as stream:
                matches = collect_hits(stream, index, args, needles, counts, pages, discovered)
                if writer and field == 'locations':
                    values = saved_hit_locations(matches, args.ranges)
                    first = next(values, None)
                    if first is not None:
                        key = 'ranges' if args.ranges else 'lines'
                        writer.write(separator + '{"path":' + json.encoder.encode_basestring(path))
                        writer.write(',"' + key + '":[' + first)
                        for value in values:
                            writer.write(',' + value)
                        writer.write(']}')
                        separator = ','
                else:
                    for number, text in matches:
                        writer.write(separator + '{"path":' + json.encoder.encode_basestring(path))
                        writer.write(',"line":%d,"text":%s}' % (number, json.encoder.encode_basestring(text)))
                        separator = ','
        if writer:
            writer.write('],"counts":' + json.dumps(counts, ensure_ascii=False) + '}')

    # The same line can answer several questions. Keep file and line order.
    rows = []
    sample = 'ranges' if args.ranges else field
    for index, number, text in sorted(set(chain.from_iterable(pages.values()))):
        add_match(rows, sample, paths[index], number, text, True)
    result = {'counts': counts, field: rows}

    def label(term):
        if term.isprintable() and not any(ch in term for ch in ' ="'):
            return term
        return json.dumps(term, ensure_ascii=False)

    if args.bare:
        lines = [' '.join(str(counts[k]) for k in args.terms.split(','))]
    else:
        lines = [' '.join(f'{label(k)}={v}' for k, v in counts.items())]
    lines.extend(render_matches(rows, sample, len(args.paths) == 1 and not walk))
    if saved_to:
        result['saved_to'] = saved_to
        render_output(args, result, lines)
    else:
        emit(args, result, lines)
    return 0 if any(counts.values()) else 1


def matched_paths(stream):
    tail = b''
    while chunk := stream.read1(65536):
        parts = (tail + chunk).split(b'\0')
        tail = parts.pop()
        yield from map(os.fsdecode, parts)
    if tail:
        raise CopsError('incomplete path from rg')


def match_window(line, offset, radius):
    # A byte pattern can start inside a code point. Leave it in the right half.
    index = offset
    if not line.isascii():
        prefix = codecs.getincrementaldecoder('utf-8')('surrogateescape')
        index = len(prefix.decode(line.encode('utf-8', 'surrogateescape')[:offset]))
    first, last = max(0, index - radius), index + radius
    return ('…' if first else '') + line[first:last] + ('…' if last < len(line) else '')


def saved_matches(stream):
    """Extract whole-line matches without building unused submatch objects."""
    import re
    # Only recognize complete short records with unescaped strings and one
    # hit. Every variable field excludes its delimiter. Other rg layouts,
    # escaping, binary fields and long lines use the standard JSON decoder.
    single = re.compile(
        r'{"type":"match","data":{"path":{"text":"([^"\\\x00-\x1f]*)"},'
        r'"lines":{"text":"([^"\\\x00-\x1f]*)\\n"},"line_number":([1-9][0-9]{0,19}),'
        r'"absolute_offset":%(uint)s,"submatches":\[{"match":{"text":"[^"\\\x00-\x1f]*"},'
        r'"start":%(uint)s,"end":%(uint)s}\]}}\n' % {'uint': r'(?:0|[1-9][0-9]{0,19})'}
    ).fullmatch
    for record in stream:
        if len(record) <= 8192 and (row := single(record.decode())):
            yield row[1], int(row[3]), row[2]
            continue
        event = json.loads(record)
        if event['type'] == 'match':
            data = event['data']
            yield rg_text(data['path'], path=True), data['line_number'], rg_text(data['lines']).removesuffix('\n')


def directory_total(records):
    """Only the stats total includes hits preceding a late binary notice."""
    total = None
    for record in records:
        value, _, label = record.rstrip(b'\r\n').partition(b' ')
        if label == b'matched lines':
            if total is not None or not value.isdigit() or len(value) > 20:
                return None
            total = int(value)
    return total


def text_match(args, *, json_records=False):
    from cops_inspect import path_preview, search_scope_args
    from contextlib import nullcontext
    lean = getattr(args, 'read', None) == 'lean'
    if lean:
        from cops_local_reads import lean_scan
    paths_only = getattr(args, 'files_with_matches', False)
    ranges = getattr(args, 'ranges', False)
    window = getattr(args, 'window', None)
    context = getattr(args, 'context', None) or 0
    if context < 0:
        raise CopsError('context must be nonnegative')
    scoped = getattr(args, 'scope', False)
    per_file = getattr(args, 'per_file', None)
    if paths_only and (scoped or per_file):
        raise CopsError('--files-with-matches cannot be combined with --scope or --per-file')

    def explicit_files():
        return bool(args.paths) and all(path != '-' and Path(path).is_file() for path in args.paths)

    totals = not (args.limit or paths_only or scoped or getattr(args, 'save', None) or json_records)
    stats = totals and not explicit_files()
    if stats and not all(p != '-' and (Path(p).is_dir() or Path(p).is_file()) for p in args.paths):
        # Do not attempt a second read of a pipe if the stats format is unfamiliar.
        stats = totals = False
    if totals:
        mode = ['--count', '--no-filename']
        if stats:
            mode.append('--stats')
    elif paths_only:
        mode = ['--files-with-matches', '--null']
    else:
        mode = ['--json', '--line-number']
    cmd = ['rg', '--no-config', *mode, '-e', args.pattern]
    if scoped:
        if ranges:
            raise CopsError('choose --scope or --ranges')
        if window:
            raise CopsError('choose --scope or --window')
        # Read neighbors from the enclosing source after paging. Only actual
        # matching line numbers belong in the scope lookup.
        context = 0
        from cops_source import SOURCE_TYPES, language, searched_scopes
        cmd.extend(SOURCE_TYPES)
    skip = args.skip or 0
    if skip < 0:
        raise CopsError('skip must be nonnegative')
    counted = args.count or args.skip is not None or not args.limit
    tail = getattr(args, 'tail', False) and args.limit > 0
    if context and not totals:
        cmd.extend(['--context', str(context)])
    if per_file:
        cmd.extend(['--max-count', str(min(per_file, sys.maxsize))])
    locations = args.locations or ranges or scoped
    if lean or tail or context or counted or locations or per_file or paths_only or window:
        cmd.append('--sort=path')
    if getattr(args, 'word_regexp', False):
        cmd.append('--word-regexp')
    if getattr(args, 'fixed_strings', False):
        cmd.append('--fixed-strings')
    if args.ignore_case:
        cmd.append('--ignore-case')
    cmd.extend(search_scope_args(args))
    if scoped and not getattr(args, 'hidden', False):
        cmd.append('-g!.*')  # A positive type filter otherwise includes hidden files.
    hits, searched = [], set(args.paths)
    full = [] if (counted or window) and getattr(args, 'save', None) else None
    field = 'blocks' if context else 'matches'
    if locations:
        field = 'ranges' if ranges else 'locations'
    count, end = 0, skip + args.limit
    before = deque(maxlen=min(context, sys.maxsize))
    recent = deque() if tail else None
    leading = deque(maxlen=before.maxlen) if tail else None
    active_path, through = None, 0

    def show(rank, path, number, line, match, offset, low, high):
        nonlocal active_path, through
        if match and low < rank <= high:
            if window:
                if full is not None and not counted:
                    full.append(dict(path=path, line=number, column=offset + 1, text=line))
                hits.append(dict(path=path, line=number, column=offset + 1, text=match_window(line, offset, window)))
                return
            for n, text in before:
                if n >= number - context:
                    add_match(hits, field, path, n, text, False)
            before.clear()
            add_match(hits, field, path, number, line, True)
            active_path, through = path, number + context
        elif path == active_path and number <= through:
            add_match(hits, field, path, number, line, False)
        elif rank < high:
            before.append((number, line))

    single_file = len(args.paths) == 1 and Path(args.paths[0]).is_file()
    # A directory walk could find its own temporary output. Only stream
    # independent match rows from explicitly named input files.
    output = nullcontext((None, None))
    if (full is not None and field == 'matches' and not (paths_only or window)
            and explicit_files()):
        from cops import REMOTE_CHANNEL, check_search_output, json_output
        if REMOTE_CHANNEL is None:
            output = json_output(args.save, compressed=hasattr(args, 'save_gz'))
    # rg emits one record per matching line. Counted pages continue scanning
    # past the limit, retaining only the selected rows and their context.
    with output as (writer, saved_to), stderr_file() as errors:
        if writer is not None:
            writer.write('{\n  "matches": [')
            quote = json.encoder.encode_basestring
        with subprocess.Popen(
            [*cmd, '--', *(args.paths or ['.'])],
            stdout=subprocess.PIPE,
            stdin=subprocess.DEVNULL,
            stderr=errors,
        ) as proc:
            exhausted = ignored = False
            file_hits = source = 0
            try:
                records = matched_paths(proc.stdout) if paths_only else proc.stdout
                if stats:
                    count = directory_total(records)
                    records = ()
                elif writer is not None:
                    records = saved_matches(proc.stdout)
                for record in records:
                    if writer is not None:
                        count += 1
                        path, number, line = record
                        searched.add(path)
                        if tail:
                            recent.append(record)
                            if len(recent) > end:
                                recent.popleft()
                        elif skip < count <= end:
                            hits.append(dict(path=path, line=number, text=line))
                        # Match json.dump(indent=2, ensure_ascii=False).
                        separator = ',' if count > 1 else ''
                        writer.write(f'{separator}\n    {{\n      "path": {quote(path)},\n'
                                     f'      "line": {number},\n      "text": {quote(line)}\n    }}')
                        continue
                    if totals:
                        count += int(record)
                        continue
                    if paths_only:
                        count += 1
                        if tail:
                            recent.append(record)
                            if len(recent) > end:
                                recent.popleft()
                        elif skip < count <= end:
                            hits.append(record)
                        if full is not None:
                            full.append(record)
                        if getattr(args, 'save', None):
                            searched.add(record)
                        if not tail and not counted and count >= end:
                            break
                        continue
                    if not tail and not ignored and full is None and count >= end and not context and record.startswith(b'{"type":"match",'):
                        count += 1
                        continue
                    event = json.loads(record)
                    # A positive --glob can override ripgrep's type filter.
                    # Keep explicit files, so unsupported inputs still report an error.
                    if event['type'] == 'begin':
                        source += 1
                        file_hits = 0
                        if lean:
                            depth, string = 0, False
                        if scoped:
                            path = rg_text(event['data']['path'], path=True)
                            ignored = not language(path) and path not in args.paths
                    if ignored:
                        continue
                    if event['type'] == 'end':
                        if not tail and not counted and count >= end:
                            break
                        before.clear()
                        active_path = None
                    match = event['type'] == 'match'
                    if not match and not (context and event['type'] == 'context'):
                        continue
                    # rg marks additional hits inside the trailing context
                    # of --max-count. Keep those lines as context only.
                    if match and per_file and context:
                        file_hits += 1
                        match = file_hits <= per_file
                    if lean:
                        line = rg_text(event['data']['lines']).removesuffix('\n')
                        declaration, depth, string = lean_scan(line, depth, string)
                        if not declaration:
                            continue
                    count += match
                    selected = match and skip < count <= end
                    if not tail and full is None and not context and not selected:
                        continue
                    data = event['data']
                    path = rg_text(data['path'], path=True)
                    if not lean:
                        line = '' if locations else rg_text(data['lines']).removesuffix('\n')
                    number = data['line_number']
                    if getattr(args, 'save', None):
                        searched.add(path)
                    offset = 0
                    if window:
                        # rg omits the empty submatch at an unterminated EOF.
                        parts = data['submatches']
                        offset = parts[0]['start'] if parts else len(line.encode('utf-8', 'surrogateescape'))
                        if full is not None and counted:
                            full.append(dict(path=path, line=number, column=offset + 1, text=line))
                    elif full is not None:
                        add_match(full, field, path, number, line, match)
                    if tail:
                        # Evicted hits can still fall inside the first hit's context.
                        recent.append((source, count, path, number, line, match, offset))
                        while recent and recent[0][1] <= count - end:
                            leading.append(recent.popleft())
                        continue
                    show(count, path, number, line, match, offset, skip, end)
                    if not counted and count >= end and number >= through:
                        break
                else:
                    exhausted = True
            finally:
                proc.stdout.close()
                if not exhausted and proc.poll() is None:
                    proc.terminate()
            code = proc.wait()
        if stats and count is None:
            return text_match(args, json_records=True)
        errors.seek(0)
        msg = errors.read(1200).decode(errors='replace').strip()
        cut = not tail and not counted and count >= end and -code in (signal.SIGTERM, getattr(signal, 'SIGPIPE', None))
        error = msg or (f'rg exited {code}' if code not in (0, 1) and not cut else '')
        if writer is not None:
            check_search_output(args, searched, error, count)
            metadata = {'total': count}
            if error:
                metadata.update(partial=True, diagnostic=error)
            writer.write(('\n  ],' if count else '],') + json.dumps(metadata, ensure_ascii=False, indent=2)[1:])
    if tail and (paths_only or saved_to is not None):
        hits = list(islice(recent, max(0, len(recent) - skip)))
        if saved_to is not None:
            hits = [dict(path=path, line=number, text=line) for path, number, line in hits]
    elif tail:
        previous = None
        for source, rank, path, number, line, match, offset in chain(leading, recent):
            if source != previous:
                before.clear()
                active_path = None
                previous = source
            show(rank, path, number, line, match, offset, count - end, count - skip)
    if scoped:
        return searched_scopes(args, hits, single_file, searched, total=count if counted else None,
                               full=full, error=error)
    lines = []
    if paths_only:
        field = 'paths'
        lines = path_preview(args, hits, counted)
    elif not getattr(args, 'json', False):
        lines = render_matches(hits, field, single_file)
    return emit_search(args, 'locations' if ranges else field, hits, lines, sources=searched, error=error,
                       total=count if counted else None, full=full, saved_to=saved_to)


def last_commit(args):
    fmt = '%H%x00%s' if args.full else '%h%x00%s'
    info = run(
        [
            'git',
            'log',
            '-1',
            '--no-show-signature',
            '--no-notes',
            '--no-decorate',
            '--no-color',
            '--format=' + fmt,
            '--end-of-options',
            args.ref,
            '--',
        ]
    ).stdout.removesuffix('\n')
    sha, sep, subject = info.partition('\0')
    if not sep:
        raise CopsError('no commit found for this revision')
    emit(args, {'sha': sha, 'subject': subject}, [sha + ' ' + subject])
    return 0


def changed_paths(args):
    if len(args.refs) > (1 if args.staged else 2):
        raise CopsError('expected at most two revisions, or one with --staged')
    cmd = ['git', '-c', 'diff.autoRefreshIndex=false', 'diff', '--name-only', '-z', '--no-ext-diff', '--no-textconv']
    if args.staged:
        cmd.append('--cached')
    if args.filter:
        cmd.append('--diff-filter=' + args.filter)
    # The separator after the revisions forces Git to reject unknown revisions as such.
    if any(ref.startswith('-') or not ref for ref in args.refs):
        raise CopsError('invalid revision')
    data = run([*cmd, *args.refs, '--']).stdout
    paths = data.removesuffix('\0').split('\0') if data else []
    if paths or getattr(args, 'json', False) or getattr(args, 'save', None):

        def display(path):
            return path if path.isprintable() else json.dumps(path, ensure_ascii=False)

        lines = []
        for directory, group in groupby(paths, os.path.dirname):
            members = list(group)
            if directory and len(members) >= 3:
                lines.append(display(directory + '/'))
                lines.extend('\t' + display(os.path.basename(p)) for p in members)
            else:
                lines.extend(display(p) for p in members)
        emit(args, {'paths': paths}, lines)
    return 0


def http_status(args):
    result = run(
        [
            'curl',
            '-q',
            '--globoff',
            '--proto',
            '=http,https',
            '--proto-redir',
            '=http,https',
            '--location',
            '--silent',
            '--show-error',
            '--max-time',
            str(args.timeout),
            '--output',
            os.devnull,
            '--write-out',
            '%{http_code}\t%{url_effective}',
            '--url',
            args.url,
        ],
        check=False,
        timeout=args.timeout,
    )
    if result.returncode:
        if result.returncode == 28:
            raise subprocess.TimeoutExpired(['curl'], args.timeout)
        raise CopsError(result.stderr.strip()[:1200] or f'curl exited {result.returncode}')
    status, effective = result.stdout.split('\t', 1)
    fields = {'status': int(status)}
    if args.effective:
        fields['url'] = effective
    emit(args, fields, [status + (' ' + effective if args.effective else '')])
    return 0
