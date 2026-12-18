"""Short text previews must never silently shorten structured reads."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class WidthTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.lines = ['🫧βγ', '🚃' * 4, '', 'four', 'xyz\r', 'ok']
        (self.root / 'a').write_bytes('\n'.join(self.lines).encode())

    def cli(self, *argv, status=0):
        previous = None
        for prefix in ([[ROOT / 'build/cops']] if (ROOT / 'build/cops').exists() else []) + [
                [sys.executable, '-BS', ROOT / 'cops.py']]:
            p = subprocess.run([*prefix, *argv], cwd=self.root, capture_output=True,
                               env={**os.environ, 'PYTHONUTF8': '1'}, timeout=20)
            self.assertEqual(p.returncode, status, p.stderr)
            result = p.stdout if not status else p.stderr
            if not status and previous is not None:
                self.assertEqual(result, previous)
            previous = result
        return result.decode()

    def test_unicode_overlap_and_full_save(self):
        args = ('-bW3', 'a:1-4,-3')
        plain = '🫧βγ\n🚃🚃🚃…\n\nfou…\nxyz\r\nok\n'
        self.assertEqual(self.cli('114', *args), plain)
        self.assertEqual(self.cli('114', *args, '--save', 'a.json').partition('Saved: ')[0], plain)
        saved = json.loads((self.root / 'a.json').read_bytes())
        self.assertEqual(saved['blocks'][0]['lines'], self.lines)
        self.assertEqual(json.loads(self.cli('614', *args)), saved)

    def test_preview_keeps_gaps_and_unabridged_save(self):
        args = ('-p1', '-W2', 'a:1-6')
        self.assertEqual(self.cli('114', *args, '--save', 'all').partition('Saved: ')[0],
                         '@@1-1\n🫧β…\n... 2-5\n@@6-6\nok\n')
        self.assertEqual(json.loads((self.root / 'all').read_bytes())['blocks'][0]['lines'], self.lines)
        self.assertEqual(json.loads(self.cli('614', *args))['blocks'][0]['lines'], [self.lines[0]])

    def test_long_lines_do_not_change_line_numbers(self):
        (self.root / 'log').write_bytes(b'x' * 2000000 + b'\nline2\nline3\n' + b'y' * 500000)
        self.assertEqual(self.cli('114', '-C0', '--width=4', 'log:1-2,-1'),
                         '@@1-2\nxxxx…\nline…\n@@4-4\nyyyy…\n')
        self.assertEqual(self.cli('114', '-bW4', 'log:-2'), 'line…\nyyyy…\n')

    def test_incompatible_modes(self):
        for flag in ('-s', '-l'):
            self.assertIn('width', self.cli('114', '-W2', flag, 'a:1', status=2))
        self.cli('114', '-W0', 'a:1', status=2)
