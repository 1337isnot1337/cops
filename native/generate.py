"""Generate the native dispatch/search index from this checkout's actual CLI."""
import argparse
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cops import parser, root_help
from cops_frame import GUIDE, POSITIONAL_GUIDE
from cops_github import ISSUE_QUERY, RUN_FIELDS, RUN_PRIORITY, comment_query
from cops_github_reads import (PR_COUNT_FILTER, PR_COUNT_QUERY, PR_PATHS_FILTER, PR_PATHS_QUERY,
                               VIEW_DEFAULTS, recent_query)
from cops_codes import command_metadata, flag_rows, signature, JSON_OFFSET, TOOL_NAMES
from cops_index import COMPACT_LIMIT, COMPACT_MIN, COMPACT_ROWS, DIRECTORY, ROW_LIMIT, SLOT, PARSER_CORE
from cops_source import FOCUS_LIMIT, OUTLINE_LIMIT, REF_LIMIT, SOURCE_SCAN, SOURCE_TYPES, LANGUAGES
from cops_verify import (CTEST_RESULT, CTEST_SUMMARY, EMPTY_GTEST, PYTEST_FOOTER, PYTEST_SUMMARY,
                         SOURCE_ERROR, UNITTEST_SUMMARY)

def literal(s):
    return json.dumps(s, ensure_ascii=False)

def numeric_help(leaf, number):
    previous = leaf.prog
    try:
        leaf.prog = str(number) + ' ' + previous.split(' ', 1)[1]
        return leaf.format_help()
    finally:
        leaf.prog = previous


def help_text(leaf, number):
    # The three invocation names change argparse's usage wrapping. Keep
    # each exact heading and store the common option descriptions once.
    pages = (leaf.format_help(), numeric_help(leaf, number), numeric_help(leaf, number + JSON_OFFSET))
    parts = [page.partition('\n\n') for page in pages]
    bodies = {sep + text for _, sep, text in parts}
    if len(bodies) == 1:
        pages = [usage for usage, _, _ in parts]
        body = bodies.pop()
    else:
        body = ''
    return r' "\0" '.join(map(literal, (body, *pages)))


def constants():
    # Match the build interpreter's Unicode printability, including unassigned characters.
    print('static const unsigned printable_ranges[][2] = {')
    start = None
    special = []
    for point in range(0x110001):
        char = chr(point) if point < 0x110000 else ''
        printable = char and char.isprintable()
        # Byte searches for ASCII words can skip all other Unicode characters.
        if point >= 128 and (char.isspace() or (char != (fold := char.casefold()) and any(c.isascii() for c in fold))):
            special.append(point)
        if printable and start is None:
            start = point
        elif not printable and start is not None:
            print(f'    {{{start}, {point - 1}}},')
            start = None
    print('};')
    print('static const unsigned passage_special[] = {', ', '.join(map(str, special)), '};')
    # Physical log lines keep Unicode spaces. Only folds to ASCII matter.
    folds = [p for p in special if any(c.isascii() for c in chr(p).casefold())]
    print('static const unsigned fold_special[] = {', ', '.join(map(str, folds)), '};')
    print('static const int json_offset =', JSON_OFFSET, ';')
    print('#define SOURCE_ERROR', literal(SOURCE_ERROR))
    print('#define CTEST_RESULT', literal(CTEST_RESULT))
    print('#define CTEST_SUMMARY', literal(CTEST_SUMMARY))
    print('#define EMPTY_GTEST', literal(EMPTY_GTEST))
    print('#define PYTEST_FOOTER', literal(PYTEST_FOOTER))
    print('#define PYTEST_SUMMARY', literal(PYTEST_SUMMARY))
    print('#define UNITTEST_SUMMARY', literal(UNITTEST_SUMMARY))
    print('#define GH_VIEW_DEFAULTS', ', '.join(
        '{' + ', '.join(map(literal, (domain, *fields))) + ', NULL}' for domain, fields in VIEW_DEFAULTS.items()))
    print('#define GH_ISSUE_QUERY', literal('query=' + ISSUE_QUERY))
    print('#define GH_PR_PATHS_QUERY', literal('query=' + PR_PATHS_QUERY))
    print('#define GH_PR_PATHS_FILTER', literal(PR_PATHS_FILTER))
    print('#define GH_PR_COUNT_QUERY', literal('query=' + PR_COUNT_QUERY))
    print('#define GH_PR_COUNT_FILTER', literal(PR_COUNT_FILTER))
    print('#define GH_RUN_FIELDS', literal(RUN_FIELDS))
    print('#define GH_RUN_PRIORITY', ', '.join(
        '{' + literal(key) + ', ' + str(rank) + '}' for key, rank in RUN_PRIORITY.items()))
    print('#define GH_LAST_QUERIES', ', '.join(literal('query=' + comment_query(field))
                                               for field in ('body', 'url', 'count')))
    print('#define GH_RECENT_QUERIES', ', '.join(literal('query=' + recent_query(i & 1, i & 2)) for i in range(4)))
    print('#define SPAN_DIRECTORY', literal(DIRECTORY))
    print(f'enum {{ SPAN_SLOT = {SLOT}, SPAN_LIMIT = {COMPACT_LIMIT}, SPAN_DETAIL = {ROW_LIMIT}, '
          f'SPAN_ROWS = {COMPACT_ROWS}, SPAN_MIN = {COMPACT_MIN}, FOCUS_LIMIT = {FOCUS_LIMIT}, '
          f'OUTLINE_LIMIT = {OUTLINE_LIMIT}, REF_LIMIT = {REF_LIMIT} }};')
    print('#define SOURCE_SCAN_ARGS', ', '.join(map(literal, SOURCE_SCAN)))
    print('#define SOURCE_TYPE_ARGS', ', '.join(map(literal, SOURCE_TYPES)))
    print('#define PARSER_CORE', literal(PARSER_CORE))
    print('#define SOURCE_SUFFIXES', ', '.join(
        '{' + literal(ext) + ', ' + literal(lang) + '}' for ext, lang in LANGUAGES.items()))


