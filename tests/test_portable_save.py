"""The compressed result is the entire ordinary save, across platforms."""
import gzip
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


CLI = Path(__file__).resolve().parents[1] / 'cops.py'


class PortableSaveTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.log = self.root / 'data file.json'
        self.rows = [{'id': i, 'message': 'warning ☃\n' * 12} for i in range(2000)]
        self.log.write_text(json.dumps({'rows': self.rows}), encoding='utf-8')

    def cli(self, *args, status=0):
        p = subprocess.run([sys.executable, '-S', CLI, *args], cwd=self.root, capture_output=True, timeout=15)
        self.assertEqual(p.returncode, status, p.stderr)
        return p.stdout, p.stderr

    def test_compressed_export_keeps_every_row_and_the_same_preview(self):
        args = ('503', self.log, 'rows', '--chars', '10')
        plain = self.root / 'plain.gz'
        zipped = self.root / 'subdir' / 'log ☃.gz'
        before = json.loads(self.cli(*args, '--save', plain)[0])
        after = json.loads(self.cli(*args, '--save-gz', zipped)[0])
        self.assertEqual(Path(before.pop('saved_to')), plain)
        self.assertEqual(Path(after.pop('saved_to')), zipped)
        self.assertEqual(after, before)
        self.assertTrue(after['values']['rows']['truncated'])
        raw = plain.read_bytes()
        compressed = zipped.read_bytes()
        self.assertEqual(gzip.decompress(compressed), raw)
        self.assertEqual(json.loads(raw)['values']['rows'], self.rows)
        self.assertLess(len(compressed), len(raw) // 10)
        self.cli(*args, '--save-gz', zipped)
        self.assertEqual(zipped.read_bytes(), compressed)
        if os.name == 'posix':
            self.assertEqual(zipped.stat().st_mode & 0o777, 0o600)

    def test_conflicting_destinations_and_aliases_never_replace_inputs(self):
        original = self.log.read_bytes()
        self.assertIn(b'overwrite', self.cli('511', self.log, '--save-gz', self.log, status=2)[1])
        self.assertEqual(self.log.read_bytes(), original)
        for options in [('--save', 'plain', '--save-gz', 'data'), ('--save-gz', 'data', '--save', 'plain')]:
            self.cli('511', self.log, *options, status=2)
        self.assertEqual(list(self.root.iterdir()), [self.log])

    def test_save_rejects_a_different_name_for_the_same_input(self):
        original = self.log.read_bytes()
        alias = self.root / 'DATA FILE.JSON'
        if not alias.exists():
            try:
                alias.hardlink_to(self.log)
            except OSError:
                self.skipTest('filesystem has neither case aliases nor hard links')
        commands = [('511', self.log, '1'), ('503', self.log, 'rows'), ('626', self.log)]
        if shutil.which('rg'):
            commands.append(('510', '-cn1', 'warning', self.log))
        for args in commands:
            for option in ['--save', '--save-gz']:
                with self.subTest(args=args[0], option=option):
                    output, err = self.cli(*args, option, alias, status=2)
                    self.assertIn(b'overwrite', err)
                    self.assertEqual(output, b'')
                    self.assertTrue(alias.samefile(self.log))
                    self.assertEqual(self.log.read_bytes(), original)

    def test_failed_serialization_preserves_destination_and_removes_temporary_file(self):
        import cops
        path = self.root / 'old.gz'
        path.write_bytes(b'old')
        with self.assertRaises(ValueError):
            cops.save_json(path, ['ok', float('nan')], compressed=True)
        self.assertEqual(path.read_bytes(), b'old')
        self.assertEqual(set(self.root.iterdir()), {self.log, path})
