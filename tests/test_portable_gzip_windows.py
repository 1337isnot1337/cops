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
        self.assertEqual(self.cli('114', '-u', 'run.GZ:9503-9999'), '@@9503-9504\n\nlast 界\n')
        data = json.loads(self.cli('614', '-C0', '-W2', 'run.GZ:-1'))['blocks']
        self.assertEqual((data[0]['first'], data[0]['lines']), (9504, ['last 界']))

    def test_traceback_and_anchor_share_the_same_line_numbers(self):
        self.log.write_bytes(gzip.compress(b'before\r\nTraceback (most recent call last):\r\n'
                                           b'  File "job.py", line 7, in check\r\n    run()\r\nValueError: bad\r\n'))
        self.assertEqual(self.cli('19', '-C0', 'run.GZ', 'ValueError'), '5:ValueError: bad\r\n')
        self.assertEqual(self.cli('19', '-C0', 'run.GZ:4'), '4:    run()\r\n')
        self.assertEqual(self.cli('20', 'run.GZ'), 'job.py:7 in check\nValueError: bad\n')
        self.assertEqual(self.cli('25', 'run.GZ'), 'job.py:7 in check\nValueError: bad\nrun()\n')

    def test_native_follow_up_on_a_saved_check_without_python(self):
        binary = ROOT / 'build/cops'
        ids = subprocess.check_output([binary, '--native-ids']).split() if binary.is_file() else []
        if b'53' not in ids:
            self.skipTest('needs the native zlib build')
        data = (b'progress\n' * 20000 + b'Traceback (most recent call last):\r\n'
                b'  File "job.py", line 7, in check\r\n    run()\r\nValueError: bad')
        (self.root / 'input').write_bytes(data)
        env = dict(os.environ, XDG_STATE_HOME=str(self.root), PATH=str(self.root))
        check = subprocess.run([binary, '53', '/bin/sh', '-c', '/bin/cat input; exit 7'], cwd=self.root,
                               env=env, capture_output=True, timeout=20)
        self.assertEqual(check.returncode, 7, check.stderr)
        Path(os.fsdecode(check.stdout.splitlines()[-1])).rename(self.log)
        self.assertEqual(gzip.decompress(self.log.read_bytes()), data)
        for args in [('11', '-t1', 'run.GZ'), ('24', 'run.GZ', '1-20000'),
                     ('19', '-C0', 'run.GZ', 'ValueError'), ('519', 'run.GZ:20002'),
                     ('20', 'run.GZ'), ('525', 'run.GZ'), ('19', 'run.GZ', 'missing'),
                     ('114', '-b', 'run.GZ:1,-2'), ('614', '-C0', 'run.GZ:20003-20004')]:
            if args[0] in ('114', '614') and b'114' not in ids:
                continue
            with self.subTest(args=args):
                reference = subprocess.run([sys.executable, '-BS', ROOT / 'cops.py', *args], cwd=self.root,
                                           capture_output=True, timeout=20)
                native = subprocess.run([binary, *args], cwd=self.root, env=env, capture_output=True, timeout=20)
                self.assertIn(reference.returncode, (0, 1), reference.stderr)
                self.assertEqual((native.returncode, native.stdout, native.stderr),
                                 (reference.returncode, reference.stdout, reference.stderr))

    def test_later_gzip_members_and_invalid_trailers(self):
        data = b'Traceback (most recent call last):\n  File "job.py", line 7\nValueError: bad\n'
        second = gzip.compress(data.replace(b'job.py', b'second.py'))
        self.log.write_bytes(gzip.compress(data) + second)
        self.assertEqual(self.cli('20', 'run.GZ'), 'second.py:7\nValueError: bad\n')
        for tail in (b'garbage', second[:-1]):
            self.log.write_bytes(gzip.compress(data) + tail)
            self.assertIn('invalid gzip stream', self.cli('20', 'run.GZ', status=2))

    def test_save_protects_the_compressed_input(self):
        original = gzip.compress(b'first\nsecond\n')
        self.log.write_bytes(original)
        for option in ('--save', '--save-gz'):
            error = self.cli('11', 'run.GZ', '1', option, 'run.GZ', status=2)
            self.assertIn('must not overwrite an input file', error)
            self.assertEqual(self.log.read_bytes(), original)

    def test_corrupt_body_never_publishes_compressed_bytes(self):
        self.log.write_bytes(gzip.compress(b'one\ntwo\n')[:-2])
        for args in [('114', '-b', 'run.GZ:-1'), ('19', 'run.GZ', 'absent'), ('20', 'run.GZ')]:
            with self.subTest(args=args):
                error = self.cli(*args, status=2)
                self.assertIn('invalid gzip stream', error)
                self.assertNotIn('Traceback (most recent call last)', error)
