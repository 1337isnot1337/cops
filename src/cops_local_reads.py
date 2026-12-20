"""Short reads of Git repositories, source files and the local system."""

import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys

from cops import CopsError, emit, overwrites_input, run
from cops import output_flags, positive_int, remote_flags


def display(value):
    return value if value.isprintable() or value == '' else json.dumps(value, ensure_ascii=False)


def scalar(args, field, value, **metadata):
    emit(args, {field: value, **metadata}, [str(value)])
    return 0


def listing(args, field, values):
    if values or getattr(args, 'json', False) or getattr(args, 'save', None):
        emit(args, {field: values}, [display(value) for value in values])
    return 0


def read_parser(sub, name, description, handler):
    p = sub.add_parser(name, help=description, description=description)
    output_flags(p)
    p.set_defaults(handler=handler, read=name)
    return p


GIT_VALUES = {
    'root': ('absolute worktree root', ['rev-parse', '--show-toplevel']),
    'branch': ('current branch name, empty on a detached HEAD', ['branch', '--show-current']),
    'upstream': ('configured upstream of the current branch', ['rev-parse', '--abbrev-ref', '@{upstream}']),
    'origin': ('fetch URL for origin', ['remote', 'get-url', 'origin']),
}


def add_repo_shortcuts(sub):
    for name, (description, _) in GIT_VALUES.items():
        read_parser(sub, name, description, git_value)
    p = read_parser(sub, 'sha', 'full object IDs in input order (default HEAD)', git_sha)
    p.add_argument('refs', metavar='REV', nargs='*', help='a revision, or several single-object revisions')
    for name, description, handler in [
        ('count', 'commit count reachable from REV or in RANGE (default HEAD)', git_count),
        ('tree-files', 'paths in the revision tree below the current directory (default HEAD)', git_paths),
        ('commit-files', 'paths changed by one commit, as in git show --name-only (default HEAD)', git_paths),
    ]:
        read_parser(sub, name, description, handler).add_argument('rev', nargs='?', default='HEAD')
    p = read_parser(sub, 'divergence', 'commit counts unique to LEFT and RIGHT', git_divergence)
    p.add_argument('left')
    p.add_argument('right')
    p = read_parser(sub, 'history', 'newest commits as hash and subject', git_history)
    p.add_argument('limit', type=positive_int, nargs='?', default=5, help='commit count (default 5)')
    p.add_argument('--ref', default='HEAD')
    p.add_argument('-f', '--full', action='store_true', help='show full commit IDs')
    for name, description, handler in [
        ('untracked', 'untracked, non-ignored paths below the current directory', git_paths),
        ('refs', 'local branch names and full object IDs', git_refs),
        ('tracked-count', 'number of index entries below the current directory', git_paths),
        ('trees', 'registered worktree paths', git_worktrees),
    ]:
        read_parser(sub, name, description, handler)


def git_value(args):
    value = run(['git', *GIT_VALUES[args.read][1]]).stdout.removesuffix('\n')
    if args.read == 'branch' and not value:
        if getattr(args, 'json', False) or getattr(args, 'save', None):
            emit(args, {'branch': ''}, [])
        return 0
    return scalar(args, args.read, value)


def revision(value):
    if not value or value.startswith('-'):
        raise CopsError('expected a Git revision or range')
    return value


def git_sha(args):
    refs = [revision(ref) for ref in args.refs] or ['HEAD']
    if len(refs) == 1:
        value = run(['git', 'rev-parse', '--verify', '--end-of-options', refs[0]]).stdout.strip()
        return scalar(args, 'sha', value)
    # Set expressions like A^@ can yield zero or several objects. Even a
    # matching total would not guarantee one result for each argument.
    if any(re.search(r'^\^|\.\.|\^[@!-]', ref.partition(':')[0]) for ref in refs):
        raise CopsError('expected one object ID per revision')
    ids = run(['git', 'rev-parse', '--revs-only', '--end-of-options', *refs, '--']).stdout.splitlines()
    if len(ids) != len(refs) or not all(re.fullmatch('[0-9a-f]{40}|[0-9a-f]{64}', oid) for oid in ids):
        raise CopsError('expected one object ID per revision')
    return listing(args, 'shas', ids)


