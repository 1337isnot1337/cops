"""The native subset of 55 must match one complete portable invocation."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / 'build/cops'


@unittest.skipUnless(BINARY.is_file(), 'build the native CLI with make')
class NativeBatchTests(unittest.TestCase):
    def setUp(self):
        self.work = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.work / 'a').write_bytes('café\t"test"\r\nred\nred\nlast'.encode())
        (self.work / 'b b').write_bytes(b'one\n' * 1000)
        (self.work / 'empty').touch()

    def compare(self, *args, fallback=False):
        env = dict(os.environ, XDG_STATE_HOME=str(self.work), XDG_RUNTIME_DIR=str(self.work), NO_COLOR='1')
        env.pop('COPS_SOURCE_CACHE', None)
        def run(argv):
            p = subprocess.run(argv, cwd=self.work, env=env, capture_output=True, input=b'private input\n', timeout=10)
            if b'\nFull text: ' in p.stdout:
                preview, path = p.stdout.rstrip(b'\n').rsplit(b'\nFull text: ', 1)
                artifact = Path(os.fsdecode(path))
                self.assertEqual(artifact.parent, self.work / 'cops/output')
                return p.returncode, (preview, artifact.read_bytes()), p.stderr
            return p.returncode, p.stdout, p.stderr
        expected = run([sys.executable, ROOT / 'cops.py', *args])
        if not fallback:
            env['PATH'] = ''
        self.assertEqual(run([BINARY, *args]), expected, args)
        return expected

    def test_local_reads_without_python(self):
        for prefix in (('55',), ('batch', '--frame'), ('55', '-f'), ('555',), ('55', '--json')):
            with self.subTest(prefix=prefix):
                self.compare(*prefix, '11', '-n', 'a', '1', '2', '::', '24', 'a', '::', '11', 'empty',
                             '::', '54', 'red,absent', 'a', '::', '123', 'a', '::', '124', 'a',
                             '::', '125', 'a', 'b b', '::', '126', '-l', 'a')
        if b'114' in subprocess.check_output([BINARY, '--native-ids']).split():
            self.compare('55', '114', '-b', 'a:1-2,4', '::', '11', 'b b', '-t1')

    def test_limit_applies_to_each_read_and_misses_do_not_stop_the_batch(self):
        for prefix in (('55',), ('55', '-f'), ('555',)):
            code, output, _ = self.compare(*prefix, '11', 'b b', '::', '54', 'absent', 'a', '::', '11', 'b b')
            self.assertEqual(code, 1)
            self.assertEqual(output.count(b'one'), 2000)

    def test_file_searches_and_warm_symbols(self):
        path = 'module.py'
        (self.work / path).write_text('# source\n' * 100 + 'def work():\n    return 7\nwork()\n')
        ids = subprocess.check_output([BINARY, '--native-ids']).split()
        if b'10' in ids:
            self.compare('55', '10', '-Fn1', 'return', path, '::', '11', path, '101', '102')
        if b'111' in ids:
            self.compare('55', '-f', '111', path, '::', '110', '-n2', path, '::', '11', path, '101')
            self.compare('555', '111', '-n1', path, '::', '110', 'empty')
        if b'122' in ids:
            # Running the reference first populates the same private source cache.
            for prefix in (('55',), ('55', '-f'), ('555',)):
                self.compare(*prefix, '28', '-l', path, '::', '27', 'work', path,
                             '::', '29', '-l', 'work', path, '::', '11', path, '1', '3')
            self.compare('55', '28', '-l', path, '::', '27', 'absent', path, fallback=True)
            if b'111' in ids:
                self.compare('55', '111', path, '::', '27', 'work', path)

    def test_fallback_preserves_boundaries_and_never_saves(self):
        for tail in (('11', 'missing'), ('11', 'a', '--json'), ('511', 'a'), ('55', '11', 'a'),
                     ('11', 'a', '--save', 'out'), ('11', 'a', '--save-gz', 'out'),
                     ('10', '-c', 'red', 'a', '--save', 'out'), ('28', '--json', 'a'),
                     ('10', '--json', 'red', 'a'), ('10', 'red', 'a', '--json'),
                     ('114', '--json', 'a:1'), ('114', 'a:1', '--json'),
                     ('27', '-G', 'work', ':module.py'), ('114', '-Gb', 'a:1'),
                     ('54', 'red', '-'), ('11', '/dev/stdin', '1'), ()):
            with self.subTest(tail=tail):
                self.compare('55', '-f', '11', 'a', '::', *tail, fallback=True)
                self.assertFalse((self.work / 'out').exists())
        self.compare('55', '-p', '11', 'a', fallback=True)

    def test_scoped_reads_fall_back_as_a_unit(self):
        (self.work / 'big.py').write_text('def f():\n' + '    value = 1\n' * 600)
        self.compare('55', '114', '-s', 'big.py:1', 'missing.py:1', fallback=True)
        self.assertEqual(len(list((self.work / 'cops/output').glob('*'))), 2)

    def test_abandoned_large_read_leaves_exactly_one_recovery_file(self):
        (self.work / 'long').write_text('line\n' * 20000)
        p = subprocess.run([BINARY, '55', '11', 'long', '::', '11', 'a'], cwd=self.work,
                           env=dict(os.environ, XDG_STATE_HOME=str(self.work)), capture_output=True, check=True)
        self.assertEqual(p.stdout.count(b'last\n'), 1)
        self.assertEqual(len(list((self.work / 'cops/output').glob('*'))), 1)
