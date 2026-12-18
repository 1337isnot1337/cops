"""Compare the plain file fast path and its handoff to the Python reader."""
import gzip
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / 'build/cops'


@unittest.skipUnless(BINARY.is_file(), 'build the native CLI with make')
class NativeHitsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.python = self.root / 'cops'
        self.python.symlink_to(ROOT / 'cops.py')
        (self.root / 'a').write_bytes(b'red red\r\nred green\nredder\nblue green\r')
        (self.root / 'b').write_text('green\nblue\nred\n')

    def compare(self, *args, fallback=False):
        env = os.environ if fallback else dict(os.environ, PATH='')
        ref = subprocess.run([self.python, *args], cwd=self.root, capture_output=True, input=b'red\n')
        got = subprocess.run([BINARY, *args], cwd=self.root, capture_output=True, input=b'red\n', env=env)
        self.assertEqual((got.returncode, got.stdout, got.stderr),
                         (ref.returncode, ref.stdout, ref.stderr), args)

    def test_samples_and_counts_without_python(self):
        self.compare('54', 'red,green,blue,none,red', 'a')
        self.compare('54', 'redder,re,red,blue', 'a', '-n2')
        self.compare('54', '-n0', 'red,blue', 'a', 'b', 'a')
        self.compare('54', 'red,blue', './a', 'a', '././a', 'b')
        self.compare('54', 'red,blue', 'a', str(self.root / 'a'), fallback=True)
        self.compare('hits', '--tail', 'blue,red,green', 'b', 'a')
        self.compare('54', '-tln2', 'red,green', 'a', 'b')
        self.compare('54', 'missing,absent', 'a')

    def test_bare_counts_keep_repeats_without_repeating_samples(self):
        self.compare('54', '-bn0', 'red,none,blue,red', 'a', 'b')
        self.compare('54', '-tbln2', 'red,green,red', 'a', 'b')
        self.compare('hits', 'green,red,green', 'a', '--bare')
        self.compare('54', '-b', 'missing,absent', 'a')

    def test_bare_is_only_a_hits_option(self):
        self.compare('10', '-b', 'red', 'a', fallback=True)
        self.compare('21', '--bare', 'red', 'a', fallback=True)
        self.compare('54', '-bW2', 'red', 'a', fallback=True)
        self.compare('54', '--window=2', 'red', 'a', fallback=True)

    def test_block_boundary_and_quoted_labels(self):
        data = b'x\n' * 32766 + 'a="é\r\na b\n[ok] é'.encode()
        (self.root / 'cross').write_bytes(data)
        self.compare('54', '--limit=2', 'a=",a b,é,[ok]', 'cross')

    def test_dense_blocks_skip_duplicate_terms_and_retain_tail_in_order(self):
        (self.root / 'dense').write_bytes(
            b'red red\n' * 8192 + b'blue red\r\n' * 8191 + b'red\n' * 8190 + b'green red')
        for flags in ('-n0', '-n4', '-tln3', '-tn4'):
            self.compare('54', flags, 'red,blue,red red,green', 'a', 'dense', 'b')

    def test_unsupported_inputs_preserve_python_behavior(self):
        (self.root / 'c.gz').write_bytes(gzip.compress(b'red\n'))
        (self.root / 'raw').write_bytes(b'red\xff\nred\x00blue')
        (self.root / 'long').write_bytes(b'x' * 80000 + b'red\n')
        for args in [('red', 'c.gz'), ('red', '-'), ('-i', 'RED', 'a'), ('red', 'a', '--json'),
                     ('red', 'a', 'raw'), ('-n0', 'red', 'long'), ('red', 'a', 'missing'),
                     ('red,,blue', 'a'), ('red', 'a', '-t', 'b'), ('-C0', 'red', 'a')]:
            self.compare('54', *args, fallback=True)
