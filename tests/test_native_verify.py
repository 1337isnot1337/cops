"""Check that a quiet build runs exactly once, including when publication fails."""
import gzip
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / 'build/cops'


@unittest.skipUnless(BINARY.is_file(), 'build the native CLI with make')
class NativeVerifyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if b'53' not in subprocess.check_output([BINARY, '--native-ids']).split():
            raise unittest.SkipTest('native verification requires zlib')

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='cops verify ')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.env = dict(os.environ, PATH=str(self.root), XDG_STATE_HOME=str(self.root / 'state'))
        self.env.pop('COPS_OUTPUT_DAYS', None)

    def invoke(self, *args, status=0):
        result = subprocess.run([BINARY, '53', *args], cwd=self.root, env=self.env,
                                input=b'no stdin\n', capture_output=True, timeout=20)
        self.assertEqual(result.returncode, status, result.stderr)
        return result

    def test_assignments_set_child_path_and_separator_forces_a_literal_program(self):
        folder = self.root / 'bin'
        folder.mkdir()
        child = folder / 'run-test'
        child.write_text('#!/bin/sh\nprintf "%s\\n" "$TEST_FLAG"\nexit 7\n')
        child.chmod(0o700)
        result = self.invoke('PATH=' + str(folder), 'TEST_FLAG=from child', 'run-test', status=7)
        status, flag, path = result.stdout.splitlines()
        self.assertEqual((status, flag), (b'exit 7', b'from child'))
        self.assertEqual(gzip.decompress(Path(os.fsdecode(path)).read_bytes()), b'from child\n')
        (self.root / 'TEST_FLAG=literal').symlink_to(child)
        self.assertEqual(self.invoke('--', 'TEST_FLAG=literal', status=7).stdout.splitlines()[0], b'exit 7')

    def test_success_has_no_log_and_keeps_literal_child_argv(self):
        script = ('import sys; assert sys.stdin.read()==""; '
                  'assert sys.argv[1:]==["-n", "a b", "--json"]; print("progress"*50000)')
        for prefix in ([], ['--']):
            result = self.invoke(*prefix, sys.executable, '-c', script, '-n', 'a b', '--json')
            self.assertEqual((result.stdout, result.stderr), (b'ok\n', b''))
        self.assertFalse((self.root / 'state').exists())

    def test_ordinary_pytest_footer_without_python_or_a_second_call(self):
        child = self.root / 'pytest'
        child.write_text("#!/bin/sh\necho once >> ran\nprintf '\\033[32m==== 2 passed in 0.01s ====\\033[0m\\n'\n")
        child.chmod(0o755)
        self.assertEqual(self.invoke('pytest').stdout, b'ok (2 passed)\n')
        self.assertEqual((self.root / 'ran').read_text(), 'once\n')

    def test_pytest_count_survives_env_without_a_second_run(self):
        child = self.root / 'python'
        child.write_text('#!/bin/sh\necho once >> ran\necho "175 passed, 41 warnings"\n'
                         'echo "log /tmp/cops-pytest-private"\n')
        child.chmod(0o755)
        result = self.invoke('/usr/bin/env', 'PYTHONPATH=src', 'python', '-m', 'pytest', '-q')
        self.assertEqual(result.stdout, b'ok (175 passed, 41 warnings)\n')
        self.assertEqual((self.root / 'ran').read_text(), 'once\n')

    def test_explicit_tails_and_kept_logs_without_python_on_path(self):
        data = b'file.c:2:4: error: missing\nprogress\r\nfinal\xff\n'
        (self.root / 'data').write_bytes(data)
        for options, status, shown, save in [
            (['-n1'], 0, b'...\nfinal\xef\xbf\xbd\n', False),
            (['--tail', '2'], 7, b'...\nprogress\nfinal\xef\xbf\xbd\n', True),
            (['-kn1', '--'], 0, b'...\nfinal\xef\xbf\xbd\n', True),
            (['-n0'], 7, b'', True),
            (['--keep', '--tail=3'], 0, data.decode('utf-8', 'replace').replace('\r\n', '\n').encode(), True),
            (['-k'], 0, b'', True),
        ]:
            with self.subTest(options=options):
                script = 'echo once >> ran; /bin/cat data; exit "$1"'
                result = self.invoke(*options, '/bin/sh', '-c', script, 'check', str(status), '--json', status=status)
                self.assertEqual((self.root / 'ran').read_bytes(), b'once\n')
                (self.root / 'ran').unlink()
                output = result.stdout
                if save:
                    output, path, _ = output.rsplit(b'\n', 2)
                    output += b'\n'
                    self.assertEqual(gzip.decompress(Path(os.fsdecode(path)).read_bytes()), data)
                self.assertEqual(result.stderr, b'')
                self.assertEqual(output, (b'exit 7\n' if status else b'ok\n') + shown)
        empty = self.invoke('-k', '/bin/true')
        self.assertEqual(gzip.decompress(Path(os.fsdecode(empty.stdout.splitlines()[-1])).read_bytes()), b'')

    def test_edge_previews_run_once_and_keep_lossy_success(self):
        for options, data, status, shown, save in [
            (['-p'], b'one\r\ntwo\n', 0, b'one\ntwo\n', False),
            (['--peek'], b'\n\nthree\r', 0, b'\n\nthree\n', True),
            (['-e1'], b'a\nb\nc\nd\n', 0, b'a\n... 2 more\nd\n', True),
            (['-ke1'], b'\xef\xbf\xbd\n', 0, b'\xef\xbf\xbd\n', True),
            (['--edges=2'], b'\xef\xbf\xbd\n', 0, b'\xef\xbf\xbd\n', False),
            (['--edges', '2'], b'\xf0\x9f\n\xff\n', 0, b'\xef\xbf\xbd\n\xef\xbf\xbd\n', True),
            (['-p'], b'bad\0input\n', 7, b'bad\0input\n', True),
            (['-p'], b'a\n' + '字'.encode() * 90000 + b'\nz', 0, ('a\n' + '字' * 160 + '…\nz\n').encode(), True),
        ]:
            with self.subTest(flags=options, size=len(data)):
                (self.root / 'data').write_bytes(data)
                script = 'echo once >> ran; /bin/cat data; exit "$1"'
                result = self.invoke(*options, '/bin/sh', '-c', script, 'check', str(status), '--json', status=status)
                self.assertEqual((self.root / 'ran').read_bytes(), b'once\n')
                (self.root / 'ran').unlink()
                output = result.stdout
                if save:
                    output, path, _ = output.rsplit(b'\n', 2)
                    output += b'\n'
                    self.assertEqual(gzip.decompress(Path(os.fsdecode(path)).read_bytes()), data)
                self.assertEqual(output, (b'exit 7\n' if status else b'ok\n') + shown)

    def test_edge_reads_from_pipe_files_and_gzip_without_python(self):
        data = b'a\r\n\n' + b'padding\n' * 32768 + b'\xf0\x9f\r\n' + '🍊😀x'.encode()
        (self.root / 'text').write_bytes(data)
        (self.root / 'text.gz').write_bytes(gzip.compress(data))
        for args in (['-n2', '-t2', '-W2'], ['--head=0', '--tail', '1'], ['-n1', '-t0'], ['-n0', '-t0']):
            for paths in ([], ['text'], ['text.gz'], ['text', 'text.gz']):
                with self.subTest(args=args, paths=paths):
                    options = dict(cwd=self.root, env=self.env, capture_output=True, input=data, timeout=15)
                    cmd = ['119', *args, *paths]
                    native = subprocess.run([BINARY, *cmd], **options)
                    portable = subprocess.run([sys.executable, '-BS', ROOT / 'cops.py', *cmd], **options)
                    self.assertEqual(portable.returncode, 0, portable.stderr)
                    self.assertEqual((native.returncode, native.stdout, native.stderr), (0, portable.stdout, b''))

    def test_edge_preview_counts_past_nul_and_preserves_the_rest(self):
        self.env['COPS_TEXT_GZIP'] = '1'
        row = b'\0' + 'π'.encode() + b'\xff' * 50
        data = (row + b'\n') * 32
        result = subprocess.run([BINARY, '119', '-n16', '-t16'], cwd=self.root, env=self.env,
                                input=data, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(result.stdout.decode()), 6000)
        expected = b'\n'.join([row.decode('utf-8', 'surrogateescape').encode('utf-8', 'backslashreplace')] * 32)
        prefix, footer = result.stdout.split(b'\n[Rendered output: ')
        self.assertTrue(footer.startswith(f'{len(expected.decode())} characters.'.encode()))
        path = Path(os.fsdecode(footer.split(b'\nFull text: ')[1].rstrip(b'\n')))
        self.assertEqual(gzip.decompress(path.read_bytes()), expected)
        offset = int(footer.split(b'tail -c+')[1].split(b']')[0])
        self.assertEqual(prefix, expected[:offset - 1])

    def test_failure_matches_portable_and_keeps_output_bytes(self):
        from contextlib import chdir, redirect_stdout
        from io import StringIO
        from unittest.mock import patch

        import cops

        # The test PATH excludes Python. Use absolute paths and refuse a second run.
        child = 'set -Ce; : > ran; /bin/cat data; echo stderr >&2; exit 19'
        error = b'\x1b[1mfile.c:2:4:\x1b[m \x1b[31merror: \x1b[mundeclared name\n'
        for data in [b'a\n' * 10000, b'bad\xff\xe2\x80\r\ntruncated\x00\n', b'x' * 40000,
                     b'x' * 65526 + b'\n' + error + b'note\r\n' * 12, error * 12,
                     b'a\n' * 12 + error, b'x' * 4200 + b'\n' + error,
                     b'a.c:8: error: \x1b[2J\nr.rs:1:4: error[E0425]: name\n' + b'progress\n' * 40,
                     b'file.ts(3,2): error TS2304: ' + '失'.encode() * 320 + b'\n' * 12,
                     b'main.go:3:13: undefined: noStart\n' + b'note\n' * 10,
                     b'demo.o:(.text+0x12): undefined reference to run\n' + b'note\n' * 10,
                     b'x' * 65504 + b'\nfile.cpp:12: multiple definition of read()\n' + b'note\n' * 10,
                     b'ld.lld: \x1b[31merror:\x1b[m undefined symbol: f(int)\n' + b'>>> referenced by main.o\n' * 9,
                     b'x' * 65515 + b'\n/usr/bin/ld: cannot find -lwidgets\n' + b'note\n' * 12,
                     b'warning: cannot find -lfoo\nld: cannot find -lwidgets\n' + b'note\n' * 12,
                     b'ld.gold: error: cannot find libwidgets.so\n' + b'note\n' * 12,
                     b'ld.lld: \x1b[31merror:\x1b[m unable to find library -lwidgets\n' + b'note\n' * 12,
                     b'cli.go:\x1b[34m2:6\x1b[0m: invalid operation\n' + b'note\n' * 10,
                     b'\x1b[31mFAIL: \x1b[0mtest_a (example.Tests.test_a) [row] (n=2)\r\n' + b'next\n' * 10,
                     b'ERROR: setUpClass (test_compare.ParseTests)\n' + b'next\n' * 10,
                     b'src/test.py:7: AssertionError\n' + b'next\n' * 10,
                     b'test.py:13: pkg.CustomException\n' + b'next\n' * 10,
                     b'x' * 65510 + b'\nCMake Error at my install.cmake:7 (file):\r\n  missing library\n' + b'\n' * 10,
                     b'x' * 65467 + b'\nCMake Error at install.cmake:1 (file):\r\n  file INSTALL cannot find\r\n'
                     b'  "dir with\r\n  spaces/missing.a": No such file or directory.\nCall Stack:\n' + b'  next\n' * 10,
                     b'CMake Error at file.cmake:1 (message):\n  stop\n\n  separate\n' + b'next\n' * 10,
                     b'progress\n' * 10 + b'CMake Error at file.cmake:1 (message):\n  stop\n',
                     b'test/round trip.cpp:71: Failure\nExpected equality of these values:\n' + b'info\n' * 12,
                     b'warning: unused\n --> first.rs:7:9\nerror: invalid\n\n --> old.rs:1:2\n' + error + b'\n' * 10,
                     b'x' * 65499 + b'\n\x1b[1merror[E0308]\x1b[m: mismatch\r\n  --> src/a b.rs:1:2\r\n' + b'\n' * 10,
                     b'progress\n' * 10 + b'error: invalid syntax\n --> src/main.rs:1:2\n',
                     b'error: invalid syntax\n --> src/main.rs:1:2\n' + b'note\n' * 6,
                     'a\rb\r\nc\vd\fe\u0085f\u2028g\u2029h\x1ci\x1dj\x1e'.encode(),
                     b'\xff' * 4500]:
            with self.subTest(length=len(data)):
                (self.root / 'data').write_bytes(data)
                args = ['/bin/sh', '-c', child]
                native = self.invoke(*args, status=19)
                (self.root / 'ran').unlink()
                out = StringIO()
                with chdir(self.root), patch.dict(os.environ, self.env, clear=True), redirect_stdout(out):
                    self.assertEqual(cops.main(['53', *args]), 19)
                (self.root / 'ran').unlink()
                preview, path = native.stdout.rstrip(b'\n').rsplit(b'\n', 1)
                self.assertEqual(preview, out.getvalue().encode().rstrip(b'\n').rsplit(b'\n', 1)[0])
                log = Path(os.fsdecode(path))
                self.assertEqual(gzip.decompress(log.read_bytes()), data + b'stderr\n')
                self.assertEqual(log.stat().st_mode & 0o077, 0)

    def test_signals_and_exec_failure(self):
        self.assertEqual(self.invoke('/bin/sh', '-c', 'kill -TERM $$', status=143).stdout, b'exit 143\n')
        self.assertIn(b'missing-program', self.invoke('missing-program', status=2).stderr)

    def test_expiration_uses_the_same_private_files_as_portable(self):
        self.env.update(COPS_OUTPUT_DAYS='1', COPS_TEXT_GZIP='1')
        def fail():
            result = self.invoke('/bin/sh', '-c', 'echo report; exit 8', status=8)
            return Path(os.fsdecode(result.stdout.splitlines()[-1]))

        expired = fail()
        self.assertRegex(expired.name, r'^expiring-verify-[a-z0-9_]{8}\.log\.gz$')
        os.utime(expired, (1, 1))
        fresh = fail()
        self.assertFalse(expired.exists())
        self.assertEqual(gzip.decompress(fresh.read_bytes()), b'report\n')
        self.assertEqual(fresh.parent.stat().st_mode & 0o077, 0)

    def test_output_failure_does_not_repeat_command(self):
        (self.root / 'state').touch()
        self.env['PATH'] = os.environ['PATH']
        for options, code in [([], 7), (['-kn1'], 0), (['-p'], 7)]:
            with self.subTest(options=options):
                script = 'echo 1 >> ran; echo broken; exit "$1"'
                result = self.invoke(*options, '/bin/sh', '-c', script, 'check', str(code), status=2)
                self.assertEqual((self.root / 'ran').read_text(), '1\n')
                (self.root / 'ran').unlink()
                self.assertEqual(result.stdout, b'exit 7\nbroken\n' if code else b'')
                self.assertIn(b'cannot save check output', result.stderr)