def git_count(args):
    value = run(['git', 'rev-list', '--count', '--end-of-options', revision(args.rev), '--']).stdout
    return scalar(args, 'count', int(value))


def git_divergence(args):
    span = revision(args.left) + '...' + revision(args.right)
    left, right = map(
        int,
        run(['git', 'rev-list', '--left-right', '--count', '--end-of-options', span, '--']).stdout.split(),
    )
    emit(args, {'left': left, 'right': right}, [f'{left}\t{right}'])
    return 0


def history_rows(git, ref, limit, full=False, paths=()):
    raw = run(
        [
            *git,
            'log',
            '-n',
            str(limit),
            '--no-notes',
            '--no-show-signature',
            '--no-decorate',
            '--no-color',
            '--format=%H%x00%s' if full else '--format=%h%x00%s',
            '--end-of-options',
            revision(ref),
            '--',
            *paths,
        ]
    ).stdout
    return [
        dict(zip(('sha', 'subject'), row.split('\0', 1))) for row in raw.removesuffix('\n').split('\n') if row
    ]


def git_history(args):
    rows = history_rows(['git'], args.ref, args.limit, args.full)
    if rows or getattr(args, 'json', False) or getattr(args, 'save', None):
        emit(args, {'commits': rows}, [r['sha'] + ' ' + r['subject'] for r in rows])
    return 0


def nul_items(raw):
    return raw.removesuffix('\0').split('\0') if raw else []


def count_paths(argv, *, empty_code=0):
    import tempfile
    # Count NUL delimiters in chunks. Large trees and newlines in paths need no special handling.
    with tempfile.TemporaryFile() as errors, subprocess.Popen(
        argv,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=errors,
        env={**os.environ, 'GIT_OPTIONAL_LOCKS': '0'},
    ) as proc:
        with proc.stdout:
            count = sum(chunk.count(b'\0') for chunk in iter(lambda: proc.stdout.read(131072), b''))
        code = proc.wait()
        errors.seek(0)
        message = errors.read(1200).decode(errors='replace').strip()
    if code not in (0, empty_code) or message:
        raise CopsError(message or f'{argv[0]} exited {code}')
    return count


def git_paths(args):
    if args.read == 'untracked':
        cmd = ['ls-files', '-z', '--others', '--exclude-standard']
    elif args.read == 'tracked-count':
        return scalar(args, 'count', count_paths(['git', 'ls-files', '-z']))
    elif args.read == 'tree-files':
        cmd = ['ls-tree', '-rz', '--name-only', revision(args.rev)]
    else:
        # Resolve to exactly one commit. A range or blob must never turn this read into a patch.
        oid = run(
            ['git', 'rev-parse', '--verify', '--end-of-options', revision(args.rev) + '^{commit}']
        ).stdout.strip()
        cmd = ['show', '-z', '--no-notes', '--no-show-signature', '--format=', '--name-only', oid, '--']
    raw = run(['git', *cmd]).stdout
    paths = nul_items(raw)
    if args.command == 'tree':
        from cops_brief import brief_paths
        return brief_paths(args, paths)
    return listing(args, 'paths', paths)


def git_refs(args):
    raw = run(['git', 'for-each-ref', '--format=%(refname:short) %(objectname)', 'refs/heads']).stdout
    lines = raw.removesuffix('\n').split('\n') if raw else []
    rows = [dict(zip(('name', 'sha'), line.rsplit(' ', 1))) for line in lines]
    if rows or getattr(args, 'json', False) or getattr(args, 'save', None):
        emit(args, {'branches': rows}, lines)
    return 0


def git_worktrees(args):
    fields = nul_items(run(['git', 'worktree', 'list', '--porcelain', '-z']).stdout)
    return listing(args, 'paths', [f.removeprefix('worktree ') for f in fields if f.startswith('worktree ')])


SOURCE_PATTERNS = {
    'headings': ('Markdown ATX headings starting in column one', r'^#{1,6} '),
    'defs': ('column-one Python class and function declarations', r'^(async def |def |class )'),
    'lean': (
        'column-one Lean declarations outside comments',
        r'^',
    ),
}


