"""Locate source files and read bounded windows around literal anchors."""

import argparse
from collections import deque
import json
import os
import re
from pathlib import Path
import subprocess
import sys

from cops import CopsError, closed_ranges, emit, emit_search, output_flags, path_text, positive_int, run


def add_lookups(commands):
    p = commands.add_parser('where', description='locate a file by its exact basename')
    p.add_argument('name', metavar='NAME')
    p.add_argument('root', nargs='?', metavar='DIR', help='default: Git worktree root or current directory')
    p.add_argument('-n', '--limit', type=positive_int, default=10, help='maximum paths (default 10)')
    output_flags(p)
    p.set_defaults(handler=where)
    p = commands.add_parser('at', description='source context at FILE:LINE or around literal TEXT in FILE')
    p.add_argument('source', metavar='FILE[:LINE]')
    p.add_argument('text', nargs='?', metavar='TEXT')
    p.add_argument(
        '-C', '--context', type=int, default=2, metavar='N', help='context lines on each side (default 2)'
    )
    p.add_argument('-n', '--limit', type=positive_int, default=3, help='maximum literal hits (default 3)')
    output_flags(p)
    p.set_defaults(handler=at)
    p = commands.add_parser('windows', description='read and merge labeled source ranges across files')
    p.add_argument('locations', nargs='+', type=location, metavar='FILE:LINES',
                   help='line numbers, ranges or the last N lines, for example main.py:12,40-46 log:1-3,-5')
    p.add_argument('-G', '--git', action='store_true',
                   help='also accept REV:FILE:LINES and :FILE:LINES (index) alongside local files')
    p.add_argument('-W', '--width', type=positive_int, metavar='N',
                   help='clip text lines after N characters, preserving full lines in JSON and --save')
    size = p.add_mutually_exclusive_group()
    size.add_argument('-C', '--context', type=int, metavar='N',
                      help='lines on each side (default 2, use -C0 for exact ranges)')
    size.add_argument('-u', '--up-to', action='store_true',
                      help='stop ranges at EOF without added context, requiring each starting line')
    size.add_argument('-b', '--bare', action='store_true',
                      help='exact lines without text labels, merged in file order (JSON keeps labels)')
    size.add_argument('-p', '--preview', type=positive_int, metavar='N',
                      help='show the first and last N lines of each merged range, --save keeps all lines')
    size.add_argument('-s', '--scope', action='store_const', const='body',
                      help='read the smallest declaration enclosing each range, or the exact lines at module level')
    size.add_argument('-l', '--locations', dest='scope', action='store_const', const='locations',
                      help='show enclosing names and ranges only')
    output_flags(p)
    p.set_defaults(handler=windows)
    p = commands.add_parser('tb', description='last Python exception and frame')
    p.add_argument('log', metavar='LOG')
    p.add_argument('--statement', action='store_true', help='include the first displayed source line of the innermost frame')
    output_flags(p)
    p.set_defaults(handler=traceback_location)


def display(value):
    return value if value.isprintable() else json.dumps(value, ensure_ascii=True)


def git_root(directory, *, timeout=30):
    try:
        reply = run(
            ['git', '-C', str(directory), 'rev-parse', '--show-toplevel'], check=False, timeout=timeout
        )
    except FileNotFoundError:
        return None
    return Path(reply.stdout.removesuffix('\n')) if reply.returncode == 0 else None


def locate(root, name, *, in_git, untracked, timeout=30):
    # Both Git wildmatch and find -name interpret metacharacters, even without a shell.
    pattern = ''.join('\\' + c if c in r'\*?[]' else c for c in name)
    if in_git:
        cmd = ['git', '-C', str(root), 'ls-files', '-z', '--cached', '--deduplicate']
        if untracked:
            cmd += ['--others', '--exclude-standard']
        cmd += ['--', ':(glob)**/' + pattern]
    else:
        cmd = [
            'find',
            str(root),
            '-type',
            'd',
            '-name',
            '.git',
            '-prune',
            '-o',
            '(',
            '-type',
            'f',
            '-o',
            '-type',
            'l',
            ')',
            '-name',
            pattern,
            '-print0',
        ]
    proc = run(cmd, check=False, timeout=timeout)
    found = set()
    for value in proc.stdout.split('\0'):
        if value:
            path = root / value
            if path.is_file() or path.is_symlink():
                found.add(os.path.relpath(path))
    diagnostic = proc.stderr.strip()[:1200] if proc.returncode else ''
    return sorted(found), diagnostic or (f'{cmd[0]} exited {proc.returncode}' if proc.returncode else '')


