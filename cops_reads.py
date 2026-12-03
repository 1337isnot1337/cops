"""Short, read-only commands for source text, Git objects, and HTTP response codes."""

import argparse
import base64
from itertools import groupby, islice
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile

from cops import CopsError, emit, emit_search, output_flags, positive_float, positive_int, run
from cops_inspect import search_scope_args, search_scope_options


def add_reads(commands):
    p = commands.add_parser('match', help='first matching lines, grouped by path')
    p.add_argument('pattern', help='ripgrep search pattern')
    p.add_argument('-F', '--fixed-strings', action='store_true', help='search for literal text')
    search_scope_options(p)
    p.add_argument('paths', nargs='*', metavar='PATH')
    p.add_argument('-i', '--ignore-case', action='store_true')
    p.add_argument('-n', '--limit', type=positive_int, default=20, help='total matching lines (default: 20)')
    output_flags(p)
    p.set_defaults(handler=text_match)
    p = commands.add_parser('lines', help='read an inclusive range of physical file lines')
    p.add_argument('file')
    line_options(p)
    p.set_defaults(handler=file_lines)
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
    p.add_argument('first', type=positive_int)
    p.add_argument('last_line', type=positive_int)
    p.add_argument('-n', '--number', action='store_true', help='include source line numbers')
    output_flags(p)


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


def slice_lines(args, source):
    if args.first > args.last_line:
        raise CopsError('first line must be at most the last line')
    return [s.removesuffix(b'\n').decode('utf-8', 'surrogateescape')
            for s in islice(source, args.first - 1, args.last_line)]


def emit_lines(args, lines, **source):
    rendered = [f'{n}\t{s}' for n, s in enumerate(lines, args.first)] if args.number else lines
    if lines or getattr(args, 'json', False) or getattr(args, 'save', None):
        emit(args, {**source, 'first': args.first, 'lines': lines}, rendered)
    return 0


def file_lines(args):
    path = Path(args.file).expanduser()
    try:
        stream = path.open('rb')
    except FileNotFoundError:
        from cops_lookup import missing_file
        raise missing_file(path) from None
    with stream as source:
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
        chunk = islice(stream, first - cursor, None if last is None else last - cursor + 1)
        yield from enumerate(chunk, first)
        if last is None:
            break
        cursor = last + 1


def fold_lines(args):
    path = Path(args.file).expanduser()
    try:
        source = path.open('rb')
    except FileNotFoundError:
        from cops_lookup import missing_file
        raise missing_file(path) from None
    runs, previous, resume = [], None, None
    with source:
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
    if args.first > args.last_line:
        raise CopsError('first line must be at most the last line')
    with tempfile.TemporaryFile() as errors, subprocess.Popen(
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
        code = proc.wait()
        if code and not (code == -signal.SIGPIPE and count == args.last_line - args.first + 1):
            errors.seek(0)
            raise CopsError(errors.read(1200).decode(errors='replace').strip() or f'git exited {code}')
    return 0 if args.raw else emit_lines(args, lines, blob=args.blob)


def rg_text(field):
    return field['text'] if 'text' in field else os.fsdecode(base64.b64decode(field['bytes']))


def text_match(args):
    cmd = ['rg', '--no-config', '--json', '--line-number', '-e', args.pattern]
    if getattr(args, 'fixed_strings', False):
        cmd.append('--fixed-strings')
    if args.ignore_case:
        cmd.append('--ignore-case')
    cmd.extend(search_scope_args(args))
    hits, searched, rendered = [], set(args.paths), []
    single_file = len(args.paths) == 1 and Path(args.paths[0]).is_file()
    previous = None
    # rg emits one JSON record per matching line. Stop at the global limit even across files.
    with tempfile.TemporaryFile() as errors:
        with subprocess.Popen(
            [*cmd, '--', *(args.paths or ['.'])],
            stdout=subprocess.PIPE,
            stdin=subprocess.DEVNULL,
            stderr=errors,
        ) as proc:
            exhausted = False
            try:
                for record in proc.stdout:
                    event = json.loads(record)
                    if event['type'] != 'match':
                        continue
                    data = event['data']
                    path = rg_text(data['path'])
                    line = rg_text(data['lines']).removesuffix('\n')
                    number = data['line_number']
                    hits.append({'path': path, 'line': number, 'text': line})
                    searched.add(path)
                    if not single_file and path != previous:
                        rendered.append(path if path.isprintable() else json.dumps(path, ensure_ascii=False))
                        previous = path
                    rendered.append(f'{number}:{line}')
                    if len(hits) == args.limit:
                        break
                else:
                    exhausted = True
            finally:
                proc.stdout.close()
                if not exhausted and proc.poll() is None:
                    proc.terminate()
            code = proc.wait()
        errors.seek(0)
        msg = errors.read(1200).decode(errors='replace').strip()
    cut = len(hits) == args.limit and code in (-signal.SIGTERM, -signal.SIGPIPE)
    error = msg or (f'rg exited {code}' if code not in (0, 1) and not cut else '')
    return emit_search(args, 'matches', hits, rendered, sources=searched, error=error)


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
    cmd = ['git', 'diff', '--name-only', '-z', '--no-ext-diff', '--no-textconv']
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
