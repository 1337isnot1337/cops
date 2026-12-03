"""Short reads of Git repositories, source files and the local system."""

import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile

from cops import CopsError, emit, output_flags, positive_int, remote_flags, run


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
    for name, description, handler in [
        ('sha', 'full object ID of REV (default HEAD)', git_revision),
        ('count', 'commit count reachable from REV or in RANGE (default HEAD)', git_revision),
        ('tree-files', 'paths in the revision tree below the current directory (default HEAD)', git_paths),
        ('commit-files', 'paths changed by one commit, as in git show --name-only (default HEAD)', git_paths),
    ]:
        read_parser(sub, name, description, handler).add_argument('rev', nargs='?', default='HEAD')
    p = read_parser(sub, 'divergence', 'commit counts unique to LEFT and RIGHT', git_divergence)
    p.add_argument('left')
    p.add_argument('right')
    p = read_parser(sub, 'history', 'newest commits as abbreviated hash and subject', git_history)
    p.add_argument('limit', type=positive_int, nargs='?', default=5, help='commit count (default 5)')
    p.add_argument('--ref', default='HEAD')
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


def git_revision(args):
    command = ['rev-parse', '--verify'] if args.read == 'sha' else ['rev-list', '--count']
    cmd = ['git', *command, '--end-of-options', revision(args.rev)]
    if args.read == 'count':
        cmd.append('--')
    value = run(cmd).stdout.strip()
    return scalar(args, args.read, int(value) if args.read == 'count' else value)


def git_divergence(args):
    span = revision(args.left) + '...' + revision(args.right)
    left, right = map(
        int,
        run(['git', 'rev-list', '--left-right', '--count', '--end-of-options', span, '--']).stdout.split(),
    )
    emit(args, {'left': left, 'right': right}, [f'{left}\t{right}'])
    return 0


def git_history(args):
    raw = run(
        [
            'git',
            'log',
            '-n',
            str(args.limit),
            '--no-notes',
            '--no-show-signature',
            '--no-decorate',
            '--no-color',
            '--format=%h%x00%s',
            '--end-of-options',
            revision(args.ref),
            '--',
        ]
    ).stdout
    rows = [
        dict(zip(('sha', 'subject'), row.split('\0', 1))) for row in raw.removesuffix('\n').split('\n') if row
    ]
    if rows or getattr(args, 'json', False) or getattr(args, 'save', None):
        emit(args, {'commits': rows}, [r['sha'] + ' ' + r['subject'] for r in rows])
    return 0


def nul_items(raw):
    return raw.removesuffix('\0').split('\0') if raw else []


def count_paths(argv, *, empty_code=0):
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
        'column-one Lean theorem, lemma, def, abbrev, structure and inductive declarations',
        r'^(theorem|lemma|def|abbrev|structure|inductive) ',
    ),
}


def add_file_shortcuts(commands):
    from cops_reads import text_match

    sub = commands.add_parser('text', help='source headings and declarations').add_subparsers(required=True)
    for name, (description, pattern) in SOURCE_PATTERNS.items():
        p = read_parser(sub, name, description, text_match)
        p.add_argument('paths', nargs='*', metavar='PATH')
        p.add_argument('-n', '--limit', type=positive_int, default=20, help='maximum hits (default 20)')
        p.set_defaults(ignore_case=False, pattern=pattern)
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
    for name, description in [
        ('hash', 'SHA-256 digest'),
        ('mode', 'octal permission bits'),
        ('size', 'size in bytes as reported by stat'),
    ]:
        read_parser(sub, name, description, fs_file).add_argument('file')


def fs_directory(args):
    if not Path(args.directory).is_dir():
        raise CopsError(f'{args.directory}: expected a directory')
    if args.read == 'count':
        argv = ['rg', '--no-config', '--files', '--null', '--', args.directory]
        return scalar(args, 'count', count_paths(argv, empty_code=1))
    names = nul_items(run(['ls', '-1t', '--zero', '--', args.directory.rstrip('/') + '/']).stdout)
    return listing(args, 'names', names[: args.limit])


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
