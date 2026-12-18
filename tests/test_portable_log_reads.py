"""Recover text and physical line numbers directly from compressed check logs."""
from contextlib import redirect_stdout
import gzip
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import cops


CLI = Path(__file__).resolve().parents[1] / 'cops.py'


class LogReads(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix='log reads ')))
        self.log = self.root / 'check.GZ'

    def cli(self, *args, status=0):
        env = dict(os.environ, XDG_STATE_HOME=str(self.root), PYTHONUTF8='1')
        result = subprocess.run([sys.executable, '-BS', CLI, *args], cwd=self.root, env=env,
                                capture_output=True, timeout=15)
        self.assertEqual(result.returncode, status, result.stderr)
        if status:
            self.assertEqual(result.stdout, b'')
            self.assertNotIn(b'Traceback', result.stderr)
            return result.stderr
        self.assertEqual(result.stderr, b'')
        return result.stdout

    def test_recover_verified_log_with_shortcut_and_fold(self):
        data = 'a\nb\nc\n四\n四\n\nx\ny\nz'.encode()
        command = f'import sys; sys.stdout.buffer.write({data!r})'
        result = json.loads(self.cli('553', '-p', sys.executable, '-c', command))
        self.assertEqual(result['omitted'], 3)
        path = result['log']
        self.assertEqual(self.cli('11', path, '4', '6'), '四\n四\n\n'.encode())
        self.assertEqual(self.cli('lines', path, '5'), '四\n'.encode())
        self.assertEqual(self.cli('24', path, '4-6'), '4-5\t四\n6\t\n'.encode())
        self.assertEqual(self.cli('11', path), data + b'\n')

    def test_skip_and_tail_never_seek_in_compressed_streams(self):
        # Exceed the regular reader's seek threshold in both compressed and plain bytes.
        self.log.write_bytes(gzip.compress(b'x' * 131072 + b'\n' * 5000, compresslevel=0)
                             + gzip.compress(b'last\r\nlast\r\nend'))
        with patch.object(gzip.GzipFile, 'seek', side_effect=AssertionError('gzip seek')):
            for args, expected in [
                    (['11', self.log, '5001'], 'last\r\n'),
                    (['11', '-nt2', self.log], '5002\tlast\r\n5003\tend\n'),
                    (['24', self.log, '5001-', '-n1'], '5001-5002\tlast\r\n+5003\n')]:
                with redirect_stdout(io.StringIO()) as text:
                    self.assertEqual(cops.main(list(map(str, args))), 0)
                self.assertEqual(text.getvalue(), expected)

    def test_tail_save_and_empty_input(self):
        self.log.write_bytes(gzip.compress(b''))
        self.assertEqual(self.cli('11', '-t1', self.log), b'')
        self.log.write_bytes(gzip.compress(b'first\n\xff\nlast'))
        saved = self.root / 'saved.gz'
        page = json.loads(self.cli('511', '-t2', self.log, '--save-gz', saved))
        self.assertEqual((page['first'], page['lines']), (2, ['\udcff', 'last']))
        self.assertEqual(json.loads(gzip.decompress(saved.read_bytes()))['lines'], page['lines'])

    def test_invalid_input_does_not_publish_a_save(self):
        saved = self.root / 'existing'
        saved.write_bytes(b'previous')
        for data in (b'', b'not gzip', gzip.compress(b'a\nb\n')[:-2]):
            self.log.write_bytes(data)
            for args in [('11', '-t2'), ('24',)]:
                self.assertIn(b'gzip', self.cli(*args, self.log, '--save', saved, status=2))
                self.assertEqual(saved.read_bytes(), b'previous')
