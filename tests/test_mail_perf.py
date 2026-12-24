"""Large delivery pages print from the checked response, in runs of safe text."""
import os
from http.server import ThreadingHTTPServer
from pathlib import Path
import subprocess
import threading
import unittest

from tests.test_native_mail_events import EventFixture, event, page


NATIVE = Path(__file__).resolve().parents[1] / 'build/cops'
NAMED = {'\\': r'\\', '\t': r'\t', '\n': r'\n', '\r': r'\r'}
# Each escaped range with its nearest printable neighbors.
EDGES = ('\x00\x1f \x7e\x7f\x80\x9f\xa0\\\t\n\r\u061b\u061c\u061d\u200d\u200e\u200f\u2010'
         '\u2027\u2028\u202e\u202f\u2065\u2066\u206f\u2070\u2122é🧩')


def safe(text):
    def one(char):
        n = ord(char)
        if n < 32 or n == 127:
            return NAMED.get(char, f'\\x{n:02x}')
        if (n < 0xa0 and n > 127 or n in (0x61c, 0x200e, 0x200f) or
                0x2028 <= n <= 0x202e or 0x2066 <= n <= 0x206f):
            return f'\\u{n:04x}'
        return NAMED.get(char, char)
    return ''.join(map(one, text))


def subjects():
    cases = ['', EDGES, EDGES[::-1], 'plain ' * 3000, 'x' * 4095 + '\u2028' + 'y' * 4097]
    cases += [form for char in EDGES for form in (char, char * 2, f'a{char}', f'{char}a', f'a{char}b')]
    return [cases[i % len(cases)] if i < 2 * len(cases) else f'Build {i} is ready for review'
            for i in range(1000)]


class MailPerfTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not NATIVE.is_file() or '179' not in subprocess.check_output([NATIVE, '--native-ids'], text=True).split():
            raise unittest.SkipTest('build the native Agent Mail client')
        cls.server = ThreadingHTTPServer(('127.0.0.1', 0), EventFixture)
        cls.server.tool_error = None
        cls.addClassCleanup(cls.server.server_close)
        cls.addClassCleanup(cls.server.shutdown)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    def call(self, data, *args):
        self.server.requests, self.server.page = [], data
        env = {**os.environ, 'COPS_MAIL_PROJECT': '/project', 'COPS_MAIL_AGENT': 'Worker',
               'COPS_MAIL_URL': f'http://127.0.0.1:{self.server.server_port}/mcp/', 'COPS_MAIL_TOKEN': ''}
        p = subprocess.run([NATIVE, *args], env=env, capture_output=True, timeout=10)
        self.assertEqual(len(self.server.requests), 1)
        return p.returncode, p.stdout, p.stderr

    def test_full_page_keeps_order_flags_and_every_escape(self):
        rows, expected = [], []
        for i, subject in enumerate(subjects(), 1):
            importance, ack = ('normal', 'high', 'urgent', 'low')[i % 4], i % 3 == 0
            sender = f'Lead{EDGES[i % len(EDGES)]}{i}'
            rows.append(event(i * 2, 5000 - i, subject=subject, importance=importance,
                              ack_required=ack, body_md='never print this', **{'from': sender}))
            expected.append(f'{5000 - i}\t{safe(sender)}\t{safe(subject)}' +
                            (f'\t{importance}' if i % 4 in (1, 2) else '') + '\tACK' * ack + '\n')
        for more, tail in ((False, 2000), (True, 2001)):
            text = ''.join(expected) + ('2000+\n' if more else '2000\n')
            self.assertEqual(self.call(page(rows, 2000, more, 1, tail), 'mail', 'events', '0', '1000'),
                             (0, text.encode(), b''))

    def test_invalid_last_row_prints_nothing(self):
        rows = [event(i, i) for i in range(1, 1001)]
        for bad in ({'cursor': 999}, {'message_id': 0}, {'kind': ''}, {'delivered_ts': None}, {'ack_required': 1}):
            with self.subTest(bad=bad):
                data = page([*rows[:-1], dict(rows[-1], **bad)], 1000, False, 1, 1000)
                self.assertEqual(self.call(data, 'mail', 'events', '0', '1000'),
                                 (2, b'', b'cops: invalid Agent Mail delivery page\n'))

    def test_inbox_peek_shares_the_subject_writer(self):
        rows = [{'id': 5000 - i, 'from': 'Lead', 'subject': subject, 'ack_required': False}
                for i, subject in enumerate(subjects())]
        text = ''.join(f"{row['id']}\tLead\t{safe(row['subject'])}\n" for row in rows)
        self.assertEqual(self.call(rows, '170', '1000'), (0, text.encode(), b''))


if __name__ == '__main__':
    unittest.main()
