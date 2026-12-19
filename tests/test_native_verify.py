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

    def test_success_has_no_log_and_keeps_literal_child_argv(self):
        script = ('import sys; assert sys.stdin.read()==""; '
                  'assert sys.argv[1:]==["-n", "a b", "--json"]; print("progress"*50000)')
        for prefix in ([], ['--']):
            result = self.invoke(*prefix, sys.executable, '-c', script, '-n', 'a b', '--json')
            self.assertEqual((result.stdout, result.stderr), (b'ok\n', b''))
        self.assertFalse((self.root / 'state').exists())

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

    def test_failure_matches_portable_and_keeps_output_bytes(self):
        child = ("import os; open('ran','x').close(); "
                 "os.write(1,open('data','rb').read()); os.write(2,b'stderr\\n'); raise SystemExit(19)")
        error = b'\x1b[1mfile.c:2:4:\x1b[m \x1b[31merror: \x1b[mundeclared name\n'
        for data in [b'a\n' * 10000, b'bad\xff\xe2\x80\r\ntruncated\x00\n', b'x' * 40000,
                     b'x' * 65526 + b'\n' + error + b'note\r\n' * 12, error * 12,
                     b'a\n' * 12 + error, b'x' * 4200 + b'\n' + error,
                     b'a.c:8: error: \x1b[2J\nr.rs:1:4: error[E0425]: name\n' + b'progress\n' * 40,
                     b'file.ts(3,2): error TS2304: ' + '失'.encode() * 320 + b'\n' * 12,
                     b'main.go:3:13: undefined: noStart\n' + b'note\n' * 10,
                     b'cli.go:\x1b[34m2:6\x1b[0m: invalid operation\n' + b'note\n' * 10,
                     b'src/test.py:7: AssertionError\n' + b'next\n' * 10,
                     b'test.py:13: pkg.CustomException\n' + b'next\n' * 10,
                     b'warning: unused\n --> first.rs:7:9\nerror: invalid\n\n --> old.rs:1:2\n' + error + b'\n' * 10,
                     b'x' * 65499 + b'\n\x1b[1merror[E0308]\x1b[m: mismatch\r\n  --> src/a b.rs:1:2\r\n' + b'\n' * 10,
                     b'progress\n' * 10 + b'error: invalid syntax\n --> src/main.rs:1:2\n',
                     b'error: invalid syntax\n --> src/main.rs:1:2\n' + b'note\n' * 6,
                     'a\rb\r\nc\vd\fe\u0085f\u2028g\u2029h\x1ci\x1dj\x1e'.encode(),
                     b'\xff' * 4500]:
            with self.subTest(length=len(data)):
                (self.root / 'data').write_bytes(data)
                args = [sys.executable, '-c', child]
                native = self.invoke(*args, status=19)
                (self.root / 'ran').unlink()
                portable = subprocess.run([sys.executable, '-BS', ROOT / 'cops.py', '53', *args],
                                          env=self.env, cwd=self.root, capture_output=True, timeout=20)
                (self.root / 'ran').unlink()
                self.assertEqual(portable.returncode, 19, portable.stderr)
                preview, path = native.stdout.rstrip(b'\n').rsplit(b'\n', 1)
                self.assertEqual(preview, portable.stdout.rstrip(b'\n').rsplit(b'\n', 1)[0])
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
        for options, code in [([], 7), (['-kn1'], 0)]:
            with self.subTest(options=options):
                script = 'echo 1 >> ran; echo broken; exit "$1"'
                result = self.invoke(*options, '/bin/sh', '-c', script, 'check', str(code), status=2)
                self.assertEqual((self.root / 'ran').read_text(), '1\n')
                (self.root / 'ran').unlink()
                self.assertEqual(result.stdout, b'exit 7\nbroken\n' if code else b'')
                self.assertIn(b'cannot save check output', result.stderr)
