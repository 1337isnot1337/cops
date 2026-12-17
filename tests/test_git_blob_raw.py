"""Raw physical lines must match the committed bytes, including final delimiters."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
NATIVE = ROOT / 'build/cops'


@unittest.skipUnless(NATIVE.is_file(), 'build the native CLI with make')
class RawBlobTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.repo = Path(tmp.name)
        cls.git = shutil.which('git')
        cls.env = dict(os.environ, GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull)
        cls.body = [b'\r\n', b'a\xff\x00b\n', b'\n', b'x' * 180000 + b'\n', b'last\x80']
        for args in (['init', '-q'], ['config', 'user.email', 'fixture@example.invalid'],
                     ['config', 'user.name', 'Fixture']):
            subprocess.run([cls.git, *args], cwd=cls.repo, env=cls.env, check=True)
        (cls.repo / 'sample').write_bytes(b''.join(cls.body))
        cls.text = ['first\r', '', '☀️ "escaped" \\ ' * 16000, 'final']
        (cls.repo / 'text').write_bytes('\n'.join(cls.text).encode())
        (cls.repo / 'empty').touch()
        for args in (['add', 'sample', 'text', 'empty'], ['commit', '-qm', 'fixture']):
            subprocess.run([cls.git, *args], cwd=cls.repo, env=cls.env, check=True)
        (cls.repo / 'sample').write_bytes(b'different\n')

    def call(self, *args, env=None, program=NATIVE):
        return subprocess.run([program, *map(str, args)], cwd=self.repo, env=env or self.env,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=10)

    def test_bytes_and_named_numeric_forms(self):
        for program, command in [(NATIVE, ['30']), (NATIVE, ['repo', 'lines']),
                                 (ROOT / 'cops.py', ['repo', 'lines'])]:
            for lo, hi in [(1, 1), (1, 3), (3, 5), (4, 4), (5, 100), (8, 12)]:
                result = self.call(*command, '-r', 'HEAD:sample', lo, hi, program=program)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, b''.join(self.body[lo-1:hi]))
            empty = self.call(*command, '--raw', 'HEAD:empty', 1, 10, program=program)
            self.assertEqual((empty.returncode, empty.stdout), (0, b''))

    def test_reject_incompatible_flags_and_git_failure(self):
        for argv in [('530',), ('30', '--json'), ('30', '-n'), ('30', '--number'), ('--json', 'repo', 'lines'),
                     ('--save', 'unused', 'repo', 'lines'), ('30', '--save', 'unused'), ('30', '--save=')]:
            proc = self.call(*argv, '-r', 'HEAD:sample', 1, 1)
            self.assertEqual((proc.returncode, proc.stdout), (2, b''), proc.stderr)
        self.assertFalse((self.repo / 'unused').exists())
        bad = self.call('30', '-r', 'HEAD:missing', 1, 8)
        self.assertEqual((bad.returncode, bad.stdout), (2, b''))
        self.assertTrue(bad.stderr)

    def test_one_git_process_for_formatted_and_json_reads_of_large_blobs(self):
        with tempfile.TemporaryDirectory() as td:
            bindir = Path(td)
            count = bindir / 'calls'
            git = bindir / 'git'
            env = dict(self.env, PATH=td, CALLS=str(count), REAL_GIT=self.git, XDG_STATE_HOME=td)
            git.write_text('#!/bin/sh\necho "$*" >>"$CALLS"\nexec "$REAL_GIT" "$@"\n')
            git.chmod(0o755)
            for lo, hi in ((1, 1), (2, 4), (3, 3), (4, 99), (5, 5)):
                data = self.call('530', 'HEAD:text', lo, hi, env=env)
                self.assertEqual(data.returncode, 0, data.stderr)
                self.assertEqual(json.loads(data.stdout)['lines'], self.text[lo - 1:hi])
            numbered = self.call('30', '-n', 'HEAD:text', 1, 2, env=env)
            self.assertEqual((numbered.returncode, numbered.stdout, numbered.stderr), (0, b'1\tfirst\r\n2\t\n', b''))
            long = self.call('30', 'HEAD:text', 2, 4, '-n', env=env)
            self.assertEqual((long.returncode, long.stderr), (0, b''))
            self.assertEqual(len(long.stdout.decode()), 6000)
            full = Path(long.stdout.decode().rsplit('Full text: ', 1)[1].strip())
            self.assertEqual(full.read_bytes(), ('2\t\n3\t' + self.text[2] + '\n4\tfinal').encode())
            self.assertEqual(count.read_text().splitlines(), ['cat-file blob HEAD:text'] * 7)

    def test_one_git_process_even_after_output_or_early_close(self):
        with tempfile.TemporaryDirectory() as td:
            bindir = Path(td)
            count = bindir / 'calls'
            git = bindir / 'git'
            env = dict(self.env, PATH=td, CALLS=str(count), REAL_GIT=self.git)
            git.write_text('#!/bin/sh\necho call >>"$CALLS"\nexec "$REAL_GIT" "$@"\n')
            git.chmod(0o755)
            good = self.call('30', '-r', 'HEAD:sample', 1, 2, env=env)
            self.assertEqual((good.returncode, good.stdout), (0, b''.join(self.body[:2])))
            with subprocess.Popen([NATIVE, '30', '-r', 'HEAD:sample', '1', '5'], cwd=self.repo, env=env,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE) as p:
                p.stdout.close()
                self.assertEqual(p.wait(10), 0, p.stderr.read())
            git.write_text('#!/bin/sh\necho call >>"$CALLS"\nprintf partial\nexit 7\n')
            failed = self.call('30', '-r', 'HEAD:sample', 1, 2, env=env)
            self.assertNotEqual(failed.returncode, 0)
            self.assertEqual(failed.stdout, b'partial')
            self.assertEqual(count.read_text().splitlines(), ['call'] * 3)
