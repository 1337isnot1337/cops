"""Check that faster native search paths keep the Python reader's results."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / 'build/cops'
BLOCK = 65536


@unittest.skipUnless(BINARY.is_file(), 'build the native CLI with make')
class SearchFastTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.python = self.root / 'cops'
        self.python.symlink_to(ROOT / 'cops.py')
        self.work = self.root / 'work'
        self.work.mkdir()

    def compare(self, *args, path=''):
        """An empty PATH proves that the native reader needed no Python or rg."""
        ref = subprocess.run([self.python, *args], cwd=self.work, capture_output=True)
        got = subprocess.run([BINARY, *args], cwd=self.work, capture_output=True,
                             env={**os.environ, 'PATH': path})
        self.assertEqual((got.returncode, got.stdout, got.stderr),
                         (ref.returncode, ref.stdout, ref.stderr), args)
        return got

    def test_folded_hits_in_utf8_logs_need_no_python(self):
        rows = ['✓ Passed', '✗ FAILED — naïve “quote” …', 'plain Error', 'ÉCOLE error', '日本語 💬 failed™ ℹ',
                'warning: ΣΑΣ']
        (self.work / 'log').write_text('\n'.join(rows * 1500) + '\n', encoding='utf-8')
        (self.work / 'ascii').write_text('Failed\r\nERROR failed\n')
        for args in [('failed,error,passed,absent',), ('-n4', 'FAILED,Error'), ('-tn3', 'failed,WARNING'),
                     ('-ln20', 'error'), ('-tLn64', 'passed,failed'), ('-bn0', 'error,failed,error')]:
            for command in '54', '554':
                with self.subTest(command=command, args=args):
                    self.compare(command, '-i', *args, 'log', 'ascii')

    def test_characters_that_fold_to_ascii_still_match(self):
        # Every character here has an ASCII character in its full case folding.
        for char in 'ßİŉſǰẖẗẘẙẚẞ\u212aﬀﬁﬂﬃﬄﬅﬆ':
            fold = char.casefold()
            terms = sorted({c for c in fold if c.isascii()} | ({fold[:2]} if fold[:2].isascii() else set()))
            with self.subTest(char=char, terms=terms):
                (self.work / 'fold').write_text(f'-\n[{char}]\n-\n', encoding='utf-8')
                got = self.compare('54', '-i', ','.join(terms).upper(), 'fold', path=os.environ['PATH'])
                self.assertEqual(got.stdout.decode(), ' '.join(f'{t.upper()}=1' for t in terms) + f'\n2:[{char}]\n')
        # Invalid UTF-8, a term outside ASCII and character windows use Python.
        (self.work / 'raw').write_bytes(b'Red\xff\nred\n')
        (self.work / 'accent').write_text('É red\n', encoding='utf-8')
        for args in [('red', 'raw'), ('é', 'accent'), ('-W2', 'RED', 'accent')]:
            with self.subTest(args=args):
                self.compare('54', '-i', *args, path=os.environ['PATH'])

    def test_unicode_spaces_are_not_case_folds_or_physical_newlines(self):
        # Paragraph searches treat these as whitespace. Log reads count LF only.
        spaces = '\u00a0\u0085\u1680\u2009\u2028\u2029\u202f\u205f\u3000'
        # Keep each sample within the native reader's four-row limit.
        for start in range(0, len(spaces), 4):
            text = 'OK\n' * 25000 + ''.join(f'Error{c}1{c}000 ms{c}ERROR\n' for c in spaces[start:start + 4])
            (self.work / 'localized').write_text(text, encoding='utf-8')
            for code in ('54', '554'):
                self.compare(code, '-in4', 'error,absent', 'localized')

    def test_folded_scan_edges_and_false_candidates(self):
        near = b'exxxr e---R eRROx\n'  # The ends of "error" with the wrong middle.
        cases = {
            'near': near * 400 + b'ErRoR\n' + near * 200 + b'error',
            'repeat': (b'e' * 70 + b'\n') * 90 + (b'eR' * 30 + b'\n') * 90 + b'eRRoR\n' + b'e' * 60 + b'RROR\n',
            'dense': b'error ERROR\r\nx\n' * 9000 + b'Error',
            'punctuation': b'{ERR} @x `X [err]\n' * 20 + b'[ERR] `x @X\n' * 20,
            'blocks': b''.join(b'.' * (BLOCK - k) + b'\nERROR\n' for k in range(2, 9)),
        }
        # Move a hit through every vector position and up to the end of input.
        cases['offsets'] = b''.join(b'.' * n + b'eRRor' + b'.' * (n % 37) + b'\n' for n in range(140))
        for name, data in cases.items():
            (self.work / name).write_bytes(data)
            for flags in ('-in0', '-in4', '-itn3', '-itLn64'):
                with self.subTest(name=name, flags=flags):
                    self.compare('54', flags, 'error,r,[err],`x,' + 'error' * 20, name)
        near = near.replace(b'\n', b' ')
        (self.work / 'line').write_bytes(near * 9000 + b'ERROR' + near * 9000 + b'\nerror\n')
        for flags in ('-in0', '-iln2', '-iW3'):
            with self.subTest(name='line', flags=flags):
                self.compare('54', flags, 'error,absent', 'line')

    @unittest.skipUnless(shutil.which('rg'), 'requires ripgrep')
    def test_folded_match_after_many_false_candidates(self):
        near = b'exxxr e---R eRROx\n'
        (self.work / 'log').write_bytes(near * 5000 + b'an ERROR\n' + near * 5000 + b'Error')
        for args in [('10', '-i', 'error', 'log'), ('510', '-icn1', 'error', 'log'),
                     ('10', '-iw', 'error', 'log'), ('10', '-in0', 'error', 'log'),
                     ('510', '-iC1', 'error', 'log'), ('10', '-i', 'errors', 'log')]:
            with self.subTest(args=args):
                self.compare(*args, path=os.environ['PATH'])


if __name__ == '__main__':
    unittest.main()
