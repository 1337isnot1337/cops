"""Receipts for checks run without a shell."""
import gzip
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class VerifyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='cops verify ')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def invoke(self, *args, status=0, native=False):
        cli = [ROOT / 'build/cops'] if native else [sys.executable, '-BS', ROOT / 'cops.py']
        child = subprocess.run([*cli, *args], cwd=self.root,
                               env=dict(os.environ, XDG_STATE_HOME=str(self.root)),
                               input=b'no input for the child\n', capture_output=True, timeout=20)
        self.assertEqual(child.returncode, status, child.stderr)
        return child

    def test_exit_only_keeps_args_and_discards_success_log(self):
        script = ('import sys; assert not sys.stdin.read(); '
                  'assert sys.argv[1:]==["--json", "-k", "a b", ";", "--s"]; print("noise" * 40000)')
        for native in (True, False) if (ROOT / 'build/cops').is_file() else (False,):
            result = self.invoke('53', sys.executable, '-c', script, '--json', '-k', 'a b', ';', '--s', native=native)
            self.assertEqual(result.stdout, b'ok\n')
            self.assertEqual(result.stderr, b'')
            self.assertFalse(list(self.root.rglob('verify-*')))

    def test_failure_retains_full_merged_bytes_and_only_runs_once(self):
        script = ("import os; open('ran','x').close(); os.write(1, b'a\\n'*50000); "
                  "os.write(2, b'bad\\xff\\r\\nmissing\\x00'); raise SystemExit(7)")
        child = self.invoke('553', '-n2', '--', sys.executable, '-c', script, status=7)
        receipt = json.loads(child.stdout)
        self.assertEqual(receipt['exit_code'], 7)
        self.assertEqual(receipt['tail'], ['bad\ufffd', 'missing\x00'])
        self.assertTrue(receipt['truncated'])
        log = Path(receipt['log'])
        exact = b'a\n' * 50000 + b'bad\xff\r\nmissing\x00'
        self.assertEqual(receipt['bytes'], len(exact))
        self.assertEqual(gzip.decompress(log.read_bytes()), exact)
        if os.name != 'nt':
            self.assertEqual(log.stat().st_mode & 0o077, 0)

    def test_peek_saves_skipped_rows_without_rerunning(self):
        script = ("import os; open('ran','x').close(); os.write(1, b'a\\r\\nb\\nc\\n' + "
                  "b'gap\\n' * 90000); os.write(2, b'x\\ny\\nz')")
        child = self.invoke('53', '-p', sys.executable, '-c', script)
        lines = child.stdout.decode().splitlines()
        self.assertEqual(lines[:-1], ['ok', 'a', 'b', 'c', '... 90000 more', 'x', 'y', 'z'])
        self.assertEqual(gzip.decompress(Path(lines[-1]).read_bytes()),
                         b'a\r\nb\nc\n' + b'gap\n' * 90000 + b'x\ny\nz')

    def test_peek_recovers_exact_omitted_range(self):
        missing = 'four\n五\nsix\n'.encode()
        data = b'a\nb\nc\n' + missing + b'x\ny\nz'
        script = f'import sys; sys.stdout.buffer.write({data!r})'
        for native in (True, False) if (ROOT / 'build/cops').is_file() else (False,):
            with self.subTest(native=native):
                child = self.invoke('53', '-p', sys.executable, '-c', script, native=native)
                *preview, log = child.stdout.decode().splitlines()
                self.assertEqual(preview, ['ok', 'a', 'b', 'c', '... 3 more', 'x', 'y', 'z'])
                self.assertIn(' ', log)
                recovered = self.invoke('114', '-b', f'{log}:4-6', native=native)
                self.assertEqual(recovered.stdout, missing)

    def test_edges_preserve_exit_and_recover_skipped_lines(self):
        script = "import os; os.write(1,b'a\\nb\\nc\\n'); os.write(2,b'd'); raise SystemExit(7)"
        child = self.invoke('53', '-e1', '--', sys.executable, '-c', script, status=7)
        *preview, log = child.stdout.decode().splitlines()
        self.assertEqual(preview, ['exit 7', 'a', '... 2 more', 'd'])
        self.assertEqual(gzip.decompress(Path(log).read_bytes()), b'a\nb\nc\nd')
        self.assertEqual(self.invoke('114', '-b', f'{log}:2-3').stdout, b'b\nc\n')

    def test_edges_merge_overlap_and_leave_child_options_literal(self):
        script = "import sys; print(*sys.argv[1:], sep='\\n')"
        child = self.invoke('553', '--edges', '2', sys.executable, '-c', script, '10', '-e1', '--peek')
        result = json.loads(child.stdout)
        self.assertEqual((result['head'], result['tail']), (['10', '-e1'], ['--peek']))
        self.assertEqual((result['omitted'], result['truncated'], result['log']), (0, False, None))

    def test_edges_require_positive_count_and_one_preview_mode(self):
        for flags in [('-e0',), ('--edges', '-1'), ('-e1', '-n2'), ('-p', '-e2')]:
            with self.subTest(flags=flags):
                self.invoke('53', *flags, sys.executable, '-c', 'pass', status=2)

    def test_peek_clips_by_character_even_without_a_gap(self):
        row = '字' * 150000
        (self.root / 'data').write_bytes(row.encode())
        script = "import os; os.write(1,open('data','rb').read())"
        result = json.loads(self.invoke('553', '--peek', sys.executable, '-c', script).stdout)
        self.assertEqual(result['head'], [row[:160] + '…'])
        self.assertEqual((result['tail'], result['omitted'], result['truncated']), ([], 0, True))
        self.assertEqual(gzip.decompress(Path(result['log']).read_bytes()), row.encode())

    def test_peek_short_output_and_failure(self):
        script = "print('one'); print('two')"
        self.assertEqual(self.invoke('53', '-p', sys.executable, '-c', script).stdout, b'ok\none\ntwo\n')
        self.assertFalse(list(self.root.rglob('verify-*')))
        script = "import os; os.write(2,b'bad\\xff\\n'); raise SystemExit(7)"
        result = json.loads(self.invoke('553', '-p', sys.executable, '-c', script, status=7).stdout)
        self.assertEqual((result['head'], result['tail'], result['exit_code']), (['bad\ufffd'], [], 7))
        self.assertEqual(gzip.decompress(Path(result['log']).read_bytes()), b'bad\xff\n')
        self.invoke('53', '-p', '-n1', sys.executable, '-c', 'pass', status=2)

    def test_peek_retains_lossy_success_without_confusing_a_real_replacement_character(self):
        for raw, shown, keep in [(b'bad\xff\n', 'bad\ufffd', True),
                                 (b'progress\r', 'progress', True),
                                 (b'good\r\n', 'good', False),
                                 ('bad\ufffd\n'.encode(), 'bad\ufffd', False)]:
            with self.subTest(raw=raw):
                script = f'import os; os.write(1, {raw!r})'
                result = json.loads(self.invoke('553', '-p', sys.executable, '-c', script).stdout)
                self.assertEqual(result['head'], [shown])
                self.assertEqual(result['truncated'], keep)
                if keep:
                    self.assertEqual(gzip.decompress(Path(result['log']).read_bytes()), raw)
                else:
                    self.assertIsNone(result['log'])

    def test_global_save_leaves_child_options_literal(self):
        child = self.invoke('--save', 'receipt', 'verify', '-n1', sys.executable, '-c',
                            'import sys; print(sys.argv[1])', '--sav')
        self.assertTrue(child.stdout.startswith(b'ok\n--sav\n'))
        self.assertEqual(json.loads((self.root / 'receipt').read_bytes())['exit_code'], 0)

    def test_success_tail_and_saved_receipt(self):
        data = os.urandom(360000) + b'\nlast'
        (self.root / 'check.bin').write_bytes(data)
        script = "import sys; sys.stdout.buffer.write(open('check.bin','rb').read())"
        child = self.invoke('verify', '-kn1', '--save-gz', 'receipt.gz', sys.executable, '-c', script)
        self.assertTrue(child.stdout.startswith(b'ok\n...\nlast\n'), child.stdout[:150])
        receipt = json.loads(gzip.decompress((self.root / 'receipt.gz').read_bytes()))
        self.assertEqual(receipt['tail'], ['last'])
        self.assertEqual(gzip.decompress(Path(receipt['log']).read_bytes()), data)

    def test_silent_failure_and_argument_errors(self):
        self.assertEqual(self.invoke('53', sys.executable, '-c', 'raise SystemExit(9)',
                                     status=9).stdout, b'exit 9\n')
        self.assertIn(b'provide a command', self.invoke('53', '--', status=2).stderr)
        self.assertNotIn(b'Traceback', self.invoke('53', 'missing-cops-check-fixture', status=2).stderr)
        self.assertNotIn(b'Traceback', self.invoke('53', '-n-2', 'missing', status=2).stderr)

    @unittest.skipIf(os.name == 'nt', 'POSIX return codes')
    def test_signal_has_shell_status(self):
        self.invoke('53', sys.executable, '-c', 'import os,signal;os.kill(os.getpid(),signal.SIGTERM)', status=143)
