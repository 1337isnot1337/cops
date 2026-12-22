"""Checks for line-preserving output, native states and compact read errors."""

from contextlib import chdir, redirect_stdout, redirect_stderr
import errno
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import cops
import cops_github
import cops_inspect


class ReadShortcuts(unittest.TestCase):
    def invoke(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            status = cops.main(list(map(str, argv)))
        return status, out.getvalue(), err.getvalue()

    def test_match_preserves_paths_and_line_content_and_stops_at_limit(self):
        with tempfile.TemporaryDirectory() as d, chdir(d):
            Path('a').write_text('  hit:1\nHit:2\n')
            Path('b').write_text('hit:3\n')
            self.assertEqual(self.invoke('match', '-i', 'hit', 'a')[:2], (0, '1:  hit:1\n2:Hit:2\n'))
            code, out, err = self.invoke('match', '-i', 'hit', 'a', 'b', '--json')
            self.assertEqual(code, 0, err)
            self.assertCountEqual(
                [(m['path'], m['line'], m['text']) for m in json.loads(out)['matches']],
                [('a', 1, '  hit:1'), ('a', 2, 'Hit:2'), ('b', 1, 'hit:3')],
            )
            Path('many').write_text('hit\n' * 20000)
            self.assertEqual(self.invoke('match', '-n', '1', 'hit', 'many')[:2], (0, '1:hit\n+ -s 1\n'))
            self.assertEqual(self.invoke('match', 'absent', 'a')[:2], (1, ''))
            self.assertEqual(self.invoke('match', '[invalid', 'a')[0], 2)
            self.assertEqual(self.invoke('match', 'hit', 'missing-file')[0], 2)
            name = b'bad-\xff'
            try:
                Path(os.fsdecode(name)).write_bytes(b'hit-\xfe\n')
            except OSError as exc:
                if exc.errno != errno.EILSEQ:
                    raise
                name = b'bad-contents'
                Path(os.fsdecode(name)).write_bytes(b'hit-\xfe\n')
            hit = json.loads(self.invoke('match', 'hit', os.fsdecode(name), '--json')[1])['matches'][0]
            self.assertEqual((os.fsencode(hit['path']), os.fsencode(hit['text'])), (name, b'hit-\xfe'))
            self.assertEqual(self.invoke('match', 'hit', 'a', '--save', 'a')[0], 2)

    def test_lines_count_blank_lines_and_protect_source(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'sample'
            path.write_bytes(b'first\n\n  third\r\nlast')
            self.assertEqual(self.invoke('lines', path, 2, 9, '-n')[:2], (0, '2\t\n3\t  third\r\n4\tlast\n'))
            self.assertEqual(self.invoke('lines', path, 20, 22)[:2], (0, ''))
            self.assertEqual(self.invoke('lines', path, 2, 1)[0], 2)
            self.assertEqual(self.invoke('lines', path, 1, 3, '--save', path)[0], 2)
            self.assertEqual(path.read_bytes(), b'first\n\n  third\r\nlast')

    def test_git_shas_and_grouped_changed_paths(self):
        with tempfile.TemporaryDirectory() as d, chdir(d):

            def git(*argv):
                return (
                    subprocess.check_output(
                        [
                            'git',
                            '-c',
                            'user.name=Fixture',
                            '-c',
                            'user.email=f@localhost',
                            '-c',
                            'commit.gpgsign=false',
                            '-c',
                            'core.hooksPath=/dev/null',
                            *argv,
                        ]
                    )
                    .decode()
                    .strip()
                )

            git('init', '-q', '-b', 'main')
            git('commit', '--allow-empty', '-qm', 'first subject')
            sha = git('rev-parse', 'HEAD')
            self.assertEqual(self.invoke('repo', 'last', '--full')[:2], (0, sha + ' first subject\n'))
            self.assertEqual(self.invoke('repo', 'last', 'missing-ref')[0], 2)
            Path('docs').mkdir()
            for p in ('docs/a', 'docs/b', 'docs/c', 'x\ny'):
                Path(p).touch()
            git('add', '--all')
            rc, text, _ = self.invoke('repo', 'changed', '--staged', '--filter', 'A')
            self.assertEqual((rc, text), (0, 'docs/\n\ta\n\tb\n\tc\n"x\\ny"\n'))
            self.assertEqual(
                json.loads(self.invoke('repo', 'changed', '--staged', '--json')[1])['paths'][-1], 'x\ny'
            )
            self.assertEqual(self.invoke('repo', 'changed')[:2], (0, ''))
            self.assertEqual(self.invoke('repo', 'changed', 'missing-ref')[0], 2)

    def test_service_states_preserve_missing_units_and_journal_warnings(self):
        props = 'Id=a.service\nExecMainStatus=0\nSubState=running\nActiveState=active\nLoadState=loaded\n\nId=b.service\nLoadState=not-found\nActiveState=inactive\nSubState=dead\n'
        with patch.object(
            cops_inspect, 'run', return_value=SimpleNamespace(stdout=props, stderr='', returncode=4)
        ):
            code, text, _ = self.invoke('service', 'state', 'a.service', 'b.service')
            self.assertEqual(code, 1)
            self.assertIn('a.service\tactive\trunning\t0\n', text)
            self.assertIn('not-found', text)
        with patch.object(
            cops_inspect,
            'run',
            return_value=SimpleNamespace(stdout='first\n\nlast\n', stderr='limited journal'),
        ):
            data = json.loads(self.invoke('service', 'log', 'a', '-n', 3, '--json')[1])
            self.assertEqual(data['text'], 'first\n\nlast')
            self.assertEqual(data['warning'], 'limited journal')

    def test_pid_missing_and_present(self):
        code, out, err = self.invoke('process', 'usage', os.getpid(), '--json')
        self.assertEqual(code, 0, err)
        self.assertGreater(json.loads(out)['rss_kib'], 0)
        with patch.object(
            cops_inspect, 'run', return_value=SimpleNamespace(stdout='', stderr='', returncode=1)
        ):
            code, out, _ = self.invoke('process', 'usage', 1, '--json')
            self.assertEqual((code, json.loads(out)['alive']), (1, False))

    def test_http_follows_get_and_reports_http_errors(self):
        requests = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                requests.append(self.path)
                self.send_response(302 if self.path == '/start' else 404)
                if self.path == '/start':
                    self.send_header('Location', '/missing')
                self.end_headers()

            def log_message(self, *args):
                pass

        with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                base = f'http://127.0.0.1:{server.server_port}'
                code, out, err = self.invoke('http', 'status', base + '/start', '--effective', '--json')
                self.assertEqual(code, 0, err)
                self.assertEqual(json.loads(out), {'status': 404, 'url': base + '/missing'})
                self.assertEqual(requests, ['/start', '/missing'])
            finally:
                server.shutdown()
                worker.join()
        self.assertEqual(self.invoke('http', 'status', 'file:///nonexistent')[0], 2)

    def test_github_open_pr_and_rate_resource(self):
        raw = dict(state='OPEN', headRefOid='sha', mergeCommit=None, url='pr')
        with patch.object(cops_github, 'gh_json', return_value=raw):
            self.assertEqual(self.invoke('pr', 'state', 9)[:2], (0, 'OPEN\tsha\t\tpr\n'))
        limits = {'resources': {'core': dict(remaining=0, reset=123, limit=5, used=5)}}
        with patch.object(cops_github, 'run', return_value=SimpleNamespace(stdout=json.dumps(limits))):
            self.assertEqual(self.invoke('gh', 'rate', 'core', '--remaining')[:2], (0, '0\n'))
            self.assertEqual(self.invoke('gh', 'rate', 'missing')[0], 2)
