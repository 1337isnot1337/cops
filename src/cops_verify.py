"""Run a noninteractive check once, keeping its exact merged output on failure."""
import argparse
import os
import subprocess
import tempfile

from cops import CopsError, emit, new_artifact, output_flags, page_number


def add_verify(commands):
    parser = commands.add_parser('verify', allow_abbrev=False, help='run a check, log failures')
    parser.add_argument('-k', '--keep', action='store_true', help='keep the log on success too')
    parser.add_argument('-n', '--tail', type=page_number, metavar='N',
                        help='last lines to show, up to 4096 bytes (default 8 on failure, 0 on success)')
    output_flags(parser)
    parser.add_argument('argv', nargs=argparse.REMAINDER, metavar='COMMAND',
                        help='program and literal arguments, no shell or stdin. Put COPS flags first')
    parser.set_defaults(handler=verify)


def verify(args):
    command = args.argv[1:] if args.argv[:1] == ['--'] else args.argv
    if not command:
        raise CopsError('provide a command to verify')
    try:
        import gzip
    except ImportError:
        raise CopsError('verify requires Python with zlib') from None

    # Only large compressed logs spill to disk. A successful check normally
    # leaves no file, and failures never require re-running a command.
    tail, size, path = b'', 0, None
    with tempfile.SpooledTemporaryFile(max_size=262144) as spool:
        with gzip.GzipFile(fileobj=spool, mode='wb', compresslevel=1, mtime=0) as archive:
            with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT) as child:
                while block := child.stdout.read(65536):
                    size += len(block)
                    tail = (tail + block[-4096:])[-4096:]
                    archive.write(block)
        status = child.returncode
        if args.keep or (status and size):
            spool.seek(0)
            with new_artifact('verify-', suffix='.log.gz') as (output, path):
                while block := spool.read(65536):
                    output.write(block)

    limit = args.tail if args.tail is not None else (8 if status else 0)
    lines = tail.decode('utf-8', 'replace').splitlines()
    preview = lines[-limit:] if limit else []
    clipped = size > len(tail) or len(lines) > limit
    # POSIX subprocesses report signal deaths as negative numbers.
    code = 128 - status if os.name == 'posix' and status < 0 else status
    result = dict(exit_code=code, bytes=size, tail=preview, truncated=clipped, log=path)
    text = ['ok' if not code else f'exit {code}']
    if preview and clipped:
        text.append('...')
    text.extend(preview)
    if path:
        text.append(path)
    emit(args, result, text)
    return code
