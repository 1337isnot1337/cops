"""Untracked review expands only selected, nonignored files and never stages them."""
from contextlib import chdir, redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

import cops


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
