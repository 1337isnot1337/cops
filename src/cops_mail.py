"""Parser metadata and Python entry point for the native Agent Mail client."""
import argparse
import os
from pathlib import Path

from cops import CopsError, positive_int


def lease_seconds(value):
    seconds = positive_int(value)
    if seconds < 60:
        raise argparse.ArgumentTypeError('lease must be at least 60 seconds')
    return seconds


def inbox_page(text):
    if text.startswith('@'):
        return '@' + str(positive_int(text[1:]))
    return positive_int(text)


def delivery_cursor(text):
    text = text.removesuffix('+')
    if not text.isascii() or not text.isdecimal() or int(text) > 2**63 - 1:
        raise argparse.ArgumentTypeError('expected a nonnegative 64-bit delivery cursor')
    return int(text)


def add_mail_parsers(commands):
    group = commands.add_parser('mail', help='Agent Mail')
    verbs = group.add_subparsers(required=True)
    definitions = (
        ('inbox', 'peek unread mail; @ID filters older IDs from the recent page', ('PAGE?', 'N?')),
        ('read', 'read a delivered message by ID', ('ID',)),
        ('reply', 'reply to a message', ('ID', 'BODY')),
        ('send', 'send a message to one agent', ('TO', 'SUBJECT', 'BODY')),
        ('ack', 'acknowledge a delivered message', ('ID',)),
        ('reserve', 'reserve paths for this agent', ('PATH+',)),
        ('release', 'release reservations by ID', ('ID+',)),
        ('agents', 'list project agents', ()),
        ('next', 'take unread messages with a bounded body preview', ('N?',)),
        ('events', 'position at the delivery tail, or read events after CURSOR (page size 1–1000)',
         ('CURSOR?', 'N?')),
    )
    for number, (name, help_text, fields) in enumerate(definitions, 170):
        leaf = verbs.add_parser(name, help=help_text)
        for field in fields:
            label = field.rstrip('?+')
            options = {'metavar': label}
            if field[-1] in '?+':
                options['nargs'] = field[-1]
            if label == 'PAGE':
                options['metavar'] = 'N|@ID'
                options['type'] = inbox_page
            if label == 'CURSOR':
                options['type'] = delivery_cursor
            if label in ('ID', 'N'):
                options['type'] = positive_int
            leaf.add_argument(label.lower(), **options)
        if name == 'inbox':
            display = leaf.add_mutually_exclusive_group()
            display.add_argument('-b', '--bodies', action='store_true',
                                 help='preview up to 320 characters per message without marking it read')
            display.add_argument('-q', '--quiet', action='store_true',
                                 help='omit senders and group adjacent IDs by subject and ACK in text')
        if name == 'events':
            leaf.description = ('No arguments prints the current delivery tail. CURSOR or CURSOR+ reads '
                                'the next metadata page. N defaults to 20 (1–1000).')
        if name == 'reserve':
            leaf.add_argument('-i', action='store_true', dest='ids_only',
                              help='print IDs alone when every path is granted in order')
            leaf.add_argument('--reason')
            leaf.add_argument('--ttl', type=lease_seconds, metavar='SECONDS')
        if name == 'send':
            leaf.add_argument('--thread')
            leaf.add_argument('--topic')
        if name in ('reply', 'send'):
            leaf.add_argument('--key', help='server idempotency key')
        leaf.add_argument('--json', action='store_true', default=argparse.SUPPRESS)
        leaf.set_defaults(handler=mail_call, mail_id=number, mail_fields=fields)


def mail_call(args):
    if getattr(args, 'save', None):
        raise CopsError('mail does not accept --save')
    binary = Path(__file__).resolve().parents[1] / 'build' / 'cops'
    if not os.access(binary, os.X_OK):
        raise CopsError('build mail with make, libcurl and Jansson')
    words = ['-i'] if getattr(args, 'ids_only', False) else []
    if getattr(args, 'bodies', False):
        words.append('-b')
    if getattr(args, 'quiet', False):
        words.append('-q')
    for key in ('thread', 'topic', 'key', 'reason', 'ttl'):
        value = getattr(args, key, None)
        if value is not None:
            words.append(f'--{key}={value}')
    if args.mail_fields:
        words.append('--')
    for field in args.mail_fields:
        value = getattr(args, field.rstrip('?+').lower())
        if isinstance(value, list):
            words.extend(map(str, value))
        elif value is not None:
            words.append(str(value))
    os.execv(binary, [str(binary), '--mail-call', str(args.mail_id),
                      'json' if getattr(args, 'json', False) else 'text', *words])
