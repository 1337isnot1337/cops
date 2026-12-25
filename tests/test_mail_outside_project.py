"""A refused reservation outside the project explains why, without suggesting another name for the file."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import subprocess
import threading
import unittest

BINARY = Path(__file__).resolve().parents[1] / 'build/cops'
REFUSAL = 'Pattern appears to be an absolute path. Use project-relative paths instead.'


class Refuse(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        text = json.dumps({'error': {'message': REFUSAL}})
        body = json.dumps({'jsonrpc': '2.0', 'id': request['id'], 'result': {
            'isError': True, 'content': [{'type': 'text', 'text': text}]}}).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@unittest.skipUnless(BINARY.is_file(), 'build the native CLI with make')
class OutsideProjectTests(unittest.TestCase):
    def test_only_a_path_outside_the_project_gets_the_explanation(self):
        if '170' not in subprocess.check_output([BINARY, '--native-ids'], text=True).split():
            self.skipTest('native mail requires Jansson and libcurl')
        server = HTTPServer(('127.0.0.1', 0), Refuse)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        env = {**os.environ, 'COPS_MAIL_URL': f'http://127.0.0.1:{server.server_port}/mcp', 'COPS_MAIL_TOKEN': '',
               'COPS_MAIL_PROJECT': '/fixture/shop', 'COPS_MAIL_AGENT': 'Writer'}
        reason = 'cops: /srv/a.csv is outside project /fixture/shop. 175 reserves files inside the project only\n'
        for paths, expected in ((['src/a.py', '/srv/a.csv', '/srv/b.csv'], reason), (['/fixture/shop/src/a.py'], '')):
            with self.subTest(paths=paths):
                result = subprocess.run([BINARY, '175', *paths], env=env, capture_output=True, text=True)
                self.assertEqual((result.returncode, result.stdout), (2, ''))
                self.assertEqual(result.stderr, f'cops: mail: {REFUSAL}\n' + expected)


if __name__ == '__main__':
    unittest.main()
