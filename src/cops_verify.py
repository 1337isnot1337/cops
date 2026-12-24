"""Run a noninteractive check once, keeping its exact merged output on failure."""
import argparse
import os
import subprocess
import tempfile

from cops import CopsError, emit, new_artifact, output_flags, page_number, positive_int


# unittest appends an optional message and parameter list to the parent test ID.
UNITTEST_SUBTEST = r'( \[.*\])?( \((<subtest>|[A-Za-z_][A-Za-z0-9_]*=.*)\))?'

# Shared with the native runner. Rust and CMake diagnostics span two lines.
SOURCE_ERROR = (r'(:[0-9]+(:[0-9]+)?|\([0-9]+(,[0-9]+)?\)):' '[ \t]+'
                r'(fatal )?error( [A-Za-z]+[0-9]+|\[E[0-9]+\])?:' '[ \t]+[^ \t\r\n]'
                r'|:([0-9]+|\(\.[^()]+\)): (undefined reference to|multiple definition of) ' '[^ \t\r\n]'
                r'|(^|[/\\-])ld(\.bfd)?: cannot find -l' '[^ \t\r\n]'
                r'|\.gold: error: cannot find ' '[^ \t\r\n]'
                r'|\.lld(-[0-9]+)?: error: ((undefined|duplicate) symbol: |unable to find library -l)' '[^ \t\r\n]'
                r'|\.(c|cc|cpp|cxx|h|hh|hpp|hxx):[0-9]+: Failure$'
                r'|\.go:[0-9]+:[0-9]+: (undefined: |cannot |invalid |syntax error: |declared and not used: )'
                r'|\.py:[0-9]+: ([A-Za-z_][A-Za-z0-9_]*\.)*[A-Za-z0-9_]*(Error|Exception)(:|$)'
                r'|^(FAIL|ERROR): (test[A-Za-z0-9_]*|runTest|setUpClass|tearDownClass) '
                r'\([A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)+\)' + UNITTEST_SUBTEST + '$'
                r'|^error(\[E[0-9]+\])?: [^ ]|^ *--> .+\.rs:[0-9]+:[0-9]+$'
                r'|^CMake Error at .+:[0-9]+ \([A-Za-z0-9_]+\):$')
COLOR_ESCAPE = r'\x1b\[[0-9;]*[mK]'
# Match all numbered results. Only a passing row fills the third group.
CTEST_RESULT = ('^ *([0-9]+)/([0-9]+) Test +#[0-9]+: '
                '([^\r\n]+ +Passed +[0-9]+[.][0-9]+ sec\r?$)?')
CTEST_SUMMARY = (' +Passed +[0-9]+[.][0-9]+ sec\r?\n\r?\n'
                 '(The following tests passed:\r?\n([ \t][^\r\n]+\r?\n)+\r?\n)?'
                 '100% tests passed(, 0 tests failed)? out of ([1-9][0-9]{0,3})\r?\n\r?\n'
                 r'Total Test time \(real\) = +[0-9]+[.][0-9]+ sec' '\r?\n$')
# Skipped tests can also give "0 tests" on the PASSED line. Require both counts.
EMPTY_GTEST = ('(^|\n)' r'\[==========\] 0 tests from 0 test suites ran\.( \([0-9]+ ms total\))?'
               '\r?\n' r'\[  PASSED  \] 0 tests\.'
               '(\r?\nWARNING: filter "[^\r\n]*" did not match any test; no tests were run'
               '|(\r?\n){2}  YOU HAVE [1-9][0-9]* DISABLED TESTS?)?[\r\n]*$')
UNITTEST_SUMMARY = ('(^|\n)Ran (0 tests|1 test|[2-9] tests|[1-9][0-9]+ tests) in [0-9]+[.][0-9]+s\r?\n\r?\n'
                    r'OK( \((skipped=[1-9][0-9]*(, expected failures=[1-9][0-9]*)?|expected failures=[1-9][0-9]*)\))?'
                    '\r?\n$')