def where(args):
    name = Path(args.name).name
    if not name or name == '..':
        raise CopsError('expected a filename')
    directory = Path(args.root or '.').expanduser().absolute()
    if not directory.is_dir():
        raise CopsError(f'{directory}: expected a directory')
    repo = git_root(directory)
    root = directory if args.root is not None or repo is None else repo
    found, error = locate(root, name, in_git=repo is not None, untracked=True)
    rows = found[: args.limit]
    return emit_search(args, 'paths', rows, [display(v) for v in rows], sources=found, error=error,
                       more=len(found) > args.limit)


def missing_file(path):
    message = f'{display(str(path))}: file not found'
    # Check only the nearby Git index on a read error. Never read a guessed replacement.
    try:
        parent = next((d for d in path.absolute().parents if d.is_dir()), None)
        root = git_root(parent, timeout=2) if parent is not None else None
        if root is not None:
            paths, _ = locate(root, path.name, in_git=True, untracked=False, timeout=2)
            if paths:
                message += '\nSame name: ' + ', '.join(display(v) for v in paths[:3])
                if len(paths) > 3:
                    message += f' (+{len(paths) - 3})'
    except (OSError, subprocess.TimeoutExpired):
        pass
    return CopsError(message)


def at(args):
    from cops_reads import open_log, skip_line_blocks
    if args.context < 0:
        raise CopsError('context must be nonnegative')
    source = args.source
    target = None
    if args.text is None:
        source, sep, number = source.rpartition(':')
        if not sep or not source or not number.isascii() or not number.isdecimal() or int(number) < 1:
            raise CopsError('use FILE:LINE or FILE TEXT')
        target = int(number)
    elif '\n' in args.text:
        raise CopsError('expected a single-line literal')
    path = Path(source).expanduser()
    needle = os.fsencode(args.text) if args.text is not None else None
    limit = 1 if target is not None else args.limit
    previous = deque(maxlen=args.context)
    rows = {}
    hits = last = end = 0
    more = False
    with open_log(path) as stream:
        if target is not None and target > args.context + 1:
            last = skip_line_blocks(stream, target - args.context - 1)
        for last, raw in enumerate(stream, last + 1):
            line = raw.removesuffix(b'\n')
            found = last == target if target is not None else needle in line
            match = found and hits < limit
            more |= found and not match
            if match:
                for n, context in previous:
                    rows.setdefault(n, (context, False))
                hits += 1
                end = last + args.context
            if last <= end:
                rows[last] = (line, match)
            if (more or target is not None and hits) and last >= end:
                break
            previous.append((last, line))

    records = [{'line': n, 'text': line.decode('utf-8', 'surrogateescape'), 'match': hit}
               for n, (line, hit) in rows.items()]
    result = {'file': str(path.absolute()), 'lines': records}
    lines = []
    prior = None
    for row in records:
        n = row['line']
        if prior is not None and n > prior + 1:
            lines.append('--')
        lines.append(f"{n}{':' if row['match'] else '-'}{row['text']}")
        prior = n
    if more:
        result['more'] = True
        lines.append(f'+ -n {2 * limit}')
    if target is not None and not hits:
        result['line_count'] = last
        print(f'{display(str(path))}: {last} lines (requested {target})', file=sys.stderr)
    if records or getattr(args, 'json', False) or getattr(args, 'save', None):
        emit(args, result, lines)
    return 0 if hits else 1


def location(value):
    path, _, numbers = value.rpartition(':')
    if not path or not numbers:
        raise argparse.ArgumentTypeError('expected FILE:LINE or FILE:START-END[,LINE...]')
    return path, closed_ranges(numbers)