LEAN_MODIFIERS = frozenset('private protected noncomputable partial unsafe scoped local'.split())
LEAN_KEYWORDS = frozenset('theorem lemma def abbrev structure inductive class instance axiom opaque example'.split())


def lean_declaration(line):
    i = 0
    while line.startswith('@[', i):
        i += 2
        depth = 1
        while i < len(line) and depth:
            depth += (line[i] == '[') - (line[i] == ']')
            i += 1
        if depth:
            return False
        while i < len(line) and line[i] in ' \t':
            i += 1
    while True:
        start = i
        while i < len(line) and ('a' <= line[i] <= 'z'):
            i += 1
        word = line[start:i]
        if word in LEAN_KEYWORDS:
            return i < len(line) and line[i] in ' \t\r\n:{[('
        if word not in LEAN_MODIFIERS or i == len(line) or line[i] not in ' \t':
            return False
        while i < len(line) and line[i] in ' \t':
            i += 1


def lean_scan(line, depth, string):
    match = depth == 0 and not string and lean_declaration(line)
    i = 0
    while i < len(line):
        pair = line[i:i + 2]
        if depth:
            if pair == '/-':
                depth += 1
                i += 2
            elif pair == '-/':
                depth -= 1
                i += 2
            else:
                i += 1
        elif string:
            if line[i] == '\\':
                i += 2
            elif line[i] == '"':
                string = False
                i += 1
            else:
                i += 1
        elif pair == '--':
            break
        elif pair == '/-':
            depth += 1
            i += 2
        elif line[i] == '"':
            string = True
            i += 1
        else:
            i += 1
    return match, depth, string


