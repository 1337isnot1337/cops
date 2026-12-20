"""Compare the native search and its handoff to the Python reader."""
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
        self.compare('554', '-b', 'red,red,green,absent', 'a', 'b')
        self.compare('554', '-tLn3', 'red,green,blue', 'a', 'b')
        self.compare('54', '-ln0', 'red', 'a', '--json')
        self.compare('hits', '--tail', 'blue,red,green', 'b', 'a')
        self.compare('54', '-tln2', 'red,green', 'a', 'b')
        self.compare('54', '-btLn3', 'red,green,blue', 'a', 'b')
        self.compare('54', '--ranges', 'red,blue,green', 'a')
        self.compare('54', 'missing,absent', 'a')
        self.compare('54', '-itn2', 'Red,RED,bLue', 'a', 'b')
        self.compare('54', '--ignore-case', '-W1', 'RED,Green', 'a')

    def test_bare_counts_keep_repeats_without_repeating_samples(self):
        self.compare('54', '-bn0', 'red,none,blue,red', 'a', 'b')
        self.compare('54', '-tbln2', 'red,green,red', 'a', 'b')
        self.compare('hits', 'green,red,green', 'a', '--bare')
        self.compare('54', '-b', 'missing,absent', 'a')

    def test_bare_is_only_a_hits_option(self):
        self.compare('10', '-b', 'red', 'a', fallback=True)
        self.compare('21', '--bare', 'red', 'a', fallback=True)
        self.compare('54', '-bW2', 'red', 'a')
        self.compare('54', '--window=2', 'red', 'a')

    def test_windows_merge_first_hits_across_blocks_without_python(self):
        block = 65536
        data = (b'red' + b'x' * (block - 5) + b'green' +
                b'q' * (block - 8) + b'blue\r\n' +
                b'red green  blue\n' + b'y' * (block - 20) + b'red')
        self.assertEqual(len(data), 3 * block)
        (self.root / 'cross').write_bytes(data)
        for opts in (['-W3'], ['-btW2', '-n2'], ['--window', '1', '-n4']):
            self.compare('54', *opts, 'blue,gre,green,red,blue,missing', 'cross')
        self.compare('54', '-W1', 'green,red,blue', 'cross', 'a')
        self.compare('54', '-W2', 'qbl,ue,red', 'cross')
        self.compare('54', '-W2', 'red,blue', 'a', 'cross', '-t')
        self.compare('54', '-W9000', '-n0', 'red,blue', 'a', 'cross')
        self.compare('54', '-ibn0', 'RED,green,blue,red', 'cross')
        (self.root / 'cross').write_bytes(b'green\n' + data)
        self.compare('54', '-tln2', 'red,green,blue', 'a', 'cross')

    def test_large_window_samples_recover_without_rescanning_in_python(self):
        terms = [f'k{i:02d}v' for i in range(16)]
        row = ('x' * 1200).join(terms)
        (self.root / 'long').write_text(row)
        env = dict(os.environ, PATH='', XDG_STATE_HOME=str(self.root / 'state'), COPS_TEXT_GZIP='0')
        run = subprocess.run([BINARY, '54', '-W510', ','.join(terms), 'long'],
                             cwd=self.root, capture_output=True, env=env)
        self.assertEqual((run.returncode, run.stderr), (0, b''))
        archive, = self.root.glob('state/cops/output/*.txt')
        sample = ('x' * 510 + '…' + 'x' * 510).join(terms)
        self.assertEqual(archive.read_text(), ' '.join(t + '=1' for t in terms) + '\n1:' + sample)

    def test_windows_defer_to_character_offsets_and_large_radii(self):
        (self.root / 'utf8').write_bytes(('é' * 70000 + 'red💬').encode())
        for args in (['-W1', 'red,💬', 'utf8'], ['-W1', 'red', 'a', 'utf8'],
                     ['-W10000', 'red', 'a'], ['-W0', 'red', 'a'], ['-lW1', 'red', 'a']):
            self.compare('54', *args, fallback=True)

    def test_block_boundary_and_quoted_labels(self):
        data = b'x\n' * 32766 + 'a="é\r\na b\n[ok] é'.encode()
        (self.root / 'cross').write_bytes(data)
        self.compare('54', '--limit=2', 'a=",a b,é,[ok]', 'cross')

    def test_dense_blocks_skip_duplicate_terms_and_retain_tail_in_order(self):
        (self.root / 'dense').write_bytes(
            b'red red\n' * 8192 + b'blue red\r\n' * 8191 + b'red\n' * 8190 + b'green red')
        for flags in ('-n0', '-n4', '-tln3', '-tn4', '-tLn64', '-ln20'):
            self.compare('54', flags, 'red,blue,red red,green', 'a', 'dense', 'b')
        if b'53' in subprocess.check_output([BINARY, '--native-ids']).split():  # zlib
            (self.root / 'dense.GZ').write_bytes(gzip.compress((self.root / 'dense').read_bytes()))
            self.compare('54', '-tn2', 'red,green,blue', 'a', 'dense.GZ', 'b')

    def test_unsupported_inputs_preserve_python_behavior(self):
        (self.root / 'c.gz').write_bytes(gzip.compress(b'red\n') * 2)
        (self.root / 'raw').write_bytes(b'red\xff\nred\x00blue')
        (self.root / 'long').write_bytes(b'x' * 80000 + b'red\n')
        (self.root / 'fold').write_text('Straße\n', encoding='utf-8')
        for args in [('red', 'c.gz'), ('red', '-'), ('-i', 'STRASSE', 'fold'),
                     ('red', 'a', 'raw'), ('red', 'a', 'long'), ('red', 'a', 'missing'),
                     ('red,,blue', 'a'), ('red', 'a', '-t', 'b'), ('-C0', 'red', 'a')]:
            self.compare('54', *args, fallback=True)