# A filtered run can start with deselections when only XFAIL or XPASS follows.
PYTEST_COUNTS = (r'([1-9][0-9]* ((passed|skipped|xfailed|xpassed)'
                 r'(, [1-9][0-9]* (passed|skipped|xfailed|xpassed|deselected|warnings?|subtests passed))*'
                 r'|deselected, [1-9][0-9]* (xfailed(, [1-9][0-9]* xpassed)?|xpassed)'
                 r'(, [1-9][0-9]* warnings?)?)'
                 r'|1 test collected|([2-9]|[1-9][0-9]+) tests collected'
                 r'|[1-9][0-9]*/[1-9][0-9]* tests collected \([1-9][0-9]* deselected\))')
PYTEST_TIME = r'( in [0-9]+[.][0-9]+s( \(([0-9]+ days?, )?[0-9]{1,2}:[0-5][0-9]:[0-5][0-9]\))?)'
# The ordinary footer includes elapsed time. Compact output can omit it and end with a log path.
PYTEST_FOOTER = '(^|\n)=+ ' + PYTEST_COUNTS + PYTEST_TIME + ' =+\r?\n$'
PYTEST_SUMMARY = ('(^|\n)' + PYTEST_COUNTS + PYTEST_TIME + '?'
                  '((\r?\neg [^\r\n]+|(\r?\nwarn [^\r\n]+){1,2})?'
                  '\r?\nlog [^\r\n]*cops-pytest-[a-zA-Z0-9_]+)?\r?\n$')


def add_verify(commands):
    parser = commands.add_parser('verify', allow_abbrev=False, help='run a check, log failures')
    parser.add_argument('-k', '--keep', action='store_true', help='keep the log on success too')
    view = parser.add_mutually_exclusive_group()
    view.add_argument('-n', '--tail', type=page_number, metavar='N',
                      help='last lines to show, up to 4096 bytes (default 8 on failure, 0 on success)')
    view.add_argument('-p', '--peek', dest='edges', action='store_const', const=3,
                      help='show first and last 3 lines up to 160 characters, keep log if shortened or undecodable')
    view.add_argument('-e', '--edges', type=positive_int, metavar='N',
                      help='like -p with N lines from each end')
    output_flags(parser)
    parser.add_argument('argv', nargs=argparse.REMAINDER, metavar='COMMAND',
                        help='[NAME=value ...] program and literal arguments, no shell or stdin. Put COPS flags first')
    parser.set_defaults(handler=verify)


def archive_blocks(stream, archive):
    while block := stream.read(65536):
        archive.write(block)
        yield block


def first_diagnostic(stream, copy=None):
    """Find the first source diagnostic, optionally forwarding every byte read."""
    import re
    location = re.compile(SOURCE_ERROR.encode())
    color = re.compile(COLOR_ESCAPE.encode())
    # Skip -Werror, test_errors.py and "0 errors" before the slower regex. Every
    # SOURCE_ERROR branch needs one of these after the word, or a color code.
    error = re.compile(rb'rror([:\[\r\n\x1b]| [A-Za-z\x1b]|\Z)')

    def possible(data):
        # GNU ld can report a missing symbol or library without the word "error".
        return (b'rror' in data and error.search(data) or b'Exception' in data or b'.go' in data
                or b'FAIL:' in data or b'ERROR:' in data
                or b'defin' in data or b'find -l' in data or b': Failure' in data)

    def read(method, limit):
        block = method(limit)
        if copy is not None and block:
            copy(block)
        return block

    header = paragraph = None
    while block := read(stream.read, 65536):
        # Finish the current line, then skip any excess before the next block.
        if not block.endswith(b'\n'):
            rest = read(stream.readline, 4096)
            block += rest
            while rest and not rest.endswith(b'\n'):
                rest = read(stream.readline, 65536)
        if not header and not possible(block):
            continue
        for raw in block.removesuffix(b'\n').split(b'\n'):
            previous, header = header, None
            if not previous and not possible(raw):
                continue
            row = color.sub(b'', raw[:4096].rstrip(b'\r'))
            cmake = previous and previous.startswith('CMake ')
            detail = cmake and row.startswith(b'  ') and row.strip(b' \t')
            if paragraph and not detail:
                return paragraph
            match = location.search(row)
            if not detail and not match:
                continue
            line = row.decode('utf-8', 'surrogateescape')
            if not line.expandtabs().isprintable():
                if paragraph:
                    return paragraph
                continue
            if detail:
                # Keep the first row for deduplication and join wrapped paths.
                if not paragraph:
                    paragraph = previous, line, line
                else:
                    reason = paragraph[2] + ' ' + line.lstrip(' \t')
                    if len(reason.encode()) > 4096:
                        return paragraph
                    paragraph = previous, paragraph[1], reason
                header = previous
                continue
            if line.startswith(('FAIL: ', 'ERROR: ')) and not match.start():
                return (line,)
            if not match.start() and not line.lstrip('/\\-').startswith('ld'):
                if line.startswith(('error', 'CMake ')):
                    header = line
                    continue
                if not previous or cmake or not line.lstrip(' ').startswith('--> '):
                    continue
                return previous, line
            return (line,)
    return paragraph


