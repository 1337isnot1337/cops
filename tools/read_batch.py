"""Run local COPS reads in sequence. Separate argument lists with a standalone ::.

    python tools/read_batch.py 28 -l app.py :: 114 -p2 app.py:1-40

Text reads run in order with no extra output. The first error determines
the exit status. Interrupts stop the batch. Omit explicit saves, Git
revisions, remote hosts and stdin. Long previews can create recovery files.

For scripts, use --frame before the first ID. Each @ID STATUS OUT ERR header ends in LF.
Exactly OUT bytes of UTF-8 stdout and ERR bytes of UTF-8 stderr follow.
Read the lengths even if a line looks like a header. An unsupported or
missing ID is shown as ?.
"""
import io
import os
from pathlib import Path
import sys
from contextlib import redirect_stderr, redirect_stdout

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import cops
from cops_codes import expand_command

READS = '10 11 18 19 20 24 25 27 28 29 52 54 110 111 112 113 114 115 116 117 118 119 122 123 124 125 126'.split()


def read(words):
    if not words or words[0] not in READS:
        print('expected a local read ID', file=sys.stderr)
        return 2
    argv = expand_command(words, '')
    try:
        args = cops.parser(argv[0]).parse_args(argv)
    except SystemExit as exc:
        return exc.code
    # Check parsed flags so abbreviations and --option=value are covered too.
    if (hasattr(args, 'save') or hasattr(args, 'save_gz') or getattr(args, 'host', None)
            or getattr(args, 'git', False) or getattr(args, 'json', False)
            or (words[0] == '54' and '-' in args.paths)
            or getattr(args, 'words', None) == ['-'] or (words[0] == '119' and not args.files)):
        print('batch requires local text reads without saves, Git revisions or stdin', file=sys.stderr)
        return 2
    return cops.execute(args)


def framed_read(words):
    code = words[0] if words and words[0] in READS else '?'
    out, err = (io.TextIOWrapper(io.BytesIO(), encoding='utf-8', errors='backslashreplace',
                                 newline='\n', write_through=True) for _ in range(2))
    with redirect_stdout(out), redirect_stderr(err):
        rc = read(words)
    a, b = out.buffer.getvalue(), err.buffer.getvalue()
    header = f'@{code} {rc} {len(a)} {len(b)}\n'.encode()
    sys.stdout.buffer.write(header + a + b)
    sys.stdout.buffer.flush()
    return rc


def main(argv):
    sys.stdout.reconfigure(encoding='utf-8', errors='backslashreplace', newline='\n')
    sys.stderr.reconfigure(encoding='utf-8', errors='backslashreplace', newline='\n')
    dispatch = read
    if argv[:1] == ['--frame']:
        dispatch, argv = framed_read, argv[1:]
    if not argv or argv in (['-h'], ['--help']):
        print(__doc__, 'IDs', *READS)
        return 0 if argv else 2
    with open(os.devnull, 'rb') as empty:
        os.dup2(empty.fileno(), 0)
    os.environ.update(GIT_NO_LAZY_FETCH='1', GIT_OPTIONAL_LOCKS='0')
    sys.argv[0] = str(ROOT / 'cops.py')
    status = start = 0
    for i, word in enumerate([*argv, '::']):
        if word != '::':
            continue
        words, start = argv[start:i], i + 1
        rc = dispatch(words)
        sys.stdout.flush()
        if rc == 130:
            return rc
        status = status or rc
    return status


if __name__ == '__main__':
    try:
        sys.exit(main(sys.argv[1:]))
    except BrokenPipeError:
        sys.exit(cops.close_pipe())