class GitBlobs:
    """One Git process for a mixed set of revision and index reads."""

    def __init__(self, process, count):
        self.process = process
        self.input = process.stdin
        self.output = process.stdout
        self.pending = count

    def request(self, cmd):
        self.input.write(cmd + b'\0')
        self.input.flush()
        # Git quotes neither a missing object name nor embedded newlines.
        header = bytearray()
        while len(header) <= len(cmd) + 120:
            c = self.output.read(1)
            if not c:
                raise EOFError
            if c == b'\0':
                return bytes(header)
            header.extend(c)
        raise CopsError('unexpected Git object header')

    def open(self, name, limit=None):
        self.pending -= 1
        header = self.request(b'info ' + os.fsencode(name))
        fields = header.split()
        if len(fields) != 3 or fields[1] != b'blob' or not fields[2].isdigit():
            self.finish()
            raise ValueError('missing Git blob or not a file')
        self.left = int(fields[2])
        if limit is not None and self.left > limit:
            self.finish()
            raise ValueError('exceeds 4 MiB source limit')
        # Pin the contents to the object just resolved, even if HEAD moves.
        if self.request(b'contents ' + fields[0]) != header:
            raise CopsError('Git object changed during read')
        return self

    def readline(self, limit=None):
        line = self.output.readline(self.left if limit is None else min(limit, self.left))
        if self.left and not line:
            raise EOFError
        self.left -= len(line)
        return line

    def source(self, path):
        from cops_source import MAX_BYTES
        with self.open(path, MAX_BYTES):
            data = self.output.read(self.left)
            if len(data) != self.left:
                raise EOFError
            self.left = 0
            return data

    def __enter__(self):
        return self

    def __exit__(self, *_):
        # There is no following header to reach on the last file. Closing
        # the pipe skips a potentially very large unrequested suffix.
        # Windows does not report SIGPIPE. Drain there so Git can exit cleanly.
        if self.left and not self.pending and os.name != 'nt':
            return self.finish(early=True)
        while self.left:
            chunk = self.output.read(min(self.left, 131072))
            if not chunk:
                raise EOFError
            self.left -= len(chunk)
        if self.output.read(1) != b'\0':
            raise EOFError
        self.finish()

    def finish(self, early=False):
        """Check Git before the reader emits or saves the selected lines."""
        if self.pending:
            return
        import signal
        self.input.close()
        if not early and self.output.read(1):
            raise CopsError('unexpected data after Git objects')
        self.output.close()
        status = self.process.wait()
        if status and not (early and -status == getattr(signal, 'SIGPIPE', None)):
            raise EOFError


def windows(args):
    if args.width and args.scope:
        raise CopsError('choose --width or enclosing declarations')
    if args.context is None:
        args.context = 0 if args.bare or args.preview or args.up_to else 2
    if args.context < 0:
        raise CopsError('context must be nonnegative')
    if args.git:
        from cops_symbol import is_git_path
    grouped = {}
    for path, ranges in args.locations:
        if args.scope and any(start < 0 for start, _ in ranges):
            raise CopsError('enclosing declarations require explicit line numbers')
        # Git paths must retain forward slashes and case even on Windows.
        if not (args.git and os.name == 'nt' and is_git_path(path)):
            path = Path(path).expanduser()
        grouped.setdefault(path, []).extend(ranges)
    refs = sum(is_git_path(str(path)) for path in grouped) if args.git else 0
    if refs:
        return read_git_blobs(refs, lambda blobs: read_windows(args, grouped, blobs))
    return read_windows(args, grouped)


def read_git_blobs(refs, read):
    from cops import git_stream
    with git_stream(['git', 'cat-file', '--batch-command', '-Z'], writable=True) as (proc, errors):
        try:
            return read(GitBlobs(proc, refs))
        except (EOFError, BrokenPipeError):
            errors.seek(0)
            raise CopsError(errors.read(1200).decode(errors='replace').strip() or 'Git blob read failed') from None


def preview_spans(spans, limit, gaps):
    for first, last in spans:
        if last - first + 1 <= 2 * limit:
            yield first, last
        else:
            gaps[first] = (first + limit, last - limit)
            yield first, first + limit - 1
            yield last - limit + 1, last


