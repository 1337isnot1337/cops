"""Exercise durable delivery pages without accessing a real mailbox."""
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest


ROOT = Path(__file__).resolve().parents[1]
NATIVE = ROOT / 'build/cops'
PYTHON = ROOT / 'cops.py'


class EventFixture(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.server.requests.append(req)
        result = {'content': [{'type': 'text', 'text': json.dumps(self.server.page)}]}
        if self.server.tool_error:
            result.update(isError=True, content=[{'type': 'text', 'text': self.server.tool_error}])
        body = json.dumps({'jsonrpc': '2.0', 'id': req['id'], 'result': result}).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def event(cursor, message_id, **extra):
    return dict({'cursor': cursor, 'message_id': message_id, 'kind': 'project', 'from': 'Lead',
                 'subject': 'Ready', 'importance': 'normal', 'ack_required': False,
                 'delivered_ts': '2026-01-01T00:00:00Z'}, **extra)


def page(rows=(), next_cursor=0, more=False, oldest=None, tail=0):
    return {'events': list(rows), 'next_cursor': next_cursor, 'has_more': more,
            'oldest_available_cursor': oldest, 'tail_cursor': tail}


class NativeMailEvents(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not NATIVE.is_file() or '179' not in subprocess.check_output([NATIVE, '--native-ids'], text=True).split():
            raise unittest.SkipTest('build the native Agent Mail client')
        links = tempfile.TemporaryDirectory()
        cls.addClassCleanup(links.cleanup)
        cls.links = Path(links.name)
        for n in ('179', '679'):
            (cls.links / n).symlink_to(NATIVE)
        cls.server = ThreadingHTTPServer(('127.0.0.1', 0), EventFixture)
        cls.addClassCleanup(cls.server.server_close)
        cls.addClassCleanup(cls.server.shutdown)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    def setUp(self):
        self.server.requests = []
        self.server.tool_error = None
        self.server.page = page()

    def call(self, *cmd, agent='Worker'):
        env = {**os.environ, 'COPS_MAIL_PROJECT': '/project', 'COPS_MAIL_AGENT': agent,
               'COPS_MAIL_URL': f'http://127.0.0.1:{self.server.server_port}/mcp/', 'COPS_MAIL_TOKEN': ''}
        return subprocess.run(cmd, env=env, capture_output=True, timeout=5)

    def request(self, agent='Worker', **options):
        req, = self.server.requests
        self.assertEqual((req['method'], req['params']), ('tools/call', {
            'name': 'fetch_inbox_events', 'arguments': {'project_key': '/project',
                                                       'agent_name': agent, **options}}))
        self.server.requests.clear()

    def test_empty_fresh_retained_and_pruned_positions(self):
        for oldest, tail in ((None, 0), (3, 25), (None, 25)):
            self.server.page = page(next_cursor=tail, oldest=oldest, tail=tail)
            for command in ([self.links/'179'], [NATIVE, 'mail', 'events'], [PYTHON, 'mail', 'events']):
                p = self.call(*command)
                self.assertEqual((p.returncode, p.stdout, p.stderr), (0, f'{tail}\n'.encode(), b''))
                self.request(position_now=True)
            p = self.call(self.links/'679')
            self.assertEqual((p.returncode, json.loads(p.stdout)), (0, self.server.page))
            self.request(position_now=True)

    def test_full_page_then_new_message_and_another_recipient(self):
        subject = 'line\n@999+\r\t\\\0\x1b\x7f\x9b\u2028\u202e🧩'
        safe_subject = r'line\n@999+\r\t\\\x00\x1b\x7f\u009b\u2028\u202e' + '🧩'
        events = [event(11, 23, subject=subject, importance='urgent', ack_required=True),
                  event(24, 8, importance='high')]
        self.server.page = page(events, 24, True, 3, 40)
        for cmd in ([self.links/'179', '--', '0', '2'], [PYTHON, 'mail', 'events', '0', '2']):
            p = self.call(*cmd)
            self.assertEqual((p.returncode, p.stdout, p.stderr),
                             (0, f'23\tLead\t{safe_subject}\turgent\tACK\n8\tLead\tReady\thigh\n24+\n'.encode(), b''))
            self.request(after=0, limit=2)
        self.server.page = page([event(40, 6), event(59, 31)], 59, False, 3, 70)
        p = self.call(self.links/'179', '24+', '2')
        self.assertEqual((p.returncode, p.stdout), (0, b'6\tLead\tReady\n31\tLead\tReady\n59\n'))
        self.request(after=24, limit=2)
        self.server.page = page(next_cursor=59, oldest=5, tail=75)
        p = self.call(self.links/'179', '59', agent='Other')
        self.assertEqual((p.returncode, p.stdout), (0, b''))
        self.request('Other', after=59, limit=20)

    def test_short_page_can_continue_and_large_page_json_is_complete(self):
        self.server.page = page([event(5, 99)], 5, True, 1, 12)
        p = self.call(PYTHON, 'mail', 'events', '3+', '1000')
        self.assertEqual((p.returncode, p.stdout), (0, b'99\tLead\tReady\n5+\n'))
        self.request(after=3, limit=1000)
        rows = [event(i, 1001-i) for i in range(1, 1001)]
        self.server.page = page(rows, 1000, False, 1, 1002)
        p = self.call(self.links/'679', '0', '1000')
        self.assertEqual((p.returncode, json.loads(p.stdout), p.stderr), (0, self.server.page, b''))
        self.request(after=0, limit=1000)

    def test_json_is_body_free_metadata_allowlist(self):
        clean = page([event(7, 2, subject='')], 7, False, 2, 19)
        self.server.page = dict(clean, extra='discard', events=[dict(clean['events'][0], body_md='discard')])
        for cmd in ([self.links/'679', '2'], [PYTHON, 'mail', 'events', '2', '--json']):
            p = self.call(*cmd)
            self.assertEqual((p.returncode, json.loads(p.stdout), p.stderr), (0, clean, b''))
            self.request(after=2, limit=20)

    def test_late_invalid_field_never_prints_partial_page_or_checkpoint(self):
        first, second = event(5, 60), event(8, 19)
        mutations = [dict(cursor=i) for i in (True, 0, 4, 5, 10)] + [
            {'message_id': 0}, {'message_id': True}, {'importance': None}, {'kind': ''},
            {'delivered_ts': 3}, {'from': []}, {'subject': {}}, {'ack_required': 1}]
        bad = [page([first, dict(second, **fields)], 8, False, 4, 9) for fields in mutations]
        bad += [page(next_cursor=8, oldest=4, tail=10), page([], 4, True, 1, 7),
                page([first, second], 8, True, 4, 8),
                page([first], 6, False, 4, 9), page([first], 5, False, None, 9),
                page([first], 5, False, 6, 9), page([first], 5, 0, 4, 9),
                page([first, second, event(9, 14)], 9, False, 4, 9),
                page(tail=-1), page(next_cursor=4, oldest=15, tail=10)]
        for data in bad:
            with self.subTest(data=data):
                self.server.page = data
                p = self.call(self.links/'179', '4', '2')
                self.assertNotEqual(p.returncode, 0)
                self.assertEqual(p.stdout, b'')
                self.request(after=4, limit=2)

    def test_position_and_args_and_server_errors(self):
        for bad in (page([event(3, 1)], 3, False, 1, 3), page(next_cursor=3, tail=9), {}):
            self.server.page = bad
            p = self.call(self.links/'679')
            self.assertNotEqual(p.returncode, 0)
            self.assertEqual(p.stdout, b'')
            self.request(position_now=True)
        for args in [('0', '0'), ('0', '1001'), ('-1',), ('+',), ('1++',), ('1.0',), ('1', '2', '3'), (str(2**63),)]:
            for cmd in ([self.links/'179'], [PYTHON, 'mail', 'events']):
                p = self.call(*cmd, *args)
                self.assertNotEqual(p.returncode, 0)
                self.assertEqual(p.stdout, b'')
                self.assertFalse(self.server.requests)
        maximum = 2**63 - 1
        self.server.page = page(next_cursor=maximum, tail=maximum)
        p = self.call(self.links/'179', str(maximum), '1000')
        self.assertEqual((p.returncode, p.stdout), (0, b''))
        self.request(after=maximum, limit=1000)
        for err in ('CURSOR_EXPIRED', 'CURSOR_AHEAD'):
            bound = 'tail_cursor' if err == 'CURSOR_AHEAD' else 'oldest_available_cursor'
            diagnostic = f'{err.lower()} after=11 {bound}=15'
            self.server.tool_error = json.dumps({'error': {
                'type': err, 'message': diagnostic, 'recoverable': err == 'CURSOR_AHEAD',
                'data': {'after': 11, bound: 15}}})
            p = self.call(self.links/'179', '11')
            self.assertNotEqual(p.returncode, 0)
            self.assertEqual(p.stdout, b'')
            self.assertIn(diagnostic.encode(), p.stderr)
            self.request(after=11, limit=20)
