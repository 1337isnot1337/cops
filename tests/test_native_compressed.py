"""Native gzip saves must carry exactly the ordinary saved JSON."""
import gzip
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

CLI = Path(__file__).resolve().parents[1] / 'build/cops'


@unittest.skipUnless(CLI.is_file() and shutil.which('pkg-config'), 'requires native CLI and pkg-config')
class NativeCompressed(unittest.TestCase):
    def setUp(self):
        if subprocess.call(['pkg-config', '--atleast-version=1.2.9', 'zlib']):
            self.skipTest('requires native zlib')
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        try:
            os.close(os.open(self.base, os.O_WRONLY | os.O_TMPFILE, 0o600))
        except (AttributeError, OSError):
            self.skipTest('requires anonymous temporary files')
        self.env = dict(os.environ, PATH='', XDG_STATE_HOME=str(self.base), NO_COLOR='1')
        self.source = self.base / 'src'
        self.saved = self.base / 'result ü'

    def invoke(self, *args, **options):
        return subprocess.run([CLI, *args], cwd=self.base, env=self.env,
                              capture_output=True, timeout=15, **options)

    def compare(self, *args):
        plain = self.invoke(*args, '--save', self.saved.name)
        self.assertIn(plain.returncode, (0, 1), plain.stderr)
        expected = self.saved.read_bytes()
        before = self.saved.stat().st_ino
        zipped = self.invoke(*args, '--save-gz', self.saved.name)
        self.assertEqual((zipped.returncode, zipped.stdout, zipped.stderr),
                         (plain.returncode, plain.stdout, plain.stderr))
        self.assertNotEqual(before, self.saved.stat().st_ino)
        self.assertEqual(self.saved.stat().st_mode & 0o777, 0o600)
        blob = self.saved.read_bytes()
        self.assertEqual(gzip.decompress(blob), expected)
        self.assertEqual(blob[8], 4)  # gzip XFL for fastest compression

    def test_lines_and_spooled_passages(self):
        self.source.write_text(('hit "🐝"\t\\' + 'x' * 200 + '\n\n') * 3200, encoding='utf-8')
        self.compare('511', 'src')
        self.compare('4', '-lfsrc', '-n1', 'hit')
        self.compare('504', '-fsrc', 'absent')

    def test_counted_matches_and_projections(self):
        if '10' not in subprocess.check_output([CLI, '--native-ids'], text=True).split():
            self.skipTest('requires native Jansson')
        self.source.write_text('hit\n' * 2200)
        self.compare('510', '-n0', 'hit', 'src')
        self.source.write_text(json.dumps({'items': [{'id': i} for i in range(3000)]}))
        self.compare('503', 'src', 'items', '--chars', '10')
        self.compare('616', 'src', '-p', 'items', 'id', '-n1')
        (self.base / 'src.GZ').write_bytes(gzip.compress(self.source.read_bytes()))
        field = self.invoke('503', 'src.GZ', 'items.1.id')
        self.assertEqual((field.returncode, field.stderr), (0, b''))
        self.assertEqual(json.loads(field.stdout)['values'], {'items.1.id': 1})
        (self.base / 'rows.ndjson.gz').write_bytes(gzip.compress(b'{"id":1}\n{"id":2}\n'))
        tail = self.invoke('116', 'rows.ndjson.gz', 'id', '-tn1')
        self.assertEqual((tail.returncode, tail.stdout, tail.stderr), (0, b'id\n...\n2\n', b''))

    def test_aliases_conflicts_and_failed_final_write_do_not_publish(self):
        import resource
        self.source.write_bytes(b'hit\n')
        self.saved.write_bytes(b'keep')
        (self.base / 'alias').symlink_to(self.source)
        (self.base / 'hardlink').hardlink_to(self.source)
        for args in [('--save-gz', 'src'), ('--save-gz', 'alias'), ('--save-gz', 'hardlink'),
                     ('--save', 'other', '--save-gz', self.saved.name),
                     ('--save-gz', self.saved.name, '--save', 'other')]:
            with self.subTest(args=args):
                result = self.invoke('511', 'src', *args)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, b'')
        self.assertTrue((self.base / 'alias').is_symlink())
        self.assertTrue((self.base / 'hardlink').samefile(self.source))
        self.assertEqual(self.source.read_bytes(), b'hit\n')
        self.assertFalse((self.base / 'other').exists())
        # The tiny stream fits in zlib's buffer until gzclose.
        result = self.invoke('511', 'src', '--save-gz', self.saved.name,
                             preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_FSIZE, (8, 8)))
        self.assertGreater(result.returncode, 0)
        self.assertEqual(result.stdout, b'')
        self.assertEqual(self.saved.read_bytes(), b'keep')
        self.assertFalse(list(self.base.glob('.cops-*.tmp')))
