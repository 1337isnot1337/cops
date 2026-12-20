"""Regression cases found during end-to-end QA."""
import contextlib
import errno
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import cops


class QATests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def invoke(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cops.main(list(map(str, args)))
        return code, out.getvalue(), err.getvalue()

    def init_repo(self, path):
        subprocess.run(['git', '-C', str(path), 'init', '-b', 'main'], check=True, capture_output=True)

    def test_watch_detects_changes_beyond_preview(self):
        path = self.root / 'result.json'
        path.write_text(json.dumps({'status': 'running', 'progress': {'detail': 'x' * 600 + 'A'}}))
        clock = [0.]
        def update(delay):
            clock[0] += delay
            path.write_text(json.dumps({'status': 'running', 'progress': {'detail': 'x' * 600 + 'B'}}))
        with patch.object(cops.time, 'sleep', side_effect=update), patch.object(cops.time, 'monotonic', side_effect=lambda: clock[0]):
            code, out, _ = self.invoke('job', 'watch', path, '--until', 'change', '--interval', '.1', '--timeout', 1, '--json')
        self.assertEqual(code, 0)
        self.assertEqual([json.loads(line)['event'] for line in out.splitlines()], ['initial', 'change'])

    def test_repo_preserves_carriage_return_filename(self):
        self.init_repo(self.root)
        (self.root / 'carriage\rreturn.txt').write_text('fixture')
        code, out, _ = self.invoke('repo', 'inspect', self.root, '--json')
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)['changes'][0]['path'], 'carriage\rreturn.txt')

    def test_repo_preserves_non_utf8_filename_and_emits_valid_json(self):
        self.init_repo(self.root)
        raw_name = os.fsencode(self.root) + b'/nonutf8-\xff.txt'
        try:
            with open(raw_name, 'wb') as f:
                f.write(b'fixture')
        except OSError as exc:
            if exc.errno != errno.EILSEQ:
                raise
            self.skipTest('filesystem rejects filenames with invalid UTF-8')
        save = self.root / 'saved.json'
        code, out, _ = self.invoke('repo', 'inspect', self.root, '--json', '--save', save)
        self.assertEqual(code, 0)
        out.encode('utf-8')  # JSON stdout must not contain unencodable surrogates.
        self.assertEqual(os.fsencode(json.loads(out)['changes'][0]['path']), b'nonutf8-\xff.txt')
        self.assertEqual(len(json.loads(save.read_text())['changes']), 1)

    def test_repo_root_with_trailing_space(self):
        root = self.root / 'repo '
        root.mkdir(); self.init_repo(root)
        code, out, _ = self.invoke('repo', 'inspect', root, '--json')
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)['root'], str(root))

    def test_missing_explicit_context_source_is_a_read_failure(self):
        with patch.dict(os.environ, {'XDG_CONFIG_HOME': str(self.root)}):
            code, _, err = self.invoke('context', 'search', 'anything', '--topic', 'systems')
        self.assertEqual(code, 2)
        self.assertIn('systems.md', err)

    def test_empty_since_cursor_does_not_fall_back_to_last_comments(self):
        reply = {'data': {'repository': {'discussion': {'title': 'fixture', 'url': 'fixture',
                 'comments': {'nodes': [], 'pageInfo': {'endCursor': None, 'hasNextPage': False, 'hasPreviousPage': False}}}}}}
        with patch.object(cops, 'run', return_value=SimpleNamespace(stdout=json.dumps(reply))) as run:
            code, _, err = self.invoke('discussion', 'read', 'owner/repo', 1, '--since', '')
        self.assertEqual(code, 2)
        self.assertIn('cursor', err)
        run.assert_not_called()

    def test_malformed_json_is_a_clean_read_failure(self):
        path = self.root / 'malformed.json'
        path.write_text('{"status":')
        code, _, err = self.invoke('json', 'get', path, 'status')
        self.assertEqual(code, 2)
        self.assertNotIn('Traceback', err)

    def test_unicode_casefold_excerpt_contains_the_match(self):
        notes = self.root / 'cops/context'
        notes.mkdir(parents=True)
        (notes / 'systems.md').write_text('ß' * 40 + ' needle\n')
        with patch.dict(os.environ, {'XDG_CONFIG_HOME': str(self.root)}):
            code, out, _ = self.invoke('context', 'search', 'needle', '--topic', 'systems', '--chars', 20, '--json')
        self.assertEqual(code, 0)
        self.assertIn('needle', json.loads(out)['matches'][0]['text'])


if __name__ == '__main__':
    unittest.main()