def read_windows(args, grouped, git=None):
    from contextlib import ExitStack
    from cops import gzip_input, open_input, skip_line_blocks
    if args.width:
        from cops_reads import clip_line, line_prefix
    if git:
        from cops_symbol import is_git_path
    if args.scope:
        from cops_source import scope_windows
        return scope_windows(args, {str(p): ranges for p, ranges in grouped.items()}, git=git.source if git else None)
    blocks, lines, errors = [], [], []
    suggest = not git
    bounded = args.width and not (getattr(args, 'json', False) or getattr(args, 'save', None))
    full = [] if args.preview and getattr(args, 'save', None) else None
    for path, ranges in grouped.items():
        spans = []
        tail = 0
        for start, end in sorted(ranges):
            if start < 0:
                tail = max(tail, args.context - start)
                continue
            start, end = max(1, start - args.context), end + args.context
            if spans and start <= spans[-1][1] + 1:
                spans[-1] = (spans[-1][0], max(spans[-1][1], end))
            else:
                spans.append((start, end))
        gaps = {}
        selected = []
        number = truncated_end = 0
        with ExitStack() as stack:
            try:
                source = git.open(str(path)) if git and is_git_path(str(path)) else open_input(path)
                stream = stack.enter_context(source)
            except OSError as error:
                # Pay for at most one same-name lookup in the Git index.
                if suggest and isinstance(error, FileNotFoundError):
                    suggest = False
                    errors.append(str(missing_file(path)))
                else:
                    errors.append(f'{display(str(path))}: {error.strerror}')
                continue
            except ValueError as error:
                errors.append(f'{display(str(path))}: {error}')
                continue
            read = (lambda: line_prefix(stream, args.width)) if bounded else stream.readline
            # Resolve a local tail before splitting so even overlapping previews
            # can skip the middle. Compressed offsets are not line offsets.
            seek_tail_ok = tail and stream is not git and not gzip_input(stream) and stream.seekable()
            if args.preview and full is None and seek_tail_ok:
                total = skip_line_blocks(stream, sys.maxsize)
                stream.seek(0)
                while spans and spans[-1][0] > total:
                    spans.pop()
                if total:
                    first, last = max(1, total - tail + 1), total
                    while spans and spans[-1][1] >= first - 1:
                        start, end = spans.pop()
                        first, last = min(start, first), max(end, last)
                    spans.append((first, last))
                tail = 0
            defer_preview = full is not None or tail
            if args.preview and not defer_preview:
                spans = preview_spans(spans, args.preview, gaps)
            recent = deque(maxlen=min(tail, sys.maxsize))
            for first, last in spans:
                if not tail:
                    number += skip_line_blocks(stream, first - number - 1)
                rows = []
                while number < last:
                    raw = read()
                    if not raw:
                        break
                    number += 1
                    if tail:
                        recent.append(raw)
                    if number >= first:
                        rows.append(raw.removesuffix(b'\n').decode('utf-8', 'surrogateescape'))
                if rows:
                    selected.append((first, rows))
                if number < last:
                    if rows:
                        truncated_end = last
                    break
            if tail:
                if seek_tail_ok:
                    from cops_reads import seek_tail
                    # Jump over a gap after the last range. An overlapping
                    # suffix already starts in recent, so resume where we left off.
                    start = stream.tell()
                    numbered = not args.bare or getattr(args, 'json', False) or getattr(args, 'save', None)
                    skipped = seek_tail(stream, tail, numbered)
                    if stream.tell() > start:
                        recent.clear()
                        if numbered:
                            number = skipped
                    elif start:
                        stream.seek(start)
                for raw in iter(read, b''):
                    recent.append(raw)
                    number += 1
        if recent:
            first = number - len(recent) + 1
            suffix = [raw.removesuffix(b'\n').decode('utf-8', 'surrogateescape') for raw in recent]
            while selected and selected[-1][0] >= first:
                selected.pop()
            if selected and selected[-1][0] + len(selected[-1][1]) >= first:
                start, rows = selected[-1]
                rows[first - start:] = suffix
            else:
                selected.append((first, suffix))
        if args.preview and defer_preview:
            page = []
            for first, rows in selected:
                last = first + len(rows) - 1
                if full is not None:
                    full.append(dict(path=str(path), first=first, last=last, lines=rows))
                # Match an unsaved preview even if the requested end is past EOF.
                end = truncated_end if truncated_end and last == number else last
                for left, right in preview_spans([(first, end)], args.preview, gaps):
                    if left <= last:
                        page.append((left, rows[left - first:right - first + 1]))
            selected = page
        for i, (first, rows) in enumerate(selected):
            last = first + len(rows) - 1
            if not args.bare:
                if len(grouped) > 1 and i == 0:
                    lines.append(path_text(str(path)))
                lines.append(f'@@{first}-{last}')
            lines.extend((clip_line(row, args.width) for row in rows) if args.width else rows)
            blocks.append(dict(path=str(path), first=first, last=last, lines=rows))
            if first in gaps:
                start, stop = gaps[first]
                stop = min(stop, number)
                if start <= stop:
                    lines.append(f'... {start}-{stop}')
                    blocks[-1]['omitted'] = [start, stop]
        requested = max(start if args.up_to else end for start, end in ranges)
        if number < requested:
            errors.append(f'{display(str(path))}: {number} lines (requested {requested})')
    if errors and args.bare and not getattr(args, 'json', False):
        raise CopsError('\n'.join(errors))
    return emit_search(args, 'blocks', blocks, lines, sources=grouped, error='\n'.join(errors), full=full)