if __name__ == '__main__':
    if '--tables' not in sys.argv:
        constants()
        sys.exit(0)

    # Pre-render noninteractive 80-column help from exactly the same parser.
    os.environ.update(COLUMNS='80', NO_COLOR='1', PYTHON_COLORS='0')
    sys.argv[0] = 'cops'
    root = parser()
    menu = next(a for a in root._actions if isinstance(a, argparse._SubParsersAction))
    entries = list(command_metadata(menu))
    rows = list(flag_rows(menu))
    tools = [(name, i) for i, (number, *_) in enumerate(entries) for name in TOOL_NAMES.get(number, ())]
    menus = []
    for group, child in menu.choices.items():
        sub = next((a for a in child._actions if isinstance(a, argparse._SubParsersAction)), None)
        if sub is not None:
            menus.append((group, child, sub))

    print('#include "commands.h"')
    print('const char frame_guide[] =', literal(GUIDE), ';')
    print('const char positional_frame_guide[] =', literal(POSITIONAL_GUIDE), ';')
    print('const char root_help[] =', literal(root_help(menu.choices)), ';')
    print('const char full_help[] =', literal(root.format_help()), ';')
    print('const char groups[] =', literal(' '.join(menu.choices)), ';')
    # Reuse common flag descriptions across commands and JSON aliases.
    flags = {}
    print('const struct flag_row flag_rows[] = {')
    for number, name, text in rows:
        index = flags.setdefault((name, text), len(flags))
        print(f'    {{{number}, {index}}},')
    print('};')
    print('const char *const flag_text[] = {')
    for name, text in flags:
        print('   ', literal(name), r'"\0"', literal(text), ',')
    print('};')
    print('const struct menu menus[] = {')
    for group, child, sub in menus:
        print('    {', literal(group), ',', literal(' '.join(sub.choices)), ',', literal(child.format_help()), '},')
    print('};')
    print('const struct entry entries[] = {')
    for number, command, description, leaf in entries:
        # The ID is supplied at dispatch so the two output modes share these bytes.
        texts = [' '.join(command), description,
                 signature(number, command, leaf, False).split(' ', 1)[1],
                 signature(number, command, leaf, True).split(' ', 1)[1]]
        # Keep one pointer per command. The remaining fields are byte offsets
        # from the command name into the same NUL-separated UTF-8 string.
        offsets = [0]
        for text in texts:
            offsets.append(offsets[-1] + len(text.encode()) + 1)
        packed = r' "\0" '.join([*map(literal, texts), help_text(leaf, number)])
        print('    {', ', '.join(map(str, (number, *offsets[1:]))), ',', packed, '},')
    print('};')
    print('const struct tool_name tool_names[] = {')
    for name, index in tools:
        print('    {', literal(name), ',', index, '},')
    print('};')
    for table in ('entries', 'menus', 'flag_rows', 'tool_names'):
        print(f'const size_t {table}_count = sizeof({table}) / sizeof(*{table});')
