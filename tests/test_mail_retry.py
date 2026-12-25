"""Repeat a read that the mail server refuses with 503. Send everything else once."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import threading
import unittest

BINARY = Path(__file__).resolve().parents[1] / 'build/cops'


class Busy(BaseHTTPRequestHandler):
    """Refuse or drop the requests named in `refuse`, up to `times` of them."""
    def log_message(self, *args):
        pass

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        read = request['method'] == 'resources/read'
        name = 'resources/read' if read else request['params']['name']
        server = self.server
        server.calls.append(name)
        if name in server.refuse and server.times:
            server.times -= 1
            if server.status:
                self.send_error(server.status)
            else:
                self.close_connection = True
            return
        if read:
            text = json.dumps({'id': 7, 'project_id': 1, 'from': 'Peer', 'to': ['Reader'], 'subject': 'S', 'body_md': 'B'})
            result = {'contents': [{'uri': request['params']['uri'], 'text': text}]}
        else:
            rows = {'list_agents': [{'name': 'Peer'}], 'mark_message_read': {'message_id': 7, 'read': True},
                    'fetch_inbox_events': {'events': [], 'has_more': False, 'next_cursor': 4, 'tail_cursor': 4,
                                           'oldest_available_cursor': None},
                    'fetch_inbox': [{'id': 7, 'from': 'Peer', 'subject': 'S', 'ack_required': False}]}
            result = {'content': [{'type': 'text', 'text': json.dumps(rows.get(name))}]}
        body = json.dumps({'jsonrpc': '2.0', 'id': request['id'], 'result': result}).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@unittest.skipUnless(BINARY.is_file(), 'build the native CLI with make')
class MailRetryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if '170' not in subprocess.check_output([BINARY, '--native-ids'], text=True).split():
            raise unittest.SkipTest('native mail requires Jansson and libcurl')
        cls.server = ThreadingHTTPServer(('127.0.0.1', 0), Busy)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.addClassCleanup(cls.server.server_close)
        cls.addClassCleanup(cls.server.shutdown)

    def call(self, *args, refuse, times=9, status=503):
        self.server.calls = []
        self.server.refuse, self.server.times, self.server.status = refuse, times, status
        env = {**os.environ, 'COPS_MAIL_URL': f'http://127.0.0.1:{self.server.server_port}/mcp', 'COPS_MAIL_TOKEN': '',
               'COPS_MAIL_PROJECT': '/fixture', 'COPS_MAIL_AGENT': 'Reader'}
        return subprocess.run([BINARY, *args], env=env, capture_output=True, text=True, timeout=20)

    def test_a_read_succeeds_on_the_second_try(self):
        for args, name, output, rest in ((['170'], 'fetch_inbox', '7\tPeer\tS\n', []), (['177'], 'list_agents', 'Peer\n', []),
                                         (['179'], 'fetch_inbox_events', '4\n', []),
                                         (['171', '7'], 'resources/read', 'B\n', ['mark_message_read'])):
            with self.subTest(args=args):
                result = self.call(*args, refuse=[name], times=1)
                self.assertEqual((result.returncode, result.stdout, result.stderr), (0, output, ''))
                self.assertEqual(self.server.calls, [name, name, *rest])

    def test_a_lasting_overload_stops_after_four_attempts(self):
        result = self.call('170', refuse=['fetch_inbox'])
        self.assertEqual((result.returncode, result.stdout, result.stderr), (2, '', 'cops: mail: HTTP 503\n'))
        self.assertEqual(self.server.calls, ['fetch_inbox'] * 4)

    def test_every_write_is_sent_once(self):
        for args, name in ((['172', '7', 'body'], 'reply_message'), (['173', 'Peer', 'subject', 'body'], 'send_message'),
                           (['174', '7'], 'acknowledge_message'), (['175', 'path'], 'file_reservation_paths'),
                           (['176', '7'], 'release_file_reservations'), (['178'], 'fetch_inbox'),
                           (['171', '7'], 'mark_message_read')):
            with self.subTest(args=args):
                result = self.call(*args, refuse=[name])
                self.assertEqual((result.returncode, result.stdout, result.stderr), (2, '', 'cops: mail: HTTP 503\n'))
                self.assertEqual(self.server.calls.count(name), 1)

    def test_only_a_503_is_repeated(self):
        for status in (429, 500, 502, 504, None):
            with self.subTest(status=status):
                self.assertEqual(self.call('170', refuse=['fetch_inbox'], status=status).returncode, 2)
                self.assertEqual(self.server.calls, ['fetch_inbox'])


if __name__ == '__main__':
    unittest.main()