FRAME = re.compile(r'^  File "(.*)", line (\d+)(?:, in (.*))?$')
EXCEPTION = re.compile(r'^[^\W\d]\w*(?:\.[^\W\d]\w*)*(?::.*)?$')
ANSI_COLOR = re.compile(r'\x1b\[[;\d]*m')


def traceback_location(args):
    from io import TextIOWrapper
    from cops_reads import open_log
    path = Path(args.log).expanduser()

    state, frame, exception = 'absent', None, None
    after_frame, statement = False, None
    with open_log(path) as stream:
        source = TextIOWrapper(stream, encoding='utf-8', errors='surrogateescape')
        for raw in source:
            line = ANSI_COLOR.sub('', raw.rstrip('\r\n'))
            if after_frame and line.startswith('    '):
                shown = line[4:]
                if shown.strip() and shown.strip(' ^~\t'):
                    statement = shown
            after_frame = False
            if line == 'Traceback (most recent call last):':
                state, frame, exception = 'incomplete', None, None
            elif line.lstrip(' +') == 'Exception Group Traceback (most recent call last):':
                state, frame, exception = 'exception group', None, None
            elif state == 'incomplete':
                match = FRAME.fullmatch(line)
                if match:
                    after_frame, statement = True, None
                    frame = {'file': match[1], 'line': int(match[2]), 'function': match[3]}
                elif frame is not None and line and not line[0].isspace():
                    name = line.partition(':')[0].rsplit('.', 1)[-1]
                    # A truncated trace can be followed by a logger or a shell status line.
                    severity = name in {'DEBUG', 'INFO', 'WARN', 'WARNING', 'ERROR', 'CRITICAL', 'FATAL'}
                    if EXCEPTION.fullmatch(line) and not severity and (':' in line or name[:1].isupper()):
                        exception, state = line, 'complete'
                    else:
                        state = 'unrecognized'

    if state in ('incomplete', 'exception group', 'unrecognized'):
        raise CopsError(f'{display(str(path))}: last traceback is {state}; inspect the log')
    result = {'file': str(path.absolute()), 'frame': frame, 'exception': exception}
    lines = []
    if state == 'complete':
        location = display(frame['file']) + ':' + str(frame['line'])
        lines = [location + (' in ' + frame['function'] if frame['function'] else ''), exception]
    if args.statement:
        result['statement'] = statement if state == 'complete' else None
        if lines:
            lines.append(statement if statement is not None else '[no recorded source line]')
    if lines or getattr(args, 'json', False) or getattr(args, 'save', None):
        emit(args, result, lines)
    return 0 if lines and (not args.statement or statement is not None) else 1
