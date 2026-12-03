"""Stable decimal command names for token-budgeted shell calls."""
import argparse
import os
import subprocess
import tempfile
from pathlib import Path

from cops import CopsError, emit, output_flags, positive_int

# IDs are public API. Append within a free range or start a new range.
# Each row gives the first ID, shared command prefix and consecutive verbs.
GROUPS = (
    (1, 'job', 'status watch'),
    (3, 'json', 'get'),
    (4, 'context', 'search'),
    (5, 'discussion', 'read'),
    (6, 'http', 'status'),
    (7, 'disk', 'inspect'),
    (8, '', 'q'),
    (9, '', 'frame'),
    (24, '', 'fold'),
    (26, '', 'pytest symbol'),
    (10, '', 'match lines paths tree checks steps workflows body where at tb files ssh check'),
    (30, 'repo', 'lines last changed root branch upstream origin sha count tree-files commit-files divergence history untracked refs tracked-count trees tip contains inspect check'),
    (60, 'gh', 'commit-files dir file default name comment workflows rate'),
    (70, 'issue', 'body title state labels assignees dates recent list comments inspect'),
    (80, 'run', 'status steps latest jobs list inspect watch'),
    (90, 'pr', 'body head branches files reviews checks find-head list state merge-sha inspect'),
    (110, 'text', 'headings defs lean'),
    (120, 'fs', 'count latest hash mode size'),
    (130, 'process', 'cwd exe usage inspect'),
    (140, 'service', 'pid active enabled props state log timers inspect'),
    (170, 'mail', 'inbox read reply send ack reserve release agents next events'),
)

COMMANDS = {first + i: tuple(filter(None, (prefix, word)))
            for first, prefix, words in GROUPS for i, word in enumerate(words.split())}
COMMANDS.update({
    25: ('tb', '--statement'),
    150: ('issue', 'comments', '--url'),
    151: ('issue', 'comments', '--count'),
    152: ('http', 'status', '--effective'),
    153: ('repo', 'check', '--staged'),
    154: ('job', 'watch', '--until', 'change'),
})

# Reserve 500..999 for the corresponding three-digit JSON form.
JSON_OFFSET = 500


def expand_command(argv, executable):
    if executable.isascii() and executable.isdecimal():
        code = executable
    elif argv and argv[0].isascii() and argv[0].isdecimal():
        code, *argv = argv
    else:
        return argv
    if len(code) > 3 or code.startswith('0'):
        raise CopsError(f'unknown command ID: {code}')
    number = int(code)
    json_mode = number >= JSON_OFFSET
    command = COMMANDS.get(number - JSON_OFFSET if json_mode else number)
    if command is None:
        raise CopsError(f'unknown command ID: {code}')
    return [*(['--json'] if json_mode else []), *command, *argv]


def command_ids(args):
    query = tuple(args.words)
    for number, command in COMMANDS.items():
        if command == query:
            print(number)
            return 0
    matches = [(n, words) for n, words in COMMANDS.items() if words[:len(query)] == query]
    for number, words in matches:
        print(number, *words)
    return 0 if matches else 1


def command_metadata(root_menu):
    for number, command in COMMANDS.items():
        menu, name = root_menu, command[0]
        leaf = menu.choices[name]
        sub = next((a for a in leaf._actions if isinstance(a, argparse._SubParsersAction)), None)
        if sub is not None:
            menu, name = sub, command[1]
            leaf = menu.choices[name]
        label = ' '.join(command)
        hint = next((a.help for a in menu._choices_actions if a.dest == name), '')
        operands = ' '.join(str(a.metavar or a.dest) for a in leaf._actions if not a.option_strings)
        handler = leaf.get_default('handler').__name__.replace('_', ' ')
        description = f'{label} {operands} {handler} {leaf.description or ""} {hint or ""}'.casefold()
        yield number, command, description, leaf


