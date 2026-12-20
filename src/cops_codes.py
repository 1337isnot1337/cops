"""Stable decimal command names for token-budgeted shell calls."""
import argparse
import os
import subprocess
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
    (26, '', 'pytest symbol outline focus'),
    (10, '', 'match lines paths tree checks steps workflows body where at tb files ssh check'),
    (30, 'repo', 'lines last changed root branch upstream origin sha count tree-files commit-files divergence history untracked refs tracked-count trees tip contains inspect check review'),
    (52, 'repo', 'brief'),
    (53, '', 'verify hits batch tokens'),
    (60, 'gh', 'commit-files dir file default name comment workflows rate view'),
    (70, 'issue', 'body title state labels assignees dates recent list comments inspect'),
    (80, 'run', 'status steps latest jobs list inspect watch'),
    (90, 'pr', 'body head branches files reviews checks find-head list state merge-sha inspect'),
    (110, 'text', 'headings defs lean section'),
    (114, '', 'windows'),
    (115, 'json', 'shape rows tally stats'),
    (119, '', 'peek'),
    (120, 'fs', 'count latest hash mode size lines info'),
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
        return query_argv(argv)
    if len(code) > 3 or code.startswith('0'):
        raise CopsError(f'unknown command ID: {code}')
    number = int(code)
    json_mode = number >= JSON_OFFSET
    command = COMMANDS.get(number - JSON_OFFSET if json_mode else number)
    if command is None:
        raise CopsError(f'unknown command ID: {code}')
    return query_argv([*(['--json'] if json_mode else []), *command, *argv])


def short_flag(word):
    return len(word) == 2 and word[0] == '-' and word[1].isascii() and word[1].isalpha()


def query_argv(argv):
    """Keep literal options in a lookup together before argparse runs."""
    start = 2 if argv[:2] == ['--json', 'q'] else 1
    if len(argv) < start + 3 or argv[start - 1] != 'q':
        return argv
    if argv[start] in ('-f', '--flags') and argv[start + 1].isdecimal():
        end = start + 2
        while end < len(argv) and short_flag(argv[end]) and argv[end] != '-h':
            if argv[end] == '-n' and end + 1 < len(argv):
                value = argv[end + 1]
                if not (short_flag(value) or value.startswith('--')):
                    break
            end += 1
        if end > start + 2:
            return [*argv[:start + 1], ' '.join(argv[start + 1:end]), *argv[end:]]
    if argv[-1].startswith('-'):
        phrase = ' '.join(argv[start:]).casefold()
        if any(phrase in names for names in TOOL_NAMES.values()):
            return [*argv[:start], phrase]
    return argv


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


# Exact shell command searches narrow a lookup. They never change command dispatch.
TOOL_NAMES = {
    3: ('jq',), 7: ('du', 'df'), 10: ('rg', 'grep', 'ripgrep'), 11: ('cat', 'sed'),
    26: ('test', 'tests'), 30: ('git show',), 32: ('git diff --name-only', 'git diff --name-status'),
    33: ('git rev-parse --show-toplevel',), 34: ('git branch', 'git branch --show-current'),
    36: ('git remote get-url origin',), 37: ('git rev-parse',), 38: ('git rev-list --count',),
    39: ('git ls-tree',), 40: ('git show', 'git show --name-only'), 42: ('git log', 'git log --oneline'),
    44: ('git branch',), 46: ('git worktree list',), 47: ('git ls-remote',),
    48: ('git merge-base --is-ancestor',), 50: ('git diff --stat', 'git diff --check'),
    51: ('git diff', 'git status', 'git status --short', 'git status -sb'), 53: ('test', 'tests'),
    114: ('sed',), 116: ('jq',), 121: ('ls',), 122: ('sha256sum',), 125: ('wc',),
    126: ('stat',), 132: ('ps',), 133: ('ps',), 153: ('git diff --cached', 'git diff --staged'),
}

