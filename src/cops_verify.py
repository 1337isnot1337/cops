"""Run a noninteractive check once, keeping its exact merged output on failure."""
import argparse
import os
import subprocess
import tempfile

from cops import CopsError, emit, new_artifact, output_flags, page_number, positive_int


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
                        help='program and literal arguments, no shell or stdin. Put COPS flags first')
    parser.set_defaults(handler=verify)


def archive_blocks(stream, archive):
    while block := stream.read(65536):
        archive.write(block)
        yield block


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
    tail, path = b'', None
    with tempfile.SpooledTemporaryFile(max_size=262144) as spool:
        with gzip.GzipFile(fileobj=spool, mode='wb', compresslevel=1, mtime=0) as archive:
            with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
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
        if args.keep or (status and size) or (args.edges and clipped):
            spool.seek(0)
            with new_artifact('verify-', suffix='.log.gz') as (output, path):
                while block := spool.read(65536):
                    output.write(block)

    # POSIX subprocesses report signal deaths as negative numbers.
    code = 128 - status if os.name == 'posix' and status < 0 else status
    result = dict(exit_code=code, bytes=size, tail=preview, truncated=clipped, log=path)
    text = ['ok' if not code else f'exit {code}']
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