def signature(shown, command, leaf, options):
    # Retain argparse's grouping, choices and arity; fixed and global options are implicit.
    fixed = {a for a in leaf._actions if set(command).intersection(a.option_strings)}
    for group in leaf._mutually_exclusive_groups:
        if fixed.intersection(group._group_actions):
            fixed.update(group._group_actions)
    actions = [a for a in leaf._actions if a not in fixed and a.dest not in ('help', 'json', 'save')
               and (options or not a.option_strings or a.required)]
    groups = [g for g in leaf._mutually_exclusive_groups if all(a in actions for a in g._group_actions)]
    fmt = argparse.HelpFormatter(prog=str(shown), width=10000)
    fmt.add_usage(None, actions, groups, prefix='')
    usage = fmt.format_help().strip()
    if command == ('ssh',):
        usage += ' [-- COMMAND ARG...]'
    return usage + ' # ' + ' '.join(command)


def query_commands(args, root_menu):
    terms = ' '.join(args.terms).casefold().split()
    if not terms:
        names = list(root_menu.choices)
        emit(args, {'groups': names}, [' '.join(names)])
        return 0
    by_id = len(terms) == 1 and terms[0].isascii() and terms[0].isdecimal()
    matches = []
    for number, command, description, leaf in command_metadata(root_menu):
        shown = number
        if by_id:
            if terms[0] == str(number + JSON_OFFSET):
                shown += JSON_OFFSET
            elif terms[0] != str(number):
                continue
        elif not all(t in description for t in terms):
            continue
        label = ' '.join(command)
        rank = 0 if terms == list(command) else 1 if all(t in label for t in terms) else 2
        matches.append((rank, shown, command, leaf))
    matches.sort(key=lambda row: row[:2])
    signatures = [signature(shown, command, leaf, by_id) for _, shown, command, leaf in matches[:args.limit]]
    more = len(matches) - len(signatures)
    lines = [*signatures, *([f'+{more}'] if more else [])]
    emit(args, {'signatures': signatures, 'more': more}, lines, end='\n' if lines else '')
    return 0 if matches else 1


def install_links(args):
    directory = args.directory.expanduser()
    directory.mkdir(parents=True, exist_ok=True)
    root = Path(__file__).resolve().parent
    script, binary = root / 'cops.py', root / 'build/cops'
    built = binary.is_file() and os.access(binary, os.X_OK)
    use_native = args.native or (built and Path(os.path.realpath(directory / 'c')) == binary)
    if args.native and not built:
        raise CopsError('build the native executable with make first')
    native = set()
    if use_native:
        reply = subprocess.run([binary, '--native-ids'], capture_output=True, text=True, check=True)
        native = {int(word) for word in reply.stdout.split()}
    names = ['c', *(str(n + offset) for n in COMMANDS for offset in (0, JSON_OFFSET))]
    canonical = directory / 'cops'
    if not os.path.lexists(canonical) or (canonical.is_symlink() and Path(os.path.realpath(canonical)) in (script, binary)):
        names.append('cops')
    links = [directory / name for name in names]

    def check_existing(link):
        if not link.is_symlink() or Path(os.path.realpath(link)) not in (script, binary):
            raise CopsError(f'command name already in use: {link}')

    for link in links:
        if os.path.lexists(link):
            check_existing(link)
    with tempfile.TemporaryDirectory(dir=directory, prefix='.cops-link-') as tmp:
        replacement = Path(tmp) / 'link'
        for link in links:
            use_c = use_native and (link.name in ('c', 'cops') or int(link.name) % JSON_OFFSET in native)
            source = binary if use_c else script
            try:
                link.symlink_to(source)
            except FileExistsError:
                check_existing(link)
                if Path(os.path.realpath(link)) != source:
                    replacement.symlink_to(source)
                    replacement.replace(link)
    print(f'{len(links)} commands in {directory}')
    return 0


def add_code_parsers(commands):
    q = commands.add_parser('q', help='search command signatures')
    q.add_argument('terms', nargs='*', metavar='TERM')
    q.add_argument('-n', '--limit', type=positive_int, default=8)
    output_flags(q)
    q.set_defaults(handler=lambda args: query_commands(args, commands))
    lookup = commands.add_parser('id', help='look up a numeric command ID (add 500 for JSON)')
    lookup.add_argument('words', nargs=argparse.REMAINDER)
    lookup.set_defaults(handler=command_ids)
    install = commands.add_parser('link', help='install c and numeric command symlinks in DIR')
    install.add_argument('directory', metavar='DIR', type=Path)
    install.add_argument('--native', action='store_true', help='use the compiled C executable')
    install.set_defaults(handler=install_links)