# Query words agents use before they know the CLI spelling.
SEARCH_HINTS = {
    56: 'codex claude gemini antigravity agy transcript logs jsonl compare token usage savings cost usd price input output cache',
    55: 'batch local reads prepare handoff task prompt combine commands multiple files frame',
    54: 'search multiple literal terms counts samples examples each first last matching lines files logs gzip pipe',
    53: 'run command local project suite unittest build check exit status failure log quiet tail peek preview first last edges',
    52: 'task prompt source files implementation documentation tests project context',
    1: 'batch',
    4: 'notes memory paragraphs passages search terms multiple words across lines file locations',
    6: 'code',
    7: 'filesystem disk free space capacity usage',
    10: 'regex source code search context whole word count matches locations page scopes functions declarations per file examples files containing match column preview long lines tail last matching logs ranges',
    11: 'source code read file single line range tail last lines numbered',
    12: 'github pull request pr commit changed files paths count page',
    13: 'git local revision tree paths files count page',
    18: 'find',
    20: 'crash',
    21: 'list locate find files search filenames glob count paths page',
    26: 'run local project suite python',
    27: 'python source code method definition git revision index',
    28: 'source code map expand body methods functions classes symbols signatures api locations ranges count git revision index',
    29: 'source code symbol lookup callers usages references definitions method function tests compact signatures locations count git revision index compare diff grep lines search inside declaration',
    30: 'git committed file lines range bytes',
    32: 'staged changes',
    37: 'git resolve multiple revisions commits full hashes object ids',
    42: 'git log history commits hashes',
    43: 'files',
    50: 'git staged unstaged changes diff check whitespace paths',
    51: 'git status review staged unstaged changes patch diff check whitespace history log paths locations changed lines ranges symbols functions methods declarations quiet clean',
    62: 'github remote file lines range source',
    68: 'github issue pr run view state title labels assignees checks jobs select multiple fields',
    76: 'github issue comments count url link preview',
    84: 'github actions run list commit sha checks jobs totals attempts',
    85: 'github actions run jobs steps summary failures inspect brief',
    86: 'github actions run watch changes jobs steps failures brief',
    113: 'markdown md outline headings chapters section contents',
    114: 'source code read multiple files locations ranges lines snippets context batch enclosing function method class scope git windows revision index bare head tail first last clip width',
    115: 'inspect json schema keys fields length structure',
    116: 'select records json lines jsonl ndjson table head tail filter columns count bare header',
    117: 'count frequency histogram aggregate group by top values log records jsonl ndjson filters',
    118: 'sum minimum maximum totals group numeric columns JSONL tokens costs',
    119: 'peek first last head tail cut logs sample long lines stdin pipe preview files gzip',
    121: 'newest recently changed modified files mtime timestamps size mode permissions hidden dotfiles',
    122: 'checksum sha256',
    123: 'permissions',
    125: 'line counts files',
    126: 'file metadata batch mtime timestamps permissions mode size bytes lines sha256 checksum hash symlink',
    132: 'memory ram rss',
    133: 'memory ram rss',
    144: 'service state units status usage pid memory ram cpu tasks',
    170: 'unread messages preview bodies peek',
}


def lookup_menu(command=None):
    from cops import parser
    return next(a for a in parser(command)._actions if isinstance(a, argparse._SubParsersAction))


def command_metadata(root_menu=None, *, numbers=None):
    # Native help supplies a complete menu. A targeted query only needs the
    # groups that own its IDs, even when several IDs use the same parser.
    if root_menu is None and numbers is None:
        root_menu = lookup_menu()
    menus = {}
    for number, command in COMMANDS.items():
        if numbers is not None and number not in numbers:
            continue
        menu, name = root_menu, command[0]
        if menu is None:
            if name not in menus:
                menu = lookup_menu(name)
                menus.update(dict.fromkeys(menu.choices, menu))
            menu = menus[name]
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
        hints = SEARCH_HINTS.get(number, '')
        # A Git phrase must not add its flags to unrelated substring searches.
        tools = ' '.join(name for name in TOOL_NAMES.get(number, ()) if ' ' not in name)
        yield number, command, f'{description} {hints} {tools}', leaf


def fixed_options(command, leaf):
    fixed = {a for a in leaf._actions if set(command).intersection(a.option_strings)}
    for group in leaf._mutually_exclusive_groups:
        if fixed.intersection(group._group_actions):
            fixed.update(group._group_actions)
    return fixed


def flag_rows(menu=None, *, numbers=None):
    """Generate the native and Python flag index from the same parser actions."""
    for number, command, _, leaf in sorted(command_metadata(menu, numbers=numbers)):
        fixed = fixed_options(command, leaf)
        fmt = argparse.HelpFormatter(prog=str(number), width=10000)
        for action in leaf._actions:
            if (not action.option_strings or action in fixed or action.dest == 'help'
                    or action.help == argparse.SUPPRESS):
                continue
            name = next((s[2:].casefold() for s in action.option_strings if s.startswith('--')), '')
            # Older argparse repeats the metavar after every alias.
            label = ', '.join(action.option_strings)
            if action.nargs != 0:
                label += ' ' + fmt._format_args(action, fmt._get_default_metavar_for_optional(action))
            help_text = ' '.join(fmt._expand_help(action).split()) if action.help else ''
            yield number, name, label + (' # ' + help_text if help_text else '')