def strip_color(text):
    import re
    return re.sub(COLOR_ESCAPE, '', text)


def hidden_diagnostic(found, preview):
    if not found:
        return None
    from cops_reads import clip_line
    visible = [strip_color(line) for line in preview]
    if len(found) >= 2:
        if found[:2] in zip(visible, visible[1:]):
            return None
        if len(found) == 3:
            line = found[0] + ' ' + found[2].lstrip(' \t')
        else:
            line = found[1].partition('--> ')[2] + ': ' + found[0]
    else:
        if found[0] in visible:
            return None
        line = found[0]
    return clip_line(line, 240)


def ctest_count(program, tail, size):
    if os.path.normcase(os.path.basename(program)) not in ('ctest', 'ctest.exe'):
        return None
    if size != len(tail) or b'\0' in tail:
        return None
    import re
    tail = re.sub(COLOR_ESCAPE.encode(), b'', tail)
    empty = (b'No tests were found!!!', b'Total Tests: 0')
    prefix, _, last = tail.rstrip(b'\r\n').rpartition(b'\n')
    if any(marker in prefix for marker in empty):
        return None
    rows = re.findall(CTEST_RESULT.encode(), tail, re.MULTILINE)
    if last in empty:
        return None if rows or b'% tests passed' in tail else 0
    match = re.search(CTEST_SUMMARY.encode(), tail)
    if match and match.end() == len(tail) and tail.count(b'% tests passed') == 1:
        total = int(match[4])
        if len(rows) == total and all(passed and int(n) == i and int(t) == total
                                      for i, (n, t, passed) in enumerate(rows, 1)):
            return total


def empty_gtest(tail, size):
    if size != len(tail) or b'0 tests from 0 test suites ran.' not in tail or b'\0' in tail:
        return False
    import re
    tail = re.sub(COLOR_ESCAPE.encode(), b'', tail)
    # A build can run several binaries and only the last filter can be empty.
    return tail.count(b'[  PASSED  ]') == 1 and re.search(EMPTY_GTEST.encode(), tail) is not None


def _test_command(command):
    if os.path.basename(command[0]) != 'env':
        return command
    import re
    start = 1
    while start < len(command) and re.match(r'[A-Za-z_][A-Za-z_0-9]*=', command[start]):
        start += 1
    return command[start:] or command


def python_test_summary(command, tail, size):
    import re
    if b'\0' in tail:
        return None
    name = os.path.normcase(os.path.basename(command[0]))
    if os.name == 'nt':
        name = name.removesuffix('.exe')
    unit = False
    if re.fullmatch(r'python([0-9][0-9.]*t?d?)?', name):
        i = 1
        while i < len(command) and re.fullmatch(r'-[bBdEIOPqRsSuv]+', command[i]):
            i += 1
        if i + 1 >= len(command) or command[i] != '-m' or command[i + 1] not in ('unittest', 'pytest'):
            return None
        unit = command[i + 1] == 'unittest'
    elif name not in ('pytest', 'py.test'):
        return None
    clipped = size != len(tail)
    tail = re.sub(COLOR_ESCAPE.encode(), b'', tail)
    if unit:
        pattern = UNITTEST_SUMMARY
    else:
        pattern = PYTEST_FOOTER if tail.endswith((b'=\n', b'=\r\n')) else PYTEST_SUMMARY
    match = re.search(pattern.encode(), tail)
    if match and match.end() == len(tail) and (not clipped or match.end(1)):
        counts = match[2] + (b', ' + match[4] if unit and match[4] else b'')
        if len(counts) <= 160:
            return 'unittest_summary' if unit else 'pytest_summary', counts.decode('ascii')


