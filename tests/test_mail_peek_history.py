"""Fixed-trajectory scoring and native read-only polling at a server page cap."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import subprocess
import threading
import unittest

from benchmarks.mail_peek_history import summarize

BINARY = Path(__file__).resolve().parents[1] / 'build/cops'


class HistoryTests(unittest.TestCase):
    def test_currents_unseen_old_edits_and_compaction(self):
        def poll(ts, rows):
            return ts, '170', 3, 20, [(i, f'{i}\tAgent\t{title}\n') for i, title in rows]

        groups = {('thread', 'dir'): [poll(0, [(12, 'a')]), poll(1, []), poll(2, [(12, 'a')]),
                                     poll(3, [(11, 'earlier')]), poll(4, [(12, 'changed')])]}
        stats = summarize(groups, {'thread': [3, 4, 5, 6]}, {'thread': [5.5]}, len)
        observed = stats['observed']
        self.assertEqual(observed['polls_with_unseen_or_changed_older_headers'], 2)
        self.assertEqual((observed['changed_older_headers'], observed['unseen_older_headers']), (1, 1))
        self.assertEqual(stats['short_pages']['polls'], 2)
        self.assertEqual(stats['short_pages']['hypothetical_repeat_stdout_before_compaction'], 2 * len('12\tAgent\ta\n'))
        self.assertEqual(stats['short_pages']['hypothetical_gross_stdout_exposure'], 4 * len('12\tAgent\ta\n'))


class UnreadQueue(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        call = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        params = call['params']
        opts = params['arguments']
        self.server.requests.append((call['method'], params['name'], opts))
        rows = self.server.unread[:min(opts['limit'], self.server.cap)]
        if opts.get('mark_read'):
            del self.server.unread[:len(rows)]
        result = {'content': [{'type': 'text', 'text': json.dumps(rows)}]}
        data = json.dumps({'jsonrpc': '2.0', 'id': call['id'], 'result': result}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)


@unittest.skipUnless(BINARY.is_file(), 'build the native CLI with make')
class ServerCapTests(unittest.TestCase):
    def test_read_only_retry_and_silent_server_cap(self):
        if '170' not in subprocess.check_output([BINARY, '--native-ids'], text=True).split():
            self.skipTest('native mail requires Jansson and libcurl')
        with HTTPServer(('127.0.0.1', 0), UnreadQueue) as server:
            server.unread = [{'id': i, 'from': 'Agent', 'subject': 'sample', 'ack_required': False}
                             for i in (13, 12, 11, 10)]
            initial = list(server.unread)
            server.cap = 100
            server.requests = []
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            env = dict(os.environ, COPS_MAIL_URL=f'http://127.0.0.1:{server.server_port}/mcp',
                       COPS_MAIL_PROJECT='/project', COPS_MAIL_AGENT='Tester', COPS_MAIL_TOKEN='')

            def run(args, status, ids):
                result = subprocess.run([BINARY, '170', *args], env=env, capture_output=True, timeout=5)
                self.assertEqual(result.returncode, status, result.stderr)
                self.assertEqual([int(line.split(b'\t')[0]) for line in result.stdout.splitlines()], ids)
                self.assertEqual(b'page full' in result.stderr, status == 1)

            try:
                run(['4'], 0, [13, 12, 11, 10])
                run(['@10', '2'], 1, [13, 12])
                run(['@10', '3'], 0, [13, 12, 11])
                server.cap = 2
                run(['@10', '2'], 0, [13, 12])
                run(['@10', '3'], 0, [13, 12])
                run(['@13', '3'], 0, [])
                self.assertEqual(server.unread, initial)
                self.assertEqual([opts['limit'] for _, _, opts in server.requests], [4, 3, 4, 3, 4, 4])
                for method, tool, opts in server.requests:
                    self.assertEqual((method, tool), ('tools/call', 'fetch_inbox'))
                    self.assertIs(opts['mark_read'], False)
                    self.assertIs(opts['include_bodies'], False)
                    self.assertIs(opts['unread_only'], True)
            finally:
                server.shutdown()
                worker.join()
