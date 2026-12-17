"""Exercise the consuming inbox operation through the compiled CLI and a loopback MCP."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest


ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / 'build/cops'


class InboxFixture(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        self.server.requests.append(json.loads(self.rfile.read(int(self.headers['Content-Length']))))
        result = {'content': [{'type': 'text', 'text': json.dumps(self.server.rows)}]}
        if self.server.tool_error:
            result = {'isError': True, 'content': [{'type': 'text', 'text': 'synthetic failure'}]}
        reply = json.dumps({'jsonrpc': '2.0', 'id': 1, 'result': result}).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(reply)))
        self.end_headers()
        self.wfile.write(reply)


class NativeMailNextTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not BINARY.exists() or '178' not in subprocess.check_output([BINARY, '--native-ids'], text=True).split():
            raise unittest.SkipTest('build the native mail client with make, libcurl and Jansson')
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.links = Path(tmp.name)
        for code in ('178', '678'):
            (cls.links / code).symlink_to(BINARY)
        cls.server = ThreadingHTTPServer(('127.0.0.1', 0), InboxFixture)
        cls.addClassCleanup(cls.server.server_close)
        cls.addClassCleanup(cls.server.shutdown)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    def setUp(self):
        self.server.rows = []
        self.server.requests = []
        self.server.tool_error = False

    def cli(self, *args):
        env = {**os.environ, 'COPS_MAIL_URL': f'http://127.0.0.1:{self.server.server_port}/mcp/',
               'COPS_MAIL_PROJECT': '/fixture', 'COPS_MAIL_AGENT': 'Worker', 'COPS_MAIL_TOKEN': ''}
        return subprocess.run(args, env=env, capture_output=True, timeout=5)

    @staticmethod
    def message(body, **extra):
        return dict({'id': 12, 'from': 'Lead', 'subject': 'Review', 'ack_required': False, 'body_md': body}, **extra)

    def check_request(self, limit):
        self.assertEqual(len(self.server.requests), 1)
        req = self.server.requests[0]
        self.assertEqual(req['method'], 'tools/call')
        self.assertEqual(req['params'], {'name': 'fetch_inbox', 'arguments': {
            'project_key': '/fixture', 'agent_name': 'Worker', 'limit': limit, 'unread_only': True,
            'mark_read': True, 'include_bodies': True}})

    def test_one_call_empty_and_named_entry(self):
        result = self.cli(BINARY, 'mail', 'next')
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, b'', b''))
        self.check_request(1)
        self.server.requests.clear()
        result = self.cli(ROOT / 'cops.py', '--json', 'mail', 'next')
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, b'[]\n', b''))
        self.check_request(1)

    def test_truncated_multibyte_text_and_recovery_id(self):
        prefix = '🧩' * 319 + 'é'
        self.server.rows = [
            self.message(prefix + 'z', subject='First\tline', ack_required=True,
                         attachments=[{'description': 'PRIVATE'}]),
            self.message('a\nb\n', id=27),
        ]
        result = self.cli(self.links / '178', '2')
        expected = f'12\tLead\tFirst\\tline\tACK\n{prefix}\n171 12\n27\tLead\tReview\na\nb\n'
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, expected.encode(), b''))
        self.check_request(2)

    def test_json_allowlist_boundaries_and_output_over_6000_bytes(self):
        cases = ('', 'a' * 319, 'é' * 320, '🧩' * 321)
        self.server.rows = [self.message(cases[i % 4], id=i+1, attachments=['HIDDEN'], internal='SECRET')
                            for i in range(24)]
        result = self.cli(self.links / '678', '24')
        expected = [dict(self.message(cases[i % 4][:320], id=i+1), truncated=len(cases[i % 4]) > 320)
                    for i in range(24)]
        self.assertEqual((result.returncode, result.stderr), (0, b''))
        self.assertGreater(len(result.stdout), 6000)
        self.assertEqual(json.loads(result.stdout), expected)
        self.check_request(24)

    def test_bad_arguments_do_not_consume_mail(self):
        for args in [('0',), ('1', '2'), ('--help',), ('--save', '/fixture')]:
            with self.subTest(args=args):
                result = self.cli(self.links / '178', *args)
                self.assertEqual(result.returncode, 0 if args == ('--help',) else 2)
                self.assertEqual(self.server.requests, [])

    def test_no_retry_or_partial_output_on_failure(self):
        for tool_error in (False, True):
            with self.subTest(tool_error=tool_error):
                self.server.requests.clear()
                self.server.tool_error = tool_error
                self.server.rows = [self.message('first', id=13), self.message(None, attachments=['HIDDEN'])]
                result = self.cli(self.links / '178', '2')
                self.assertEqual((result.returncode, result.stdout), (2, b''))
                self.assertNotIn(b'HIDDEN', result.stderr)
                if not tool_error:
                    self.assertIn(b'171 13', result.stderr)
                    self.assertIn(b'171 12', result.stderr)
                self.check_request(2)
