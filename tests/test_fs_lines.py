from contextlib import chdir, redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import cops

BINARY = Path(__file__).resolve().parents[1] / 'build/cops'


class LineCounts(unittest.TestCase):
    def test_physical_lines_in_argument_order(self):
        with tempfile.TemporaryDirectory() as folder, chdir(folder):
            items = [('empty', b'', 0), ('a\nb', b'a\r\nb', 2), ('crlf', b'\r\n\n', 2),
                     ('binary', b'\0\xff', 1), ('block', b'x' * 131071 + b'\n\nx', 3)]
            for path, data, _ in items:
                Path(path).write_bytes(data)
            paths = [row[0] for row in items] + ['empty']
            for command in ('125', '625'):
                out = io.StringIO()
                with redirect_stdout(out):
                    self.assertEqual(cops.main([command, *paths]), 0)
                if command == '125':
                    self.assertEqual(out.getvalue(), '0 2 2 1 3 0\n')
                else:
                    self.assertEqual(json.loads(out.getvalue())['files'][-1], {'path': 'empty', 'lines': 0})
                if BINARY.is_file():
                    p = subprocess.run([BINARY, command, *paths], env=dict(os.environ, PATH=''),
                                       capture_output=True, timeout=10)
                    self.assertEqual((p.returncode, p.stdout, p.stderr), (0, out.getvalue().encode(), b''))
            with redirect_stderr(io.StringIO()):
                self.assertEqual(cops.main(['125', *paths, '--save', 'empty']), 2)
                self.assertEqual(cops.main(['125', '.']), 2)
            self.assertEqual(Path('empty').read_bytes(), b'')
