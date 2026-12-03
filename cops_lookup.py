"""Locate source files and read bounded windows around literal anchors."""

from collections import deque
import json
import os
import re
from pathlib import Path
import subprocess
import sys

from cops import CopsError, emit, emit_search, output_flags, positive_int, run


def add_lookups(commands):
    from cops_symbol import add_symbol
    add_symbol(commands)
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
    return emit_search(args, 'paths', rows, [display(v) for v in rows], sources=found, error=error)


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
    try:
        stream = path.open('rb')
    except FileNotFoundError:
        raise missing_file(path) from None
    with stream:
        for last, raw in enumerate(stream, 1):
            line = raw.removesuffix(b'\n')
            match = hits < limit and (last == target if target is not None else needle in line)
            if match:
                for n, context in previous:
                    rows.setdefault(n, (context, False))
                hits += 1
                end = last + args.context
            if last <= end:
                rows[last] = (line, match)
            if hits == limit and last >= end:
                break
            previous.append((last, line))

    records = [{'line': n, 'text': os.fsdecode(line), 'match': hit} for n, (line, hit) in rows.items()]
    result = {'file': str(path.absolute()), 'lines': records}
    lines = []
    prior = None
    for row in records:
        n = row['line']
        if prior is not None and n > prior + 1:
            lines.append('--')
        lines.append(f"{n}{':' if row['match'] else '-'}{row['text']}")
        prior = n
    if target is not None and not hits:
        result['line_count'] = last
        print(f'{display(str(path))}: {last} lines (requested {target})', file=sys.stderr)
    if records or getattr(args, 'json', False) or getattr(args, 'save', None):
        emit(args, result, lines)
    return 0 if hits else 1


FRAME = re.compile(r'^  File "(.*)", line (\d+)(?:, in (.*))?$')
EXCEPTION = re.compile(r'^[^\W\d]\w*(?:\.[^\W\d]\w*)*(?::.*)?$')
ANSI_COLOR = re.compile(r'\x1b\[[;\d]*m')


def traceback_location(args):
    path = Path(args.log).expanduser()
    try:
        source = path.open(encoding='utf-8', errors='surrogateescape')
    except FileNotFoundError:
        raise missing_file(path) from None

    state, frame, exception = 'absent', None, None
    after_frame, statement = False, None
    with source:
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
