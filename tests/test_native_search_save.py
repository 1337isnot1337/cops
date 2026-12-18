"""Native counted matches save every row even when the displayed page is empty."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / 'build/cops'


@unittest.skipUnless(CLI.is_file() and shutil.which('rg'), 'requires native CLI and ripgrep')
class CountedSave(unittest.TestCase):
    def setUp(self):
        if '10' not in subprocess.check_output([CLI, '--native-ids'], text=True).split():
            self.skipTest('requires native match')
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.env = dict(os.environ, XDG_STATE_HOME=str(self.base), NO_COLOR='1')
        self.saved = self.base / 'full ü.json'

    def compare(self, *args, native=True):
        if native:
            try:
                os.close(os.open(self.base, os.O_WRONLY | os.O_TMPFILE, 0o600))
            except (AttributeError, OSError):
                self.skipTest('requires anonymous temporary files')
        args = (*args, '--save', self.saved.name)
        expected = subprocess.run([sys.executable, ROOT / 'cops.py', *args], cwd=self.base,
                                  env=self.env, capture_output=True, timeout=15)
        want = self.saved.read_bytes()
        self.saved.write_bytes(b'old')
        before = self.saved.stat().st_ino
        env = dict(self.env, PATH='') if native else self.env
        actual = subprocess.run([CLI, *args], cwd=self.base, env=env, capture_output=True, timeout=15)
        self.assertEqual((actual.returncode, actual.stdout, actual.stderr),
                         (expected.returncode, expected.stdout, expected.stderr))
        self.assertEqual(self.saved.read_bytes(), want)
        self.assertNotEqual(self.saved.stat().st_ino, before)
        self.assertEqual(self.saved.stat().st_mode & 0o777, 0o600)
        return json.loads(want)

    def test_saved_rows_include_skipped_hidden_and_long_matches(self):
        path = 'z\n"ü'
        (self.base / path).write_bytes(b'ignored\n' + b'WARN "retry"\t\\\r\n' * 7000 +
                                       b'x' * 90000 + b'WARN' + b'y' * 80000)
        (self.base / 'a').write_text('WARN 🌎\n', encoding='utf-8')
        for args in [('10', '-cn2', '-s4'), ('510', '-cn0'), ('510', '-s8000'),
                     ('510', '-tcn2', '-s4'), ('10', '-tcn1', '-s7002')]:
            with self.subTest(args=args):
                result = self.compare(*args, 'WARN', path, 'a')
                self.assertEqual(result['total'], 7002)
                self.assertNotIn('next', result)
        self.assertEqual(self.compare('10', '-Fc', '.*', path), {'matches': [], 'total': 0})

    def test_failure_after_first_file_never_publishes_an_incomplete_save(self):
        (self.base / 'a').write_bytes(b'hit\n' * 2000)
        self.saved.write_bytes(b'untouched')
        args = ('510', '-cn1', 'hit', 'a', 'missing')
        failed = subprocess.run([CLI, *args, '--save', self.saved.name], cwd=self.base,
                                capture_output=True, env=dict(self.env, PATH=''), timeout=15)
        self.assertNotEqual(failed.returncode, 0)
        self.assertEqual(failed.stdout, b'')
        self.assertEqual(self.saved.read_bytes(), b'untouched')
        partial = self.compare(*args, native=False)
        self.assertTrue(partial['partial'])
        for name in ('input', 'alias'):
            source = self.base / 'input'
            source.write_bytes(b'no match')
            if name == 'alias':
                (self.base / name).symlink_to(source)
            result = subprocess.run([CLI, '10', '-cn1', 'hit', 'a', 'input', '--save', name],
                                    cwd=self.base, capture_output=True, env=self.env, timeout=15)
            self.assertEqual(result.returncode, 2)
            self.assertIn(b'overwrite', result.stderr)
            self.assertEqual(source.read_bytes(), b'no match')

    def test_fallback_for_other_formats_and_invalid_utf8_beyond_page(self):
        (self.base / 'log').write_bytes(b'hit\nsecond hit\n')
        self.compare('510', '-cn1', '^hit', 'log', native=False)
        for flags in ('-cLn1', '-cC1', '-n1'):
            self.compare('510', flags, 'hit', 'log', native=False)
        (self.base / 'log').write_bytes(b'hit\nhit\xff\n')
        self.compare('510', '-cn1', 'hit', 'log', native=False)
