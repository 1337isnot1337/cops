"""Untracked review expands only selected, nonignored files and never stages them."""
from contextlib import chdir, redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import cops
import cops_review


class UntrackedReview(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = self.base / 'work tree'
        self.root.mkdir()
        self.enterContext(chdir(self.root))
        self.git('init', '-qb', 'main')
        self.git('config', 'core.autocrlf', 'false')

    def git(self, *args):
        subprocess.run(['git', *args], capture_output=True, check=True)

    def index(self):
        path = self.root / '.git/index'
        if path.exists():
            return path.stat().st_mtime_ns, path.read_bytes()

    def review(self, *args, status=0):
        before = self.index()
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cops.main(['51', *args])
        self.assertEqual(code, status, err.getvalue() or out.getvalue())
        self.assertEqual(self.index(), before)
        return err.getvalue() if status == 2 else out.getvalue()

    def test_selected_files_from_subdirectory(self):
        Path('nested').mkdir()
        Path('nested/.gitignore').write_bytes(b'skip\n')
        Path('nested/skip').write_bytes(b'ignored \n')
        Path('nested/empty').touch()
        Path('nested/new\nname').write_bytes(b'one\ntwo')
        Path('nested/data').write_bytes(b'\x00abc \n')
        Path('outside').write_bytes(b'bad \n')
        self.assertIn('?? nested/', self.review())
        with chdir('nested'):
            text = self.review('--untracked', '-g', 'nested')
        self.assertIn('untracked +3 18B', text)
        self.assertIn('?? +2 7B "nested/new\\nname"', text)
        self.assertIn('?? +0 0B nested/empty', text)
        self.assertIn('?? binary 6B nested/data', text)
        self.assertNotIn('outside', text)
        self.assertNotIn('nested/skip', text)

    def test_hiding_rows_does_not_skip_check_or_reveal_source(self):
        Path('tracked').write_bytes(b'one\n')
        self.git('add', 'tracked')
        Path('tracked').write_bytes(b'replaced\n')
        Path('-').touch()
        Path('new\nfile').write_bytes(b'first\nsensitive token   \n\n')
        save = self.base / 'review.json'
        text = self.review('-up', '-n1', status=1)
        self.assertIn('check FAILED', text)
        self.assertIn('"new\\nfile":2: trailing whitespace.', text)
        self.assertIn('more diagnostics', text)
        self.assertIn('+replaced', text)
        raw = self.review('-u', '-n1', '--json', '--save', str(save), status=1)
        self.assertNotIn('sensitive', text + raw + save.read_text())
        preview, complete = json.loads(raw)['diffs'][-1], json.loads(save.read_bytes())['diffs'][-1]
        self.assertEqual((preview['scope'], preview['files_total'], len(preview['files'])), ('untracked', 2, 1))
        self.assertFalse(preview['passed'])
        self.assertEqual(len(complete['files']), 2)
        self.assertIn('new blank line at EOF', complete['diagnostics'])
        self.assertIn('overwrite', self.review('-u', '--save', 'new\nfile', status=2))

    def test_git_rules_and_uncheckable_paths(self):
        Path('.gitattributes').write_bytes(b'ignore -whitespace\n')
        Path('ignore').write_bytes(b'allowed  \n')
        self.assertIn('check OK', self.review('-u'))
        Path('link').symlink_to('ignore')
        self.assertIn('regular file', self.review('-u', status=2))
        self.git('init', '-q', 'embedded')
        self.assertIn('regular file', self.review('-u', '-g', 'embedded', status=2))
        with Path('large').open('wb') as stream:
            stream.truncate(32 * 1024 * 1024 + 1)
        self.assertIn('32 MiB', self.review('-u', '-g', 'large', status=2))
        for args in (('--staged',), ('--range', 'HEAD..HEAD')):
            self.assertIn('--untracked', self.review('-u', *args, status=2))

    def test_limits_are_explicit_and_pathspecs_can_narrow_checks(self):
        for i in range(257):
            Path(str(i)).touch()
        self.assertIn('256 untracked files', self.review('-u', '-n1', status=2))
        Path('0').write_bytes(b'<<<<<<< sensitive\n')
        text = self.review('-u', '-g', '0', status=1)
        self.assertIn('0:1: leftover conflict marker', text)
        self.assertNotIn('sensitive', text)

    def test_batch_matches_individual_checks_in_status_order(self):
        Path('src').mkdir()
        Path('.gitignore').write_bytes(b'src/private.py\n')
        Path('.gitattributes').write_bytes(b'*.bin binary\nsrc/ok -whitespace\n')
        Path('order').write_bytes(b'src/last\n')
        self.git('config', 'diff.orderFile', 'order')
        self.git('config', 'core.whitespace', 'trailing-space,cr-at-eol')
        self.git('add', '.gitignore', '.gitattributes', 'order')
        for name in ('*.py', 'private.py', 'ok', 'data.bin', 'a', 'a:1: b', 'last'):
            Path('src', name).write_bytes(b'allowed\r\nsensitive  \n')

        # Simulate a Git version without pathspecs for --no-index directories.
        run = cops_review.run

        def individual(argv, **kwargs):
            if '--literal-pathspecs' in argv:
                return subprocess.CompletedProcess(argv, 129, '', 'usage: git diff --no-index')
            return run(argv, **kwargs)

        with patch.object(cops_review, 'run', side_effect=individual):
            old = self.review('-u', '--json', status=1)
        with patch.object(cops_review, 'run', wraps=run) as commands:
            actual = self.review('-u', '--json', status=1)
        self.assertEqual(actual, old)
        self.assertNotIn('private.py', actual)
        self.assertNotIn('sensitive', actual)
        group = json.loads(actual)['diffs'][-1]
        self.assertEqual(group['diagnostics'].splitlines(),
                         [f'src/{n}:2: trailing whitespace.' for n in ('*.py', 'a', 'a:1: b', 'last')])
        self.assertIsNone(next(row['added'] for row in group['files'] if row['path'] == 'src/data.bin'))
        checks = [args[0] for args, _ in commands.call_args_list if '--no-index' in args[0]]
        self.assertIn('--literal-pathspecs', checks[0])
        if any('--check' in cmd and '--literal-pathspecs' in cmd for cmd in checks):
            self.assertEqual(len(checks), 2)

    def test_batch_rejects_a_file_changed_between_git_reads(self):
        Path('first').touch()
        Path('second').touch()
        run = cops_review.run

        def changed(argv, **kwargs):
            result = run(argv, **kwargs)
            if '--numstat' in argv:
                Path('first').write_bytes(b'changed')
            return result
        with patch.object(cops_review, 'run', side_effect=changed):
            self.assertIn('changed during untracked review', self.review('-u', status=2))

    @unittest.skipIf(os.name == 'nt', 'Windows ctime is the file creation time')
    def test_same_size_rewrite_with_restored_mtime_cannot_hide_a_change(self):
        path = Path('first')
        path.write_bytes(b'old \n')
        Path('second').touch()
        before = path.stat()
        run = cops_review.run

        def changed(argv, **kwargs):
            result = run(argv, **kwargs)
            if '--numstat' in argv:
                path.write_bytes(b'new\nx')
                os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
                if path.stat().st_ctime_ns == before.st_ctime_ns:
                    self.skipTest('filesystem has low timestamp resolution')
            return result
        with patch.object(cops_review, 'run', side_effect=changed):
            self.assertIn('changed during untracked review', self.review('-u', status=2))
