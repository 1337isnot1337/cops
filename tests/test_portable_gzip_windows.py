"""Follow a compressed check log from a preview to its omitted lines and error."""
import gzip
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class GzipWindows(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.log = self.root / 'run.GZ'

    def cli(self, *args, status=0):
        commands = [[sys.executable, '-BS', ROOT / 'cops.py']]
        if (ROOT / 'build/cops').is_file():
            commands.append([ROOT / 'build/cops'])
        replies = []
        for cmd in commands:
            p = subprocess.run([*cmd, *args], capture_output=True, cwd=self.root,
                               env=dict(os.environ, PYTHONUTF8='1'), timeout=20)
            self.assertEqual(p.returncode, status, (args, p.stderr))
            if status:
                self.assertEqual(p.stdout, b'')
            replies.append(p.stderr if status else p.stdout)
        self.assertEqual(replies[0], replies[-1])
        return replies[0].decode()

    def test_disjoint_tail_and_cross_member_ranges(self):
        self.log.write_bytes(gzip.compress(b'gap\n' * 9500 + b'fir') +
                             gzip.compress('st\nsecond\n\nlast 界'.encode()))
        self.assertEqual(self.cli('114', '-b', 'run.GZ:9501,-2'), 'first\n\nlast 界\n')
        self.assertEqual(self.cli('114', '-bW3', 'run.GZ:9501-9503,-2'), 'fir…\nsec…\n\nlas…\n')
        self.assertEqual(self.cli('114', '-p1', 'run.GZ:9501-9503,-2'),
                         '@@9501-9501\nfirst\n... 9502-9503\n@@9504-9504\nlast 界\n')
        data = json.loads(self.cli('614', '-C0', '-W2', 'run.GZ:-1'))['blocks']
        self.assertEqual((data[0]['first'], data[0]['lines']), (9504, ['last 界']))

    def test_traceback_and_anchor_share_the_same_line_numbers(self):
        self.log.write_bytes(gzip.compress(b'before\r\nTraceback (most recent call last):\r\n'
                                           b'  File "job.py", line 7, in check\r\n    run()\r\nValueError: bad\r\n'))
        self.assertEqual(self.cli('19', '-C0', 'run.GZ', 'ValueError'), '5:ValueError: bad\r\n')
        self.assertEqual(self.cli('19', '-C0', 'run.GZ:4'), '4:    run()\r\n')
        self.assertEqual(self.cli('20', 'run.GZ'), 'job.py:7 in check\nValueError: bad\n')
        self.assertEqual(self.cli('25', 'run.GZ'), 'job.py:7 in check\nValueError: bad\nrun()\n')

    def test_corrupt_body_never_publishes_compressed_bytes(self):
        self.log.write_bytes(gzip.compress(b'one\ntwo\n')[:-2])
        for args in [('114', '-b', 'run.GZ:-1'), ('19', 'run.GZ', 'absent'), ('20', 'run.GZ')]:
            with self.subTest(args=args):
                error = self.cli(*args, status=2)
                self.assertIn('invalid gzip stream', error)
                self.assertNotIn('Traceback (most recent call last)', error)
