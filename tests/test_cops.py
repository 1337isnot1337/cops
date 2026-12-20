import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import cops


class CopsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def invoke(self, *args):
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = cops.main(list(map(str, args)))
        return code, stdout.getvalue(), stderr.getvalue()

    def write(self, data, name='result.json'):
        path = self.root / name
        path.write_text(json.dumps(data))
        return path

    def test_json_nested_missing_and_full_save(self):
        path = self.write({'a': [{'v': 'x' * 500}], 'empty': None})
        save = self.root / 'selected.json'
        code, out, _ = self.invoke('json', 'get', path, 'a.0.v', 'empty', 'absent', '--chars', 20, '--json', '--save', save)
        result = json.loads(out)
        self.assertEqual(code, 1)
        self.assertEqual(result['missing'], ['absent'])
        self.assertTrue(result['values']['a.0.v']['truncated'])
        self.assertIsNone(result['values']['empty'])
        self.assertEqual(json.loads(save.read_text())['values']['a.0.v'], 'x' * 500)
        self.assertEqual(save.stat().st_mode & 0o777, 0o600)

    def test_save_cannot_replace_input(self):
        path = self.write({'status': 'running'})
        original = path.read_bytes()
        code, _, err = self.invoke('job', 'status', path, '--save', path)
        self.assertEqual(code, 2)
        self.assertIn('overwrite an input', err)
        self.assertEqual(path.read_bytes(), original)

    def test_job_stale_status_has_no_inferred_liveness(self):
        path = self.write({'status': 'running', 'progress': .5, 'error': 'x' * 10000})
        os.utime(path, (1, 1))
        code, out, _ = self.invoke('job', 'status', self.root, '--json')
        result = json.loads(out)
        self.assertEqual(code, 0)
        self.assertGreater(result['age_seconds'], 10000)
        self.assertIsNone(result['process'])
        self.assertFalse(result['terminal'])
        self.assertEqual(result['summary']['status'], 'running')
        self.assertTrue(result['summary']['error']['truncated'])

    def test_job_terminal_failure(self):
        path = self.write({'status': 'cancelled'})
        code, out, _ = self.invoke('--json', 'job', 'watch', path)
        self.assertEqual(code, 3)
        self.assertTrue(json.loads(out)['terminal'])

    def test_watch_suppresses_unchanged_and_finishes(self):
        path = self.write({'status': 'running', 'progress': 1})
        updates = iter([{'status': 'running', 'progress': 1},
                        {'status': 'running', 'progress': 2}, {'status': 'completed', 'progress': 3}])
        with patch.object(cops.time, 'sleep', side_effect=lambda _: path.write_text(json.dumps(next(updates)))):
            code, out, _ = self.invoke('job', 'watch', path, '--json')
        records = [json.loads(line) for line in out.splitlines()]
        self.assertEqual(code, 0)
        self.assertEqual([r['summary']['progress'] for r in records], [1, 2, 3])
        self.assertEqual([r['event'] for r in records], ['initial', 'change', 'change'])

    def test_watch_until_change_and_timeout(self):
        path = self.write({'status': 'running', 'progress': 1})
        with patch.object(cops.time, 'sleep', side_effect=lambda _: path.write_text(json.dumps({'status': 'running', 'progress': 2}))):
            code, out, _ = self.invoke('job', 'watch', path, '--until', 'change', '--json')
        self.assertEqual(code, 0)
        self.assertEqual(len(out.splitlines()), 2)
        with patch.object(cops.time, 'monotonic', side_effect=[0, 2]):
            code, out, _ = self.invoke('job', 'watch', path, '--timeout', 1, '--json')
        self.assertEqual(code, 124)
        self.assertEqual(json.loads(out.splitlines()[-1])['event'], 'timeout')

    def test_process_current_and_missing(self):
        self.assertTrue(cops.process_status(os.getpid())['alive'])
        # Use a valid PID that has exited. BSD ps rejects oversized PIDs.
        with subprocess.Popen([sys.executable, '-c', 'pass']) as child:
            self.assertEqual(child.wait(), 0)
        self.assertFalse(cops.process_status(child.pid)['alive'])

    def git(self, *args):
        return subprocess.run(['git', '-C', str(self.root), *args], check=True, capture_output=True, text=True)

    def test_repository_rename_newline_worktree_and_limit(self):
        self.git('init', '-b', 'main')
        original = self.root / 'old name.txt'
        original.write_text('content\n')
        self.git('add', '.')
        self.git('-c', 'user.name=Cops Test', '-c', 'user.email=cops@example.invalid', 'commit', '-m', 'fixture')
        self.git('mv', 'old name.txt', 'new\nname.txt')
        (self.root / 'untracked space.txt').write_text('untracked')
        worktree = self.root / 'other-worktree'
        self.git('worktree', 'add', '--detach', str(worktree))
        before = self.git('status', '--porcelain=v2', '-z').stdout
        save = self.root / 'repo-summary.json'
        code, out, _ = self.invoke('repo', 'inspect', self.root, '--limit', 1, '--json', '--save', save)
        result = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual(result['branch']['head'], 'main')
        self.assertEqual(result['worktrees_total'], 2)
        self.assertEqual(len(result['worktrees']), 1)
        self.assertEqual(result['changes'][0]['path'], 'new\nname.txt')
        self.assertEqual(result['changes'][0]['original_path'], 'old name.txt')
        self.assertGreater(len(json.loads(save.read_text())['changes']), 1)
        # --save is explicitly a new untracked file; all preexisting status entries survive.
        self.assertIn(before, self.git('status', '--porcelain=v2', '-z').stdout.replace('? repo-summary.json\0', ''))

    def test_unborn_repository(self):
        self.git('init', '-b', 'main')
        code, out, _ = self.invoke('repo', 'inspect', self.root, '--json')
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)['branch']['oid'], '(initial)')

    def test_context_paragraph_matching_and_untruncated_save(self):
        notes = self.root / 'notes'
        notes.mkdir()
        (notes / 'sound.md').write_text('Audio alone.\n\nOther topic.\n\nAudio ' + 'x' * 500 + ' clipping issue.\n')
        save = self.root / 'matches.json'
        code, out, _ = self.invoke('context', 'search', 'audio clipping', '--dir', notes, '--chars', 40, '--json', '--save', save)
        absent, _, _ = self.invoke('context', 'search', 'missing', '--dir', notes, '--topic', 'sound')
        result = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual(absent, 1)
        self.assertEqual(result['matches_total'], 1)
        self.assertTrue(result['matches'][0]['truncated'])
        self.assertEqual(result['matches'][0]['line'], 5)
        self.assertGreater(len(json.loads(save.read_text())['matches'][0]['text']), 500)

    def response(self, nodes, cursor='c1', more=False):
        return SimpleNamespace(stdout=json.dumps({'data': {'repository': {'discussion': {
            'title': 'Fixture', 'url': 'https://example.invalid/discussion',
            'comments': {'nodes': nodes, 'pageInfo': {'endCursor': cursor, 'hasNextPage': more, 'hasPreviousPage': True}}
        }}}}))

    def comment(self, n):
        return {'id': str(n), 'createdAt': '2026-11-06', 'updatedAt': '2026-11-06',
                'url': f'https://example.invalid/{n}', 'author': None, 'body': 'x' * 3000}

    def test_discussion_new_comments_paginate_and_save_full_body(self):
        responses = [self.response([self.comment(i) for i in range(100)], 'c100', True),
                     self.response([self.comment(i) for i in range(100, 105)], 'c105', False)]
        save = self.root / 'discussion.json'
        with patch.object(cops, 'run', side_effect=responses) as mock:
            code, out, _ = self.invoke('discussion', 'read', 'owner/repo', 39, '--since', 'c0', '--limit', 105, '--chars', 30, '--json', '--save', save)
        result = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual(len(result['comments']), 105)
        self.assertEqual(result['next_cursor'], 'c105')
        self.assertFalse(result['has_more'])
        self.assertIn('cursor=c100', mock.call_args_list[1].args[0])
        self.assertEqual(len(json.loads(save.read_text())['comments'][0]['body']), 3000)
        self.assertTrue(result['comments'][0]['body_truncated'])

    def test_discussion_empty_since_preserves_cursor_and_errors_are_clear(self):
        with patch.object(cops, 'run', return_value=self.response([], None)):
            code, out, _ = self.invoke('discussion', 'read', 'owner/repo', 1, '--since', 'c0', '--json')
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)['next_cursor'], 'c0')
        with patch.object(cops, 'run', return_value=SimpleNamespace(stdout='{"errors":[{"message":"denied"}]}')):
            code, _, err = self.invoke('discussion', 'read', 'owner/repo', 1)
        self.assertEqual(code, 2)
        self.assertIn('denied', err)


if __name__ == '__main__':
    unittest.main()
