"""Compact command answers, missing values and native exit behavior."""
from contextlib import chdir, redirect_stdout, redirect_stderr
import io
import json
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import cops
import cops_github
import cops_inspect


class CompactReads(unittest.TestCase):
    def invoke(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cops.main(list(map(str, args)))
        return code, out.getvalue(), err.getvalue()

    def test_comment_url_count_and_absent_values(self):
        def answer(selection):
            issue = {'comments': selection}
            return SimpleNamespace(stdout=json.dumps({'data': {'repository': {'issue': issue}}}))
        with patch.object(cops_github, 'run', side_effect=[answer({'nodes': []}), answer({'totalCount': 131}),
                                                          answer({'nodes': [{'url': 'issue#last'}]})]) as gh:
            self.assertEqual(self.invoke('issue', 'comments', 3, '--url')[:2], (1, ''))
            self.assertEqual(self.invoke('issue', 'comments', 3, '--count')[:2], (0, '131\n'))
            self.assertEqual(self.invoke('issue', 'comments', 3, '--url', '-R', 'example/demo')[:2], (0, 'issue#last\n'))
            self.assertIn('owner={owner}', gh.call_args_list[0].args[0])
            self.assertIn('owner=example', gh.call_args.args[0])
            self.assertNotIn('body', ' '.join(gh.call_args.args[0]))
        with patch.object(cops_github, 'run', return_value=SimpleNamespace(stdout='{"mergeCommit":null}')):
            self.assertEqual(self.invoke('pr', 'merge-sha', 3)[:2], (1, ''))
            self.assertIsNone(json.loads(self.invoke('pr', 'merge-sha', 3, '--json')[1])['oid'])

    def test_search_filters_and_tsv_are_lossless(self):
        items = [dict(number=2, title='one\ttwo\\three', state='CLOSED')]
        with patch.object(cops_github, 'run', return_value=SimpleNamespace(stdout=json.dumps(items))) as gh:
            self.assertEqual(self.invoke('issue', 'list', 'topic', '--show-state')[:2], (0, '2\tCLOSED\tone\\ttwo\\\\three\n'))
            self.assertIn('all', gh.call_args.args[0])
            args = gh.call_args.args[0]
            self.assertEqual(args[args.index('--search')+1], 'topic')
            rows = json.loads(self.invoke('pr', 'list', '-n', 3, '--json')[1])['rows']
            self.assertIn('open', gh.call_args.args[0])
            self.assertEqual(rows, [dict(number=2, title=items[0]['title'])])

    def test_jobs_and_runs_preserve_pending_state_and_empty_result(self):
        raw = {'jobs': [dict(name='build', status='queued', conclusion='', steps=[])]}
        with patch.object(cops_github, 'run', side_effect=[SimpleNamespace(stdout=json.dumps(raw)),
                                                          SimpleNamespace(stdout='[]')]) as gh:
            self.assertEqual(self.invoke('run', 'jobs', 9)[:2], (0, 'build\tqueued\t\n'))
            self.assertEqual(self.invoke('run', 'list', '-w', 'ci.yml', '-b', 'main', '-c', 'abc')[:2], (0, ''))
            self.assertIn('--commit', gh.call_args.args[0])
            self.assertIn('ci.yml', gh.call_args.args[0])

    def test_git_tips_and_ancestry(self):
        with tempfile.TemporaryDirectory() as d, chdir(d):
            def git(*args):
                return subprocess.check_output(['git', '-c', 'user.name=Fixture', '-c', 'user.email=f@localhost',
                        '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null', *args], stderr=subprocess.PIPE).decode().strip()
            git('init', '-q', '-b', 'main')
            git('commit', '--allow-empty', '-qm', 'one')
            base = git('rev-parse', 'HEAD')
            git('branch', 'topic/refs/heads/main')
            git('commit', '--allow-empty', '-qm', 'two')
            tip = git('rev-parse', 'HEAD')
            git('remote', 'add', 'origin', '.')
            self.assertEqual(self.invoke('repo', 'tip', 'main')[:2], (0, tip+'\n'))
            self.assertEqual(self.invoke('repo', 'tip', 'missing')[:2], (1, ''))
            self.assertEqual(self.invoke('repo', 'tip', 'ma*')[0], 2)
            self.assertEqual(self.invoke('repo', 'contains', base)[:2], (0, ''))
            self.assertEqual(self.invoke('repo', 'contains', tip, base)[:2], (1, ''))
            self.assertEqual(self.invoke('repo', 'contains', 'missing')[0], 2)

    def test_paths_limit_missing_inputs_and_newlines(self):
        with tempfile.TemporaryDirectory() as d, chdir(d):
            for name in ['A\nB.py', 'c.py', 'no.txt']:Path(name).touch()
            code, out, err = self.invoke('files', '-i', 'b[.]PY$', '--json')
            self.assertEqual((code, json.loads(out)['paths']), (0, ['A\nB.py']), err)
            self.assertEqual(self.invoke('files', 'py$', '-n', 1)[1].splitlines()[1:], ['+ -s 1'])
            self.assertEqual(self.invoke('files', 'unmatched')[:2], (1, ''))
            self.assertEqual(self.invoke('files', '[broken')[0], 2)
            self.assertEqual(self.invoke('files', 'py', 'absent-directory')[0], 2)

    def test_timer_schedule_retains_values(self):
        entry = 'Thu 2026-12-03 12:00:00 CST    1h  -   -    daily.timer daily.service\n'
        with patch.object(cops_inspect, 'run', return_value=SimpleNamespace(stdout=entry)) as systemctl:
            code, out, _ = self.invoke('service', 'timers', 'daily*')
            self.assertEqual(code, 0)
            self.assertEqual(out.split(), entry.split())
            self.assertIn('--user', systemctl.call_args.args[0])
            self.assertEqual(systemctl.call_args.args[0][-1], 'daily*')
        with patch.object(cops_inspect, 'run', return_value=SimpleNamespace(stdout='[{"unit":"daily.timer","next":123}]')):
            self.assertEqual(json.loads(self.invoke('service', 'timers', '--json')[1])['timers'][0]['next'], 123)
