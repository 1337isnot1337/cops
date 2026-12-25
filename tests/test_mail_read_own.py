"""171 shows a message this agent sent, and still refuses one between other agents."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import subprocess
import threading
import unittest

BINARY = Path(__file__).resolve().parents[1] / 'build/cops'


class Message(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.server.methods.append(request['method'])
        text = json.dumps({'id': 7, 'project_id': 1, 'from': self.server.sender, 'to': ['Peer'], 'cc': [], 'bcc': [],
                           'subject': 'Status', 'body_md': 'src/a.py is free'})
        body = json.dumps({'jsonrpc': '2.0', 'id': request['id'], 'result': {
            'contents': [{'uri': request['params']['uri'], 'text': text}]}}).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@unittest.skipUnless(BINARY.is_file(), 'build the native CLI with make')
class ReadOwnMessageTests(unittest.TestCase):
    def test_only_the_sender_can_read_a_message_to_someone_else(self):
        if '170' not in subprocess.check_output([BINARY, '--native-ids'], text=True).split():
            self.skipTest('native mail requires Jansson and libcurl')
        server = HTTPServer(('127.0.0.1', 0), Message)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        env = {**os.environ, 'COPS_MAIL_URL': f'http://127.0.0.1:{server.server_port}/mcp', 'COPS_MAIL_TOKEN': '',
               'COPS_MAIL_PROJECT': '/fixture', 'COPS_MAIL_AGENT': 'Writer'}
        for sender, expected in (('Writer', (0, 'src/a.py is free\n', '')),
                                 ('Other', (2, '', "cops: message is outside this agent's verified inbox\n"))):
            with self.subTest(sender=sender):
                server.sender, server.methods = sender, []
                result = subprocess.run([BINARY, '171', '7'], env=env, capture_output=True, text=True)
                self.assertEqual((result.returncode, result.stdout, result.stderr), expected)
                # Nothing is marked as read.
                self.assertEqual(server.methods, ['resources/read'])


if __name__ == '__main__':
    unittest.main()
