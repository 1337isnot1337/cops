"""Plain positional reads must agree with the full Python CLI."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


CLI = Path(__file__).resolve().parents[1] / 'cops.py'


class PortableStartup(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix='cops startup ')
        self.addCleanup(directory.cleanup)
        self.file = Path(directory.name) / 'log'

    def read(self, *args):
        root = str(self.file.parent)
        env = dict(os.environ, XDG_STATE_HOME=root, HOME=root, USERPROFILE=root, COPS_TEXT_GZIP='0')
        result = subprocess.run([sys.executable, '-S', CLI, *map(str, args)], env=env,
                                cwd=root, capture_output=True, timeout=20)
        self.assertEqual((result.returncode, result.stderr), (0, b''))
        return result.stdout

    def test_physical_ranges(self):
        self.file.write_bytes(b'\n' * 65536 + b'\xff\0\r\n\nend')
        # The -- separator always selects the full parser.
        normal = self.read('11', '--', self.file, 65537, 65540)
        self.assertEqual(normal, b'\\udcff\0\r\n\nend\n')
        self.assertEqual(self.read('11', self.file, 65537, 65540), normal)
        self.assertEqual(self.read('lines', self.file, 65538), b'\n')
        self.assertEqual(self.read('11', self.file, 65540), b'')

    def test_exact_windows_do_not_load_source_or_text_handlers(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from unittest.mock import patch
        import cops

        self.file.write_bytes(b'one\ntwo\nthree\n')
        with patch.dict(sys.modules, cops_symbol=None, cops_source=None, cops_reads=None):
            with redirect_stdout(StringIO()) as out:
                self.assertEqual(cops.main(['114', '-b', f'{self.file}:2-3']), 0)
        self.assertEqual(out.getvalue(), 'two\nthree\n')

    def test_home_expansion_after_path_normalization(self):
        self.file.write_bytes(b'home')
        literal = self.file.parent / '~'
        literal.mkdir()
        (literal / 'log').write_bytes(b'literal')
        self.assertEqual(self.read('11', './~/log', 1), b'home\n')

    def test_clipped_single_line(self):
        line = '🎻'.encode() * 6000 + b'\xff\r'
        self.file.write_bytes(line + b'\nnext')
        preview = self.read('11', self.file, 1).decode()
        self.assertEqual(len(preview), 6000)
        artifact = Path(preview.rsplit('Full text: ', 1)[1].rstrip('\n'))
        self.assertEqual(artifact.read_bytes(), line[:-2] + b'\\udcff\r')
