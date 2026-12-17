from contextlib import chdir, redirect_stderr, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import cops

ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / 'build/cops'


class FileInfo(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(chdir(tmp.name))
        Path('empty').touch()
        Path('a\nb').write_bytes(b'a\r\nb\x00\xff')
        Path('block').write_bytes(b'x' * 131071 + b'\n\nlast')
        Path('link').symlink_to('block')

    def check(self, *args, status=0):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cops.main(list(args))
        self.assertEqual(code, status, err.getvalue())
        if BINARY.is_file():
            native = status == 0 and '--save' not in args
            if any((a.startswith('-') and 'H' in a) or a == '--hash' for a in args):
                native = native and (ROOT / 'build/hash.so').is_file()
            env = dict(os.environ, PATH='') if native else os.environ
            p = subprocess.run([BINARY, *args], capture_output=True, timeout=15, env=env)
            self.assertEqual((p.returncode, p.stdout, p.stderr),
                             (code, out.getvalue().encode(), err.getvalue().encode()))
        return out.getvalue()

    def test_metadata_in_input_order_without_reading_contents(self):
        os.mkfifo('pipe')
        args = ('link', 'a\nb', 'pipe', '.', 'empty', 'link')
        rows = json.loads(self.check('626', *args))['files']
        self.assertEqual([r['path'] for r in rows], list(args))
        self.assertEqual([r['type'] for r in rows], ['link', 'file', 'other', 'dir', 'file', 'link'])
        self.assertEqual(rows[0]['size'], 5)
        self.assertEqual(rows[1]['mtime_ns'], os.stat('a\nb').st_mtime_ns)
        self.assertEqual(rows[1]['mode'], format(os.stat('a\nb').st_mode & 0o7777, 'o'))
        self.assertNotIn('hash', rows[0])
        self.assertNotIn('lines', rows[1])
        self.assertTrue(self.check('126', 'a\nb').endswith(' file "a\\nb"\n'))
        Path('folder').symlink_to('.', target_is_directory=True)
        variants = ('folder', 'folder/', 'folder/./.')
        self.assertEqual([r['type'] for r in json.loads(self.check('626', *variants))['files']], ['link'] * 3)
        self.assertEqual([r['type'] for r in json.loads(self.check('626', '-L', *variants))['files']], ['dir'] * 3)

    def test_combined_hash_and_line_counts(self):
        args = ('empty', 'a\nb', 'block', 'link')
        rows = json.loads(self.check('626', '-LlH', *args))['files']
        self.assertEqual([r['lines'] for r in rows], [0, 2, 3, 3])
        for row in rows:
            data = Path(row['path']).read_bytes()
            self.assertEqual(row['hash'], hashlib.sha256(data).hexdigest())
            self.assertEqual(row['size'], len(data))
            self.assertEqual(row['type'], 'file')
        self.assertEqual(self.check('126', '-HlL', *args),
                         self.check('fs', 'info', '--follow', '--hash', '--lines', *args))
        self.assertIn(' file 3 ' + rows[-1]['hash'] + ' link\n', self.check('126', '-lHL', 'link'))
        self.assertNotIn('hash', json.loads(self.check('626', '-l', 'block'))['files'][0])
        self.assertNotIn('lines', json.loads(self.check('626', '-H', 'block'))['files'][0])

    def test_output_safety_and_bad_inputs(self):
        Path('-file').touch()
        self.assertTrue(self.check('126', '--', '-file').endswith(' file -file\n'))
        for args in (('-l', 'empty', 'link'), ('-H', '.'), ('missing',), ('-l', 'block', '--save', 'link')):
            self.assertEqual(self.check('126', *args, status=2), '')
        self.assertTrue(Path('link').is_symlink())
        self.check('126', '-l', 'block', 'empty', '--save', 'saved')
        self.assertEqual([r['lines'] for r in json.loads(Path('saved').read_text())['files']], [3, 0])
