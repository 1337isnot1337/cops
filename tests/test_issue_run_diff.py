"""Cover the repeated-work shortcuts through the public CLI."""
from contextlib import redirect_stderr, redirect_stdout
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


class ShortcutTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)

    def invoke(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cops.main([*map(str, argv), '--json'])
        return code, [json.loads(s) for s in out.getvalue().splitlines()], err.getvalue()

    def test_issue_requests_tail_only_and_saves_untruncated_bodies(self):
        comment = dict(author=None, body='newest comment', createdAt='now', url='fixture/comment')
        issue = dict(title='fixture', body='full body', state='OPEN', number=7, url='fixture/issue',
                     comments={'totalCount': 1100, 'nodes': [comment]})
        data = {'data': {'repository': {'nameWithOwner': 'owner/repo', 'issue': issue}}}
        receipt = self.path / 'issue.json'
        with patch.object(cops_github, 'run', return_value=SimpleNamespace(stdout=json.dumps(data))) as gh:
            code, rows, _ = self.invoke('issue', 'inspect', 7, '--last', 1, '--chars', 4, '--save', receipt)
        self.assertEqual(code, 0)
        self.assertEqual(gh.call_count, 1)
        self.assertIn('comments(last:$last)', ' '.join(gh.call_args.args[0]))
        self.assertIn('last=1', gh.call_args.args[0])
        self.assertIn('owner={owner}', gh.call_args.args[0])
        self.assertEqual(rows[0]['repository'], 'owner/repo')
        self.assertEqual(json.loads(receipt.read_text())['repository'], 'owner/repo')
        self.assertEqual(rows[0]['comments_total'], 1100)
        self.assertEqual(rows[0]['comments'][0]['body'], 'newe')
        self.assertTrue(rows[0]['body_truncated'])
        self.assertEqual(json.loads(receipt.read_text())['comments']['nodes'][0]['body'], 'newest comment')
        with patch.object(cops_github, 'run') as gh:
            self.assertEqual(self.invoke('issue', 'inspect', 'owner/repo', 7, '--last', -1)[0], 2)
            gh.assert_not_called()

    def test_commit_checks_keep_runs_separate_and_count_jobs_beyond_preview(self):
        sha = 'ab' * 20
        suite = dict(workflowRun=dict(databaseId=42, runAttempt=2, event='push', workflow=dict(name='CI')),
                     branch=dict(prefix='refs/tags/', name='v2'), status='COMPLETED', conclusion='FAILURE',
                     all=dict(totalCount=250), completed=dict(totalCount=250), passed=dict(totalCount=237),
                     neutral=dict(totalCount=2), failed=dict(totalCount=11, nodes=[dict(name='job', conclusion='FAILURE')] * 10))
        other = dict(suite, workflowRun=dict(suite['workflowRun'], databaseId=31), branch=None)
        page = dict(totalCount=4, nodes=[other, dict(workflowRun=None), suite])
        commit = dict(oid=sha, checkSuites=page)
        receipt = self.path / 'checks.json'
        reply = SimpleNamespace(stdout=json.dumps(dict(data=dict(repository=dict(object=commit)))))
        with patch.object(cops_github, 'run', return_value=reply) as gh:
            code, [result], _ = self.invoke('run', 'list', '-j', sha, '-n3', '-R', 'o/r', '--save', receipt)
            self.assertEqual(code, 0)
            self.assertEqual(self.invoke('run', 'list', '-j', sha, '-b', 'main')[0], 2)
            self.assertEqual(self.invoke('run', 'list', '-j', 'base..head')[0], 2)
            self.assertEqual(gh.call_count, 1)
            self.assertIn('limit=3', gh.call_args.args[0])
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(cops.main(['84', '-qj', sha, '-n3', '-R', 'o/r']), 0)
            lines = out.getvalue().splitlines()
            self.assertEqual(lines[0], 'all runs\tstate=FAILURE\tpassed=237 neutral=2 failed=11\tevent=push\tworkflow=CI')
            self.assertEqual([s for s in lines if s[0].isdigit()], ['42.2\trefs/tags/v2', '31.2\t-'])
            self.assertEqual(lines.count('  FAILURE\tjob'), 20)
            self.assertEqual(lines[-2:], ['  +1', '+1 suites'])
        self.assertEqual([row['ref'] for row in result['rows']], ['refs/tags/v2', None])
        self.assertEqual(result['suites_more'], 1)
        self.assertEqual(result['rows'][0]['job_totals']['failed'], 11)
        self.assertEqual(json.loads(receipt.read_text()), commit)

    def test_commit_checks_batch_keeps_empty_commits_in_order_and_rejects_partial_results(self):
        first, last = 'a' * 40, 'b' * 40
        commits = [dict(oid=sha, checkSuites=dict(totalCount=0, nodes=[])) for sha in (first, last)]
        repo = dict(c1=commits[1], c0=commits[0])
        with patch.object(cops_github, 'run') as gh:
            gh.return_value.stdout = json.dumps(dict(data=dict(repository=repo)))
            args = ('84', '-j', first.upper(), last, '-R', 'o/r')
            code, [result], _ = self.invoke(*args)
            self.assertEqual(code, 0)
            self.assertEqual([row['sha'] for row in result['commits']], [first, last])
            self.assertEqual(self.invoke(*args, '-n51')[0], 2)
            gh.assert_called_once()
            gh.side_effect = [SimpleNamespace(stdout=last + ' commit\n', stderr=''), gh.return_value]
            self.assertEqual(self.invoke('84', '-j', first, 'v1', '-R', 'o/r')[:2], (0, [result]))
            self.assertEqual(gh.call_args_list[-2].kwargs['input_bytes'], b'v1^{commit}\n')
            gh.side_effect = None
            pulls = dict(c0=dict(headRefOid=first, commits=dict(nodes=[dict(commit=commits[0])])),
                         c1=dict(merged=True, mergeCommit=commits[1]))
            refs = ('84', '-qj', 'pr:17', 'merge:18', '-R', 'o/r')
            gh.return_value.stdout = json.dumps(dict(data=dict(repository=pulls)))
            self.assertEqual(self.invoke(*refs)[:2], (0, [result]))
            self.assertIn('c0:pullRequest(number:17)', ' '.join(gh.call_args.args[0]))
            for head, merged in [(first, False), (last, True)]:
                pulls['c0']['headRefOid'] = head
                pulls['c1']['merged'] = merged
                gh.return_value.stdout = json.dumps(dict(data=dict(repository=pulls)))
                self.assertEqual(self.invoke(*refs)[:2], (2, []))
            repo['c1'] = None
            gh.return_value.stdout = json.dumps(dict(data=dict(repository=repo)))
            self.assertEqual(self.invoke(*args)[:2], (2, []))

    def test_watch_pins_run_and_emits_only_visible_changes(self):
        def run_snapshot(step, done=False):
            state = 'completed' if done else 'in_progress'
            return dict(attempt=2, databaseId=42, status=state, conclusion='failure' if done else '',
                        headBranch='main', headSha='abc', workflowName='tests', url='run', jobs=[
                            dict(databaseId=1, name='lint', status='completed', conclusion='success'),
                            dict(databaseId=2, name='build', status=state, conclusion='failure' if done else '',
                                 steps=[dict(name=step, status=state, conclusion='failure' if done else '')])])
        raw = [ [{'databaseId': 42}], run_snapshot('compile'), run_snapshot('compile'),
                run_snapshot('link'), run_snapshot('test', True)]
        with (patch.object(cops_github, 'run', side_effect=[SimpleNamespace(stdout=json.dumps(r)) for r in raw]) as gh,
              patch.object(cops_github.time, 'sleep')):
            code, rows, _ = self.invoke('run', 'watch', 'owner/repo', '--branch', 'main', '--limit', 1)
        self.assertEqual(code, 3)
        self.assertEqual([r['jobs'][0]['steps'][0]['name'] for r in rows], ['compile', 'link', 'test'])
        self.assertEqual(rows[-1]['job_totals'], {'success': 1, 'failure': 1})
        self.assertEqual([r['read_event'] for r in rows], ['snapshot', 'change', 'change'])
        argv = [c.args[0] for c in gh.call_args_list]
        self.assertEqual(argv[0][1:3], ['run', 'list'])
        self.assertTrue(all(a[1:4] == ['run', 'view', '42'] for a in argv[1:]))

    def test_run_filters_no_match_and_deadline(self):
        with patch.object(cops_github, 'run', return_value=SimpleNamespace(stdout='[]')) as gh:
            self.assertEqual(self.invoke('run', 'inspect', 'o/r', 7, '--commit', 'abc')[0], 2)
            gh.assert_not_called()
            code, rows, _ = self.invoke('run', 'inspect', 'o/r', '--workflow', 'build')
            self.assertEqual((code, rows[0]['read_event']), (1, 'no_match'))
        with patch.object(cops_github, 'run', side_effect=subprocess.TimeoutExpired('gh', 1)):
            code, rows, _ = self.invoke('run', 'watch', 'o/r', 7, '--timeout', 1)
            self.assertEqual((code, rows[0]['read_event'], rows[0]['databaseId']), (124, 'timeout', 7))

    def git(self, *argv):
        return subprocess.run(['git', '-C', self.path, '-c', 'user.name=Fixture', '-c', 'user.email=f@localhost',
                               '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null', *argv],
                              capture_output=True, check=True).stdout

    def test_checks_staged_and_unstaged_separately_without_touching_index(self):
        self.git('init', '-q')
        f = self.path / 'a\tb'
        f.write_text('bad   \n')
        self.git('add', f.name)
        f.write_text('clean\n')
        index = self.path / '.git/index'
        before = (index.read_bytes(), index.stat().st_mtime_ns)
        code, rows, _ = self.invoke('repo', 'check', self.path)
        self.assertEqual(code, 1)
        staged, unstaged = rows[0]['diffs']
        self.assertFalse(staged['passed'])
        self.assertIn('trailing whitespace', staged['diagnostics'])
        self.assertTrue(unstaged['passed'])
        self.assertEqual(unstaged['files'][0]['path'], f.name)
        self.assertEqual(before, (index.read_bytes(), index.stat().st_mtime_ns))

    def test_commit_ranges_and_rename_paths(self):
        self.git('init', '-q', '-b', 'main')
        old = self.path / 'old\nname'
        old.write_text('first\n')
        self.git('add', old.name)
        self.git('commit', '-qm', 'first')
        self.git('branch', 'base')
        self.git('mv', old.name, 'new\tname')
        self.git('commit', '-qm', 'rename')
        for rev_range in ('base..HEAD', 'base...HEAD'):
            code, rows, _ = self.invoke('repo', 'check', self.path, '--range', rev_range)
            self.assertEqual(code, 0)
            self.assertEqual(rows[0]['revisions']['head'], self.git('rev-parse', 'HEAD').decode().strip())
            self.assertEqual(rows[0]['diffs'][0]['files'],
                             [dict(path='new\tname', old_path=old.name, added=0, deleted=0)])
        self.assertEqual(self.invoke('repo', 'check', self.path, '--range', 'absent..HEAD')[0], 2)
