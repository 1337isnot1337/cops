"""Generate the native dispatch/search index from this checkout's actual CLI."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cops import parser, root_help
from cops_frame import GUIDE, POSITIONAL_GUIDE
from cops_codes import command_metadata, signature, JSON_OFFSET

def literal(s):
    return json.dumps(s, ensure_ascii=False)

if __name__ == '__main__':
    menu = next(a for a in parser()._actions if isinstance(a, argparse._SubParsersAction))
    # Match the build interpreter's Unicode printability, including unassigned characters.
    print('static const unsigned printable_ranges[][2] = {')
    start = None
    for point in range(0x110001):
        printable = point < 0x110000 and chr(point).isprintable()
        if printable and start is None:
            start = point
        elif not printable and start is not None:
            print(f'    {{{start}, {point - 1}}},')
            start = None
    print('};')
    print('static const int json_offset =', JSON_OFFSET, ';')
    print('static const char frame_guide[] =', literal(GUIDE), ';')
    print('static const char positional_frame_guide[] =', literal(POSITIONAL_GUIDE), ';')
    print('static const char root_help[] =', literal(root_help(menu.choices)), ';')
    print('static const char groups[] =', literal(' '.join(menu.choices)), ';')
    print('static const struct menu menus[] = {')
    for group, child in menu.choices.items():
        sub = next((a for a in child._actions if isinstance(a, argparse._SubParsersAction)), None)
        if sub is not None:
            print('    {', literal(group), ',', literal(' '.join(sub.choices)), '},')
    print('};')
    print('static const struct entry entries[] = {')
    for number, command, description, leaf in command_metadata(menu):
        # The ID is supplied at dispatch so the two output modes share these bytes.
        texts = [' '.join(command), description,
                 signature(number, command, leaf, False).split(' ', 1)[1],
                 signature(number, command, leaf, True).split(' ', 1)[1]]
        print('    {', number, ',', ', '.join(map(literal, texts)), '},')
    print('};')