def lean_match(args):
    paths = args.paths or ['.']
    for dest in (getattr(args, 'save', None), getattr(args, 'save_gz', None)):
        if dest and overwrites_input(Path(dest).expanduser().resolve(), (Path(name).expanduser() for name in paths)):
            raise CopsError('--save must not overwrite an input file')
    proc = subprocess.run(['rg', '--no-config', '--json', '--line-number', '-e', '^', '--', *paths],
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if proc.returncode not in (0, 1) or proc.stderr:
        raise CopsError(proc.stderr.decode(errors='replace').strip() or f'rg exited {proc.returncode}')
    rows, lines = [], []
    single = len(paths) == 1 and Path(paths[0]).is_file()
    path = None
    depth, string = 0, False
    for raw in proc.stdout.splitlines():
        event = json.loads(raw)
        if event['type'] == 'begin':
            depth, string = 0, False
        if event['type'] != 'match':
            continue
        data = event['data']
        name = data['path'].get('text')
        line = data['lines'].get('text')
        if name is None or line is None:
            continue
        line = line.removesuffix('\n')
        matched, depth, string = lean_scan(line, depth, string)
        if not matched:
            continue
        rows.append({'path': name, 'line': data['line_number'], 'text': line})
        if not single and name != path:
            lines.append(display(name))
        path = name
        lines.append(f"{data['line_number']}:{line}")
        if len(rows) == args.limit:
            break
    if rows or getattr(args, 'json', False) or getattr(args, 'save', None) or getattr(args, 'save_gz', None):
        emit(args, {'matches': rows}, lines)
    return 0 if rows else 1


def add_file_shortcuts(commands):
    from cops_reads import text_match

    sub = commands.add_parser('text', help='source headings and declarations').add_subparsers(required=True)
    for name, (description, pattern) in SOURCE_PATTERNS.items():
        p = read_parser(sub, name, description, lean_match if name == 'lean' else text_match)
        p.add_argument('paths', nargs='*', metavar='PATH')
        p.add_argument('-n', '--limit', type=positive_int, default=20, help='maximum hits (default 20)')
        p.set_defaults(ignore_case=False, pattern=pattern, skip=None, count=False, locations=False)
    from cops_sections import section
    p = read_parser(sub, 'section', 'Markdown outline and named sections with nested headings', section)
    p.add_argument('file', metavar='FILE')
    p.add_argument('titles', nargs='*', metavar='HEADING', help='exact heading or substring, case-insensitive')
    sub = commands.add_parser(
        'fs', help='file counts, sizes, modes, hashes and recent entries'
    ).add_subparsers(required=True)
    for name, description in [
        ('count', 'number of files ripgrep would search'),
        ('latest', 'most recently modified non-hidden directory entries'),
    ]:
        p = read_parser(sub, name, description, fs_directory)
        p.add_argument('directory', nargs='?', default='.')
        if name == 'latest':
            p.add_argument('limit', type=positive_int, nargs='?', default=5, help='entry count (default 5)')
            p.add_argument('-a', '--all', action='store_true', help='include hidden names except . and ..')
            p.add_argument('-l', '--long', action='store_true',
                           help='show mtime_ns, size, octal mode, type and name without following links')
    for name, description in [
        ('hash', 'SHA-256 digest'),
        ('mode', 'octal permission bits'),
        ('size', 'size in bytes as reported by stat'),
    ]:
        read_parser(sub, name, description, fs_file).add_argument('file')
    p = read_parser(sub, 'lines', 'count physical lines in each file, in input order', fs_lines)
    p.add_argument('files', nargs='+', metavar='FILE')
    p = read_parser(sub, 'info', 'mtime_ns, bytes, octal mode, type, optional lines and SHA-256, then path', fs_info)
    p.add_argument('-l', '--lines', action='store_true', help='count physical lines')
    p.add_argument('-H', '--hash', action='store_true', help='compute SHA-256 in the same pass')
    p.add_argument('-L', '--follow', action='store_true', help='inspect link targets instead of links')
    p.add_argument('files', nargs='+', metavar='FILE')


def check_file_output(args):
    if getattr(args, 'save', None):
        dest = Path(args.save).expanduser().resolve()
        if overwrites_input(dest, (Path(name).expanduser() for name in args.files)):
            raise CopsError('--save must not overwrite an input file')


def fs_lines(args):
    check_file_output(args)
    rows = []
    for name in args.files:
        path = Path(name).expanduser()
        if not path.is_file():
            raise CopsError(f'{name}: expected a regular file')
        count, last = 0, b''
        with path.open('rb') as f:
            while chunk := f.read(131072):
                count += chunk.count(b'\n')
                last = chunk[-1:]
        rows.append({'path': name, 'lines': count + int(last not in (b'', b'\n'))})
    emit(args, {'files': rows}, [' '.join(str(row['lines']) for row in rows)])
    return 0


def file_kind(mode):
    return {stat.S_IFREG: 'file', stat.S_IFDIR: 'dir', stat.S_IFLNK: 'link'}.get(stat.S_IFMT(mode), 'other')


def fs_info(args):
    check_file_output(args)
    rows, lines = [], []
    for name in args.files:
        path = Path(name).expanduser()
        info = path.stat(follow_symlinks=args.follow)
        if args.lines or args.hash:
            if stat.S_ISLNK(info.st_mode):
                raise CopsError(f'{name}: use -L to read a symbolic link target')
            if not stat.S_ISREG(info.st_mode):
                raise CopsError(f'{name}: expected a regular file')
            flags = os.O_RDONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NONBLOCK', 0)
            if not args.follow:
                flags |= getattr(os, 'O_NOFOLLOW', 0)
            with os.fdopen(os.open(path, flags), 'rb') as f:
                opened = os.fstat(f.fileno())
                if not os.path.samestat(info, opened):
                    raise CopsError(f'{name}: file changed while opening')
                info = opened
                if not stat.S_ISREG(info.st_mode):
                    raise CopsError(f'{name}: expected a regular file')
                count, last = 0, b''
                digest = hashlib.sha256() if args.hash else None
                while chunk := f.read(131072):
                    if args.lines:
                        count += chunk.count(b'\n')
                        last = chunk[-1:]
                    if digest:
                        digest.update(chunk)
                end = os.fstat(f.fileno())
                if (info.st_size, info.st_mtime_ns, info.st_ctime_ns) != (end.st_size, end.st_mtime_ns, end.st_ctime_ns):
                    raise CopsError(f'{name}: file changed while reading')
        row = dict(mtime_ns=info.st_mtime_ns, size=info.st_size, mode=format(stat.S_IMODE(info.st_mode), 'o'),
                   type=file_kind(info.st_mode))
        if args.lines:
            row['lines'] = count + int(last not in (b'', b'\n'))
        if args.hash:
            row['hash'] = digest.hexdigest()
        lines.append(' '.join(map(str, row.values())) + ' ' + display(name))
        row['path'] = name
        rows.append(row)
    emit(args, {'files': rows}, lines)
    return 0


def fs_directory(args):
    if not Path(args.directory).is_dir():
        raise CopsError(f'{args.directory}: expected a directory')
    if args.read == 'count':
        argv = ['rg', '--no-config', '--files', '--null', '--', args.directory]
        return scalar(args, 'count', count_paths(argv, empty_code=1))
    if sys.platform == 'linux':
        # Honor PATH wrappers and the user's collation, as the native CLI does.
        root = args.directory.rstrip('/') + '/'
        cmd = ['ls', '-1t', '--zero'] + (['-A'] if args.all else []) + ['--', root]
        names = nul_items(run(cmd).stdout)[:args.limit]
        page = ((name, os.lstat(root + name)) for name in names)
    else:
        import heapq
        with os.scandir(args.directory) as entries:
            visible = ((e.name, e.stat(follow_symlinks=False))
                       for e in entries if args.all or not e.name.startswith('.'))
            page = heapq.nsmallest(args.limit, visible, key=lambda row: (-row[1].st_mtime_ns, os.fsencode(row[0])))
        names = [name for name, _ in page]
    if not args.long:
        return listing(args, 'names', names)
    rows, lines = [], []
    for name, info in page:
        mode = format(stat.S_IMODE(info.st_mode), 'o')
        kind = file_kind(info.st_mode)
        rows.append(dict(mtime_ns=info.st_mtime_ns, size=info.st_size, mode=mode, type=kind, name=name))
        lines.append(f'{info.st_mtime_ns} {info.st_size} {mode} {kind} {display(name)}')
    if rows or getattr(args, 'json', False) or getattr(args, 'save', None):
        emit(args, {'entries': rows}, lines)
    return 0


def fs_file(args):
    path = Path(args.file)
    if args.read == 'hash':
        with path.open('rb') as source:
            value = hashlib.file_digest(source, 'sha256').hexdigest()
    else:
        info = path.lstat()
        value = format(stat.S_IMODE(info.st_mode), 'o') if args.read == 'mode' else info.st_size
    return scalar(args, args.read, value, file=str(path.absolute()))


def add_system_shortcuts(sub, group):
    if group == 'process':
        for name in ('cwd', 'exe'):
            p = read_parser(sub, name, 'read /proc/PID/' + name, process_link)
            p.add_argument('pid', type=positive_int)
            remote_flags(p)
        return
    for name, description in [
        ('pid', 'unit MainPID'),
        ('active', 'unit active state and systemctl exit code'),
        ('enabled', 'unit enablement and systemctl exit code'),
        ('props', 'selected systemd unit properties as name=value rows'),
    ]:
        p = read_parser(sub, name, description, service_read)
        p.add_argument('unit')
        if name == 'props':
            p.add_argument('properties', nargs='+', metavar='PROPERTY')
        p.add_argument('--system', action='store_true', help='use the system manager (default user)')
        remote_flags(p)


def process_link(args):
    return scalar(args, args.read, os.readlink(f'/proc/{args.pid}/{args.read}'))


def service_read(args):
    manager = [] if args.system else ['--user']
    if args.read in ('active', 'enabled'):
        proc = run(['systemctl', *manager, 'is-' + args.read, '--', args.unit], check=False)
        value = proc.stdout.strip()
        if not value or proc.stderr.strip():
            raise CopsError(proc.stderr.strip() or f'systemctl exited {proc.returncode}')
        scalar(args, args.read, value)
        return proc.returncode
    props = args.properties if args.read == 'props' else ['MainPID']
    if any(not re.fullmatch(r'[A-Za-z][A-Za-z0-9]*', name) for name in props):
        raise CopsError('expected systemd property names')
    raw = run(
        ['systemctl', *manager, 'show', *['--property=' + name for name in props], '--', args.unit]
    ).stdout
    if args.read == 'pid':
        key, _, value = raw.strip().partition('=')
        if key != 'MainPID' or not value.isdigit():
            raise CopsError('systemd did not return a MainPID')
        return scalar(args, 'pid', int(value))
    lines = raw.splitlines()
    emit(args, {'lines': lines}, lines)
    return 0