def signature(shown, command, leaf, options):
    if command == ('tokens',):
        flag = ' [-d] [--usd | -w READ,OUTPUT[,WRITE]] [-m PERCENT]' if options else ''
        return f'{shown}{flag} FILE... [:: FILE...] # tokens'
    if command == ('batch',):
        # Argparse renders REMAINDER as just "..." and hides the separator.
        mode = ' [-p | -f]' if options and shown < JSON_OFFSET else ''
        return f'{shown}{mode} ID [ARG...] [:: ID ...] # batch'
    # Retain argparse's grouping, choices and arity; fixed and global options are implicit.
    fixed = fixed_options(command, leaf)
    actions = [a for a in leaf._actions if a not in fixed and a.dest not in ('help', 'json', 'save', 'save_gz')
               and (options or not a.option_strings or a.required)]
    groups = [g for g in leaf._mutually_exclusive_groups if all(a in actions for a in g._group_actions)]
    fmt = argparse.HelpFormatter(prog=str(shown), width=10000)
    fmt.add_usage(None, actions, groups, prefix='')
    usage = fmt.format_help().strip()
    if command == ('ssh',):
        usage += ' [-- COMMAND ARG...]'
    elif command == ('verify',):
        usage = usage.removesuffix('...') + 'COMMAND [ARG...]'
    label = 'check (COPS only)' if command == ('check',) else ' '.join(command)
    return usage + ' # ' + label


def lookup_ids(keys):
    return {number for number in COMMANDS if str(number) in keys or str(number + JSON_OFFSET) in keys}


def query_commands(args):
    words = ' '.join(args.terms)
    terms = words.casefold().split()
    if args.flags:
        key = terms.pop(0) if terms and terms[0].isascii() and terms[0].isdecimal() else ''
        aliases = set(words.split()[1:]) if key and terms and all(map(short_flag, terms)) else set()
        rows = []
        for number, name, text in flag_rows(numbers=lookup_ids({key}) if key else None):
            if key and terms == [name]:
                return emit_signatures(args, [f'{key} {text}'], 0)
            if aliases:
                if text[:2] in aliases and text[2:3] in ('', ',', ' '):
                    rows.append(f'{key} {text}')
            elif all(term in text.casefold() for term in terms):
                rows.append(f'{key or number} {text}')
        return emit_signatures(args, rows[:args.limit], max(0, len(rows) - args.limit))
    if not terms:
        names = list(lookup_menu().choices)
        emit(args, {'groups': names}, [' '.join(names)])
        return 0
    by_id = all(term.isascii() and term.isdecimal() for term in terms)
    matches = []
    if by_id:
        index = {str(n + offset): (0, n + offset, command, leaf)
                 for n, command, _, leaf in command_metadata(numbers=lookup_ids(set(terms))) for offset in (0, JSON_OFFSET)}
        for term in terms:
            if term in index:
                matches.append(index[term])
            elif len(terms) > 1:
                raise CopsError(f'unknown command ID: {term}')
    else:
        phrase = ' '.join(terms)
        tools = {n for n, names in TOOL_NAMES.items() if phrase in names}
        for number, command, description, leaf in command_metadata(numbers=tools or None):
            if not tools and not all(t in description for t in terms):
                continue
            label = ' '.join(command)
            rank = 0 if terms == list(command) else 1 if all(t in label for t in terms) else 2
            matches.append((rank, number, command, leaf))
        matches.sort(key=lambda row: row[:2])
    signatures = [signature(shown, command, leaf, args.options or (by_id and not args.brief))
                  for _, shown, command, leaf in matches[:args.limit]]
    return emit_signatures(args, signatures, len(matches) - len(signatures))


def emit_signatures(args, signatures, more):
    lines = [*signatures, *([f'+{more}'] if more else [])]
    emit(args, {'signatures': signatures, 'more': more}, lines, end='\n' if lines else '')
    return 0 if signatures else 1


def install_links(args):
    import tempfile
    directory = args.directory.expanduser()
    directory.mkdir(parents=True, exist_ok=True)
    root = Path(__file__).resolve().parents[1]
    script, binary = root / 'cops.py', root / 'build/cops'
    built = binary.is_file() and os.access(binary, os.X_OK)
    use_native = args.native or (built and Path(os.path.realpath(directory / 'c')) == binary)
    if args.native and not built:
        raise CopsError('build the native executable with make first')
    if use_native:
        # Verify the executable before replacing links. It serves cached help
        # for every number and dispatches remaining handlers to Python.
        subprocess.run([binary, '--native-ids'], stdout=subprocess.DEVNULL, check=True)
    source = binary if use_native else script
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
    detail = q.add_mutually_exclusive_group()
    detail.add_argument('-o', '--options', action='store_true', help='include option flags in keyword results')
    detail.add_argument('-q', '--brief', action='store_true', help='omit optional flags from numbered results')
    detail.add_argument('-f', '--flags', action='store_true',
                        help='find flags by name or meaning, or look up short flags as in 8 -f 29 -e -C')
    q.add_argument('-n', '--limit', type=positive_int, default=8)
    output_flags(q)
    q.set_defaults(handler=lambda args: query_commands(args))
    lookup = commands.add_parser('id', help='look up command IDs')
    lookup.add_argument('words', nargs=argparse.REMAINDER)
    lookup.set_defaults(handler=command_ids)
    install = commands.add_parser('link', help='link c and numeric IDs')
    install.add_argument('directory', metavar='DIR', type=Path)
    install.add_argument('--native', action='store_true', help='use the compiled C executable')
    install.set_defaults(handler=install_links)