def verify(args):
    env = None
    start = 0
    if args.argv[:1] == ['--']:
        start = 1
    else:
        for arg in args.argv:
            name, sep, value = arg.partition('=')
            if not sep or not name.isascii() or not name.isidentifier():
                break
            if env is None:
                env = os.environ.copy()
            env[name.upper() if os.name == 'nt' else name] = value
            start += 1
    command = args.argv[start:]
    if not command:
        raise CopsError('provide a command to verify')
    try:
        import gzip
    except ImportError:
        raise CopsError('verify requires Python with zlib') from None

    # Only large compressed logs spill to disk. A successful check normally
    # leaves no file, and failures never require re-running a command.
    tail, path, diagnostic = b'', None, None
    with tempfile.SpooledTemporaryFile(max_size=262144) as spool:
        with gzip.GzipFile(fileobj=spool, mode='wb', compresslevel=1, mtime=0) as archive:
            with subprocess.Popen(command, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT) as child:
                blocks = archive_blocks(child.stdout, archive)
                if args.edges:
                    from cops_reads import clip_line, stream_edges
                    total, first, last = stream_edges(blocks, args.edges, args.edges, 160)
                else:
                    for block in blocks:
                        tail = (tail + block[-4096:])[-4096:]
                size = archive.tell()
        status = child.returncode
        if args.edges:
            omitted = total - len(first) - len(last)
            clipped = bool(omitted)
            shown = []
            for raw in [*first, *last]:
                row = raw.removesuffix(b'\n')
                text = row.decode('utf-8', 'replace')
                # CRLF is a line ending. A bare CR or replaced byte is
                # information the displayed text cannot reproduce.
                if raw.endswith(b'\r') or text.encode() != row:
                    clipped = True
                text = text.removesuffix('\r')
                clipped |= len(text) > 160
                shown.append(clip_line(text, 160))
            head, preview = shown[:len(first)], shown[len(first):]
        else:
            limit = args.tail if args.tail is not None else (8 if status else 0)
            lines = tail.decode('utf-8', 'replace').splitlines()
            preview = lines[-limit:] if limit else []
            clipped = size > len(tail) or len(lines) > limit
            if status and clipped and args.tail is None:
                spool.seek(0)
                with gzip.GzipFile(fileobj=spool, mode='rb') as stream:
                    diagnostic = hidden_diagnostic(first_diagnostic(stream), preview)
        if args.keep or (status and size) or (args.edges and clipped):
            spool.seek(0)
            with new_artifact('verify-', suffix='.log.gz') as (output, path):
                while block := spool.read(65536):
                    output.write(block)

    # POSIX subprocesses report signal deaths as negative numbers.
    code = 128 - status if os.name == 'posix' and status < 0 else status
    result = dict(exit_code=code, bytes=size, tail=preview, truncated=clipped, log=path)
    text = ['ok' if not code else f'exit {code}']
    if not code and args.tail is None and not args.edges:
        command = _test_command(command)
        summary = python_test_summary(command, tail, size)
        count = ctest_count(command[0], tail, size)
        if summary:
            field, counts = summary
            result[field] = counts
            if counts.startswith('0 tests'):
                result['no_tests'] = True
            text[0] = f'ok ({counts})'
        elif count:
            result['ctest_summary'] = f'{count} passed'
            text[0] = f'ok ({count} passed)'
        elif count == 0 or empty_gtest(tail, size):
            result['no_tests'] = True
            text[0] = 'ok (0 tests)'
    if diagnostic:
        result['first_error'] = diagnostic
        text.append(diagnostic)
    if args.edges:
        result.update(head=head, omitted=omitted)
        text.extend(head)
        if omitted:
            text.append(f'... {omitted} more')
    elif preview and clipped:
        text.append('...')
    text.extend(preview)
    if path:
        text.append(path)
    emit(args, result, text)
    return code
