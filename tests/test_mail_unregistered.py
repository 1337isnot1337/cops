"""An unregistered session learns that retrying is pointless and that suggested names belong to others."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import subprocess
import threading
import unittest

BINARY = Path(__file__).resolve().parents[1] / 'build/cops'


class Refuse(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        text = json.dumps({'error': {'message': self.server.refusal}})
        body = json.dumps({'jsonrpc': '2.0', 'id': request['id'], 'result': {
            'isError': True, 'content': [{'type': 'text', 'text': text}]}}).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@unittest.skipUnless(BINARY.is_file(), 'build the native CLI with make')
class UnregisteredTests(unittest.TestCase):
    def test_only_the_calling_agent_gets_the_advice(self):
        if '170' not in subprocess.check_output([BINARY, '--native-ids'], text=True).split():
            self.skipTest('native mail requires Jansson and libcurl')
        server = HTTPServer(('127.0.0.1', 0), Refuse)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        env = {**os.environ, 'COPS_MAIL_URL': f'http://127.0.0.1:{server.server_port}/mcp', 'COPS_MAIL_TOKEN': '',
               'COPS_MAIL_PROJECT': '/fixture', 'COPS_MAIL_AGENT': 'Writer'}
        for missing, lines in (('Writer', 2), ('Peer', 1)):
            server.refusal = f"Agent '{missing}' not found in project '/fixture'. Did you mean: 'Reader'?"
            for args in (['170'], ['173', 'Peer', 'subject', 'body'], ['175', 'path']):
                with self.subTest(missing=missing, args=args):
                    result = subprocess.run([BINARY, *args], env=env, capture_output=True, text=True)
                    self.assertEqual((result.returncode, result.stdout), (2, ''))
                    self.assertEqual(len(result.stderr.splitlines()), lines)
                    self.assertIn(f'cops: mail: {server.refusal}\n', result.stderr)
                    self.assertEqual("do not use another agent's name" in result.stderr, lines == 2)


if __name__ == '__main__':
    unittest.main()
