"""Differential coverage for native source lookups, including Python-free invocation."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / 'build/cops'


@unittest.skipUnless(BINARY.is_file(), 'build the native CLI with make')
class NativeLookupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        storage = tempfile.TemporaryDirectory()
        cls.addClassCleanup(storage.cleanup)
        cls.base = Path(storage.name)
        cls.bin = cls.base / 'bin'
        cls.bin.mkdir()
        for utility in ('git', 'find'):
            (cls.bin / utility).symlink_to(shutil.which(utility))
        for name in ('18', '19', '518', '519'):
            (cls.bin / name).symlink_to(BINARY)

    def compare(self, cwd, words, *, native_only=True, direct=False):
        words = list(map(str, words))
        ref = subprocess.run([ROOT / 'cops.py', *words], cwd=cwd, capture_output=True)
        cmd = [self.bin / words[0], *words[1:]] if direct else [BINARY, *words]
        env = {**os.environ, 'PATH': str(self.bin)} if native_only else os.environ
        got = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True)
        self.assertEqual((got.returncode, got.stdout, got.stderr),
                         (ref.returncode, ref.stdout, ref.stderr), words)
        return got

    def test_at_hit_windows_boundaries_and_bytes(self):
        with tempfile.TemporaryDirectory(dir=self.base) as d:
            root = Path(d)
            (root / 'a:b').write_bytes('first\n+?\n\n+?\r\nx\nz\nnext\n+?\ncafé'.encode())
            for words in (('at', 'a:b', '+?', '-C', 1), ('--json', 'at', 'a:b', '+?'),
                          ('at', 'a:b', '+?', '-n', 1, '-C', 6), ('at', 'a:b', ''),
                          ('19', 'a:b:09', '-C', 0), ('519', 'a:b:1', '--context', 99),
                          ('at', './a:b:100'), ('519', 'a:b:10'),
                          ('519', 'a:b', 'no match'), ('19', 'a:b', 'no match')):
                with self.subTest(words=words):
                    self.compare(root, words, direct=words[0].isdigit())
            (root / 'empty').touch()
            self.compare(root, ('519', 'empty:1'), direct=True)

    def test_literal_context_across_blocks_and_final_partial_line(self):
        # Only the Jansson build shares command 10's block reader. The
        # line reader defers to Python for lines longer than 32 KiB.
        native_only = b'10' in subprocess.check_output([BINARY, '--native-ids']).split()
        with tempfile.TemporaryDirectory(dir=self.base) as d:
            root = Path(d)
            first = '\ufeffcafé\none\ntwo\n'.encode()
            line = b'a' * (65526 - len(first)) + b'\nx\nx\nx\n'
            (root / 'log').write_bytes(first + line + 'π!π\nx\nπ!π\n'.encode() +
                                       b'y\n' * 50000 + 'π!π\nπ!π'.encode())
            for words in (('19', 'log', 'π!π', '-C0'), ('519', 'log', 'π!π', '-C1'),
                          ('19', 'log', 'π!π', '-C3', '-n1'), ('519', 'log', 'π!π', '-n4'),
                          ('19', 'log', 'café', '-C0'), ('19', 'log', 'absent')):
                self.compare(root, words, direct=True, native_only=native_only)

    def test_where_git_explicit_scopes_and_literal_paths(self):
        with tempfile.TemporaryDirectory(dir=self.base) as d:
            repo = Path(d)
            subprocess.run(['git', 'init', '-q', repo], check=True)
            name = 'st[ar]*?\\.txt'
            for dirname in ('here', 'other', 'gone', 'ignored', '.hidden'):
                (repo / dirname).mkdir()
                (repo / dirname / name).touch()
            (repo / '.gitignore').write_text('ignored/\n')
            subprocess.run(['git', 'add', '.gitignore', 'here', 'gone'], cwd=repo, check=True)
            (repo / 'gone' / name).unlink()
            (repo / 'other' / name).unlink()
            (repo / 'other' / name).symlink_to('missing-target')
            (repo / 'other' / 'starrX.txt').touch()
            for words in (('where', 'typo/' + name), ('518', name, '-n', 2),
                          ('18', name, '.'), ('where', name, repo / 'other', '--json'),
                          ('where', name, repo), ('where', name, '..'), ('18', 'absent'), ('518', 'absent')):
                with self.subTest(words=words):
                    self.compare(repo / 'here', words, direct=words[0].isdigit())

    def test_where_outside_git_prunes_and_quotes(self):
        with tempfile.TemporaryDirectory(dir=self.base) as d:
            root = Path(d)
            name = 'a?[*]\n"b'
            for dirname in ('.git', '.private', 'elsewhere'):
                (root / dirname).mkdir()
                (root / dirname / name).touch()
            for words in (('18', name, '.'), ('518', name), ('where', name, '.private'),
                          ('where', name, '-n', 1), ('where', 'not present')):
                with self.subTest(words=words):
                    self.compare(root, words, direct=words[0].isdigit())
            (root / 'café').touch()
            self.compare(root, ('where', 'café', '.'))
            self.compare(root, ('at', 'café:1'))
            (root / 'alias').symlink_to(root / 'elsewhere', target_is_directory=True)
            # find on a directory symlink uses its default link handling.
            self.compare(root, ('where', name, 'alias'))
            (root / 'elsewhere' / 'sub').mkdir()
            (root / 'nested-alias').symlink_to(root / 'elsewhere' / 'sub', target_is_directory=True)
            # The lookup traverses the symlink, then displays the lexical relative path.
            self.compare(root, ('where', name, 'nested-alias/..'))

    def test_pathlib_spelling_for_source_names_and_directories(self):
        with tempfile.TemporaryDirectory(dir=self.base) as d:
            root = Path(d)
            (root / 'fixture').mkdir()
            (root / 'fixture' / 'tiny.txt').write_text('first\nsecond\n')
            for words in (('519', './/fixture/tiny.txt:2'),
                          ('19', 'fixture//./tiny.txt/', 'second'),
                          ('19', './fixture//tiny.txt/.:4'),
                          ('518', 'tiny.txt', './/fixture'),
                          ('18', 'fixture/tiny.txt/.', 'fixture/'),
                          ('18', 'tiny.txt/', '././fixture/./')):
                with self.subTest(words=words):
                    self.compare(root, words, direct=True)
            # A leading double slash has platform-defined semantics; retain pathlib's result.
            self.compare(root, ('519', '/' + str(root / 'fixture/tiny.txt') + ':2'), native_only=False)

    def test_fallbacks_preserve_diagnostics_and_save(self):
        with tempfile.TemporaryDirectory(dir=self.base) as d:
            root = Path(d)
            (root / 'binary').write_bytes(b'\x00\xff\nlast')
            for words in (('at', 'binary:1'), ('519', 'binary', 'last'), ('at', 'missing:4'),
                          ('at', 'binary:not-a-line'), ('at', 'binary:1', '-C', -1),
                          ('where', 'binary', 'missing-root'), ('where', 'binary', '--save', 'binary'),
                          ('519', 'binary:1', '--save', 'result')):
                with self.subTest(words=words):
                    self.compare(root, words, native_only=False)
