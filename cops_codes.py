"""Stable decimal command names for token-budgeted shell calls."""
import argparse
import os
from pathlib import Path

from cops import CopsError

# IDs are public API. Append within a free range or start a new range.
# Each row gives the first ID, shared command prefix and consecutive verbs.
GROUPS = (
    (1, 'job', 'status watch'),
    (3, 'json', 'get'),
    (4, 'context', 'search'),
    (5, 'discussion', 'read'),
    (6, 'http', 'status'),
    (7, 'disk', 'inspect'),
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
)

COMMANDS = {first + i: tuple(filter(None, (prefix, word)))
            for first, prefix, words in GROUPS for i, word in enumerate(words.split())}
COMMANDS.update({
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


def install_links(args):
    directory = args.directory.expanduser()
    directory.mkdir(parents=True, exist_ok=True)
    source = Path(__file__).resolve().with_name('cops.py')
    names = ['c', *(str(n + offset) for n in COMMANDS for offset in (0, JSON_OFFSET))]
    links = [directory / name for name in names]

    def check_existing(link):
        if not link.is_symlink() or not link.exists() or not link.samefile(source):
            raise CopsError(f'command name already in use: {link}')

    for link in links:
        if os.path.lexists(link):
            check_existing(link)
    for link in links:
        try:
            link.symlink_to(source)
        except FileExistsError:
            check_existing(link)
    print(f'{len(links)} commands in {directory}')
    return 0


def add_code_parsers(commands):
    lookup = commands.add_parser('id', help='look up a numeric command ID (add 500 for JSON)')
    lookup.add_argument('words', nargs=argparse.REMAINDER)
    lookup.set_defaults(handler=command_ids)
    install = commands.add_parser('link', help='install c and numeric command symlinks in DIR')
    install.add_argument('directory', metavar='DIR', type=Path)
    install.set_defaults(handler=install_links)
