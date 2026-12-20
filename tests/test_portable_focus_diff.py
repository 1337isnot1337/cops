"""Compare one declaration without loading either file as code."""
import gzip
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from tests.portable_cli import run_cli

ROOT = Path(__file__).resolve().parents[1]


class FocusDiffTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.old, self.new = 'old copy.py', 'new.py'
        (self.root / self.old).write_bytes(
            b'raise Exception()\nclass A:\n    def read(n):\n        return n\ndef read(): pass\n')
        (self.root / self.new).write_bytes(
            b'class A:\n    @staticmethod\n    def read(n):\n        return n + 1\ndef read(): return 5\n')

    def invoke(self, *args, status=0, cwd=None, native=False, isolated=False):
        env = dict(os.environ, COPS_SOURCE_CACHE='0')
        if native or isolated:
            cli = [ROOT / 'build/cops'] if native else [sys.executable, '-S', ROOT / 'cops.py']
            result = subprocess.run([*cli, *args], cwd=cwd or self.root, env=env, capture_output=True, timeout=30)
        else:
            result = run_cli(cwd or self.root, *args, env=env)
        self.assertEqual(result.returncode, status, result.stderr)
        if status:
            self.assertEqual(result.stdout, b'')
            return result.stderr.decode()
        self.assertEqual(result.stderr, b'')
        return result.stdout.decode().replace('\r\n', '\n')

    def test_absolute_ranges_decorators_and_unchanged_lines(self):
        out = self.invoke('29', '-d', 'A.read', self.old, self.new, isolated=True)
        self.assertEqual(out, '- "old copy.py" 3-4 A.read\n+ "new.py" 2-4 A.read\n'
                         '@@ -2,0 +2 @@\n+    @staticmethod\n'
                         '@@ -4 +4 @@\n-        return n\n+        return n + 1\n')
        reverse = self.invoke('29', '--diff', 'A.read', self.new, self.old)
        self.assertIn('@@ -2 +2,0 @@\n-    @staticmethod\n', reverse)
        (self.root / self.new).write_bytes(b'\n\n' + (self.root / self.old).read_bytes())
        moved = self.invoke('29', '-d', 'A.read', self.old, self.new)
        self.assertTrue(moved.endswith('5-6 A.read\nunchanged\n'))

    def test_hunk_limit_does_not_truncate_save(self):
        args = ('529', '-dn1', 'A.read', self.old, self.new)
        self.assertTrue(self.invoke('29', *args[1:]).endswith('+1 hunk\n'))
        result = json.loads(self.invoke(*args, '--save-gz', 'all.gz'))
        self.assertEqual(result['more_hunks'], 1)
        self.assertEqual(result['hunks'], [dict(old_start=2, new_start=2, deleted=[], added=['    @staticmethod'])])
        full = json.loads(gzip.decompress((self.root / 'all.gz').read_bytes()))
        self.assertEqual(full, json.loads(self.invoke('29', '--json', '-d', 'A.read', self.old, self.new)))
        self.assertEqual(len(full['hunks']), 2)
        self.assertNotIn('source', full['definitions'][0])
        self.assertIn('overwrite', self.invoke(*args, '--save', self.old, status=2))

    def test_failures_do_not_emit_or_save_a_partial_comparison(self):
        for name, flags in [('read', []), ('A.read,read', []), ('A.read', ['-a']), ('A.read', ['-s'])]:
            self.invoke('29', '-d', *flags, name, self.old, self.new, status=2)
        args = ('29', '-d', 'A.read', self.old, self.new, '--save', 'unused')
        for body, code, reason in [(b'def read(): pass', 1, 'missing'), (b'def (', 2, 'syntax'),
                                   (b'class A:\n    def read():\n' + b'        pass\n' * 4096, 2, '4096')]:
            (self.root / self.new).write_bytes(body)
            self.assertIn(reason, self.invoke(*args, status=code))
        self.assertFalse((self.root / 'unused').exists())

    @unittest.skipUnless((ROOT / 'build/grammars/tree_sitter_c').is_dir(), 'needs the C parser')
    def test_incomplete_declaration_is_not_a_deletion(self):
        (self.root / 'old.c').write_bytes(b'int answer(void) {\n    return 1;\n}\n')
        (self.root / 'new.c').write_bytes(b'int answer(void) {\n    return 4;\n')
        error = self.invoke('29', '-d', 'answer', 'old.c', 'new.c', status=2)
        self.assertIn('incomplete definition', error)

    @unittest.skipUnless(shutil.which('git') and (ROOT / '.git').exists(), 'needs a Git checkout')
    def test_revision_to_working_copy(self):
        target = 'HEAD:src/cops_source.py'
        original = subprocess.check_output(['git', 'show', target], cwd=ROOT)
        changed = self.root / self.new
        changed.write_bytes(original.replace(b'def display(path):', b'def display(path=None):'))
        args = ('29', '-Gd', 'display', target, changed)
        text = self.invoke(*args, cwd=ROOT)
        self.assertIn('- "HEAD:src/cops_source.py"', text)
        self.assertIn('-def display(path):\n+def display(path=None):', text)
        if (ROOT / 'build/cops').is_file():
            self.assertEqual(text, self.invoke(*args, cwd=ROOT, native=True))
