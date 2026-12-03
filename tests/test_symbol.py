import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

CLI = Path(__file__).resolve().parents[1] / 'cops.py'


class SymbolTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def call(self, *args):
        return subprocess.run([sys.executable, str(CLI), *args], cwd=self.root,
                              capture_output=True, text=True)

    def test_scope_decorators_source_order_and_encoding(self):
        (self.root / 'x y.py').write_bytes(
            b'# coding: latin-1\ntext = "def read(): fake"\nclass A:\n'
            b'    @(\n        deco\n    )\n    async def read(self):\n'
            b'        def inner(): return "caf\xe9"\n        return inner()\n'
            b'if flag:\n    def read(): pass\n'
        )
        p = self.call('527', 'A.read.inner,read', 'x y.py')
        self.assertEqual(p.returncode, 0, p.stderr)
        rows = json.loads(p.stdout)['definitions']
        self.assertEqual([(r['name'], r['start'], r['end']) for r in rows],
                         [('A.read', 4, 9), ('A.read.inner', 8, 8), ('read', 11, 11)])
        self.assertIn('café', rows[1]['source'])
        self.assertTrue(rows[0]['source'].startswith('    @(\n'))
        p = self.call('27', 'A.read.inner', 'x y.py')
        self.assertEqual(p.stdout, '8\n        def inner(): return "café"\n')

    def test_partial_missing_invalid_and_overwrite(self):
        (self.root / 'one.py').write_text('def match(): pass\n')
        (self.root / 'bad.py').write_text('def broken(:\n')
        self.assertEqual(self.call('27', 'none', 'one.py').returncode, 1)
        p = self.call('527', 'none,match', 'one.py')
        self.assertEqual(p.returncode, 1)
        self.assertEqual(json.loads(p.stdout)['missing'], ['none'])
        p = self.call('527', 'match', 'one.py', 'bad.py')
        self.assertEqual(p.returncode, 2)
        self.assertEqual(len(json.loads(p.stdout)['definitions']), 1)
        self.assertIn('bad.py:1', p.stderr)
        self.assertEqual(self.call('27', 'match', 'missing.py').returncode, 2)
        self.assertEqual(self.call('27', '.match', 'one.py').returncode, 2)
        self.assertEqual(self.call('27', 'match', 'one.py', '--save', './one.py').returncode, 2)
        self.assertEqual((self.root / 'one.py').read_text(), 'def match(): pass\n')

    def test_long_source_bounded_and_recoverable(self):
        src = 'class Huge:\n' + ''.join(f'    member_{n} = {n}\n' for n in range(500))
        (self.root / 'big file.py').write_text(src)
        p = self.call('symbol', 'Huge', 'big file.py', '--save', 'out.json')
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertLess(len(p.stdout), 5000)
        self.assertIn("sed -n '1,501p' -- 'big file.py'", p.stdout)
        self.assertEqual(json.loads((self.root / 'out.json').read_text())['definitions'][0]['source'],
                         src.rstrip('\n'))
