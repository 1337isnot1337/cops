import concurrent.futures
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
READER = ROOT / 'build/cops-read'


@unittest.skipUnless(sys.platform.startswith('linux'), 'build/cops-read requires Linux')
class SourceBatches(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        subprocess.run(['make', '-s', 'build/cops-read'], cwd=ROOT, check=True)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.state = self.root / 'state'
        self.state.mkdir(mode=0o700)
        self.data = [f'{i} this is a substantial source line to be returned verbatim\n'.encode()
                     for i in range(18)]
        (self.root / 'a').write_bytes(b''.join(self.data))
        (self.root / 'b').write_bytes(b''.join(reversed(self.data)))

    def read(self, *args, check=True):
        return subprocess.run([READER, *map(str, args)], cwd=self.root,
                              env=dict(os.environ, COPS_READ_SESSION=str(self.state)),
                              capture_output=True, check=check)

    def test_mixed_ranges_and_recoveries(self):
        expected = b''.join(self.data[4:10] + self.data[::-1][:5])
        self.assertEqual(self.read('a', 5, 10, 'b', 1, 5).stdout, expected)
        repeated = self.read('a', 5, 10, 'b', 1, 5)
        self.assertEqual(repeated.stdout, b'@1\n@2\n')
        self.assertEqual(repeated.stderr, b'')
        recovered = self.read('@1', '@2')
        self.assertEqual(recovered.stdout, expected)
        self.assertEqual(recovered.stderr, b'')

    def test_open_ranges_and_ambiguous_names(self):
        (self.root / '2026').write_bytes(b'number\n')
        (self.root / '@4').write_bytes(b'handle\n')
        result = self.read('a', 18, '--', '2026', '--', '@4')
        self.assertEqual(result.stdout, self.data[-1] + b'number\nhandle\n')
        self.assertEqual(result.stderr, b'')

    def test_same_file_spans_and_recovery(self):
        wanted = b''.join(self.data[:5] + self.data[8:14] + self.data[::-1][:3])
        args = ('a', '1-5', '9-14', 'b', 1, 3)
        self.assertEqual(self.read(*args).stdout, wanted)
        repeat = self.read(*args)
        self.assertEqual(repeat.stdout, b'@1\n@2\n@3\n')
        self.assertEqual(repeat.stderr, b'')
        self.assertEqual(self.read('@1', '@2', '@3').stdout, wanted)
        (self.root / '2-4').write_bytes(b'literal')
        self.assertEqual(self.read('a', '25-30', '--', '2-4').stdout, b'literal')

    def test_late_slices_and_out_of_order_recovery(self):
        lines = [f'{i}: this is source text large enough to refer to in a later call\r\n'.encode()
                 for i in range(10000)]
        lines[-1] = lines[-1].rstrip()
        full = b''.join(lines)
        (self.root / 'a').write_bytes(full)
        self.assertEqual(self.read('a').stdout, full)
        ranges = ('320-329', '5080-5090', '9990-11000')
        repeat = self.read('a', *ranges)
        self.assertEqual(repeat.stdout, b'@1:320-329\n@1:5080-5090\n@1:9990-10000\n')
        self.assertEqual(repeat.stderr, b'')
        (self.root / 'a').unlink()
        recovered = self.read('@1:9990-10000', '@1:320-329', '@1:5080-5090', '@1')
        self.assertEqual(recovered.stdout, b''.join(lines[9989:] + lines[319:329] + lines[5079:5090]) + full)

    def test_shift_scan_budget_is_shared_by_disjoint_ranges(self):
        lines = [f'value_{i} = compute(source, flags, mode, retries=3, on_error=report)\n'.encode()
                 for i in range(12000)]
        full = b''.join(lines)
        path = self.root / 'a'
        path.write_bytes(full)
        self.assertEqual(self.read('a').stdout, full)
        path.write_bytes(b'# moved\n' + full)
        # The old record fits twice in the 2 MiB search budget. The third
        # slice must still return the requested bytes without a third scan.
        shown = self.read('a', '2-2', '4-4', '6-6')
        self.assertEqual(shown.stdout, b'@1:1-1\n@1:3-3\n' + lines[4])
        self.assertEqual(self.read('@1:1-1', '@1:3-3').stdout, lines[0] + lines[2])

    def test_concurrent_batches_and_history_limit(self):
        lines = self.data * 30
        (self.root / 'a').write_bytes(b''.join(lines))
        ranges = [f'{i}-{i}' for i in range(1, 513)]
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            first = list(pool.map(lambda _: self.read('a', *ranges[:32]).stdout, range(6)))
        self.assertEqual(first.count(b''.join(lines[:32])), 1)
        self.assertEqual(first.count(b''.join(f'@{i}\n'.encode() for i in range(1, 33))), 5)
        more = self.read('a', *ranges[32:], '513-540')
        self.assertEqual(more.stdout, b''.join(lines[32:]))
        self.assertEqual(self.read('@1', '@512').stdout, lines[0] + lines[511])
        self.assertNotEqual(self.read('@513', check=False).returncode, 0)

    def test_no_repeated_raw_warning_for_empty_ranges(self):
        (self.root / 'a').write_bytes(b'line\n@1')
        result = self.read('a', '1-2', '3-4', '5-6', '8-8')
        self.assertEqual(result.stdout, b'line\n@1')
        self.assertEqual(result.stderr, b'cops-read: raw bytes [0,7)\n')

    def test_streamed_spans_across_buffers(self):
        lines = [b'x' * 40000 + b'\n', b'\0\n', b'k' * 70000 + b'\n', b'end']
        for enabled in (False, True):
            env = dict(os.environ)
            env.pop('COPS_READ_SESSION', None)
            if enabled:
                env['COPS_READ_SESSION'] = str(self.state)
            got = subprocess.run([READER, '/dev/stdin', '1-1', '3-8'], input=b''.join(lines),
                                 env=env, capture_output=True, check=True, timeout=5)
            self.assertEqual(got.stdout, lines[0] + lines[2] + lines[3])

    def test_bounded_pipe_can_finish_while_writer_is_open(self):
        with subprocess.Popen([READER, '/dev/stdin', '1-1', '3-3'],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as p:
            try:
                p.stdin.write(b'one\ntwo\nthree\n')
                p.stdin.flush()
                self.assertEqual(p.wait(timeout=3), 0)
                self.assertEqual(p.stdout.read(), b'one\nthree\n')
            finally:
                p.kill()

    def test_invalid_spans_fail_before_reading(self):
        for bad in ('1-0', '2-1', '9-18446744073709551616', '9-11x', '9--10'):
            invalid = self.read('b', 'a', '1-2', bad, check=False)
            self.assertEqual((invalid.returncode, invalid.stdout), (2, b''))
        for spans in [('5-8', '2-3'), ('1-3', '3-7')]:
            invalid = self.read('a', *spans, check=False)
            self.assertEqual((invalid.returncode, invalid.stdout), (2, b''))

    def test_failure_order_and_syntax(self):
        failure = self.read('a', 1, 1, 'missing', 'b', check=False)
        self.assertEqual(failure.stdout, self.data[0])
        self.assertEqual(failure.returncode, 1)
        self.assertIn(b'missing', failure.stderr)
        for args in [('a', '--'), ('a', 'b', 0), ('a', 1, 2, 'b', 9, 7)]:
            invalid = self.read(*args, check=False)
            self.assertEqual(invalid.returncode, 2)
            self.assertEqual(invalid.stdout, b'')

    def test_literal_or_unterminated_source_next_to_a_real_handle(self):
        for name, data in [('literal', b'@1\n'), ('left', b'@'), ('right', b'1\n')]:
            (self.root / name).write_bytes(data)
        self.read('a')
        for pieces in [('literal',), ('left', 'right')]:
            r = self.read(*pieces, 'a')
            self.assertEqual(r.stdout, b'@1\n@1\n')
            spans = re.findall(rb'raw bytes \[(\d+),(\d+)\)', r.stderr)
            self.assertIn((b'0', b'3'), spans)
            self.assertEqual(self.read('@1').stdout, b''.join(self.data))

    def test_binary_before_reference(self):
        (self.root / 'opaque').write_bytes(b'\x00\n@3\n')
        self.read('a')
        r = self.read('opaque', 'a')
        self.assertEqual(r.stdout, b'\x00\n@3\n@1\n')
        self.assertIn(b'raw bytes [0,5)', r.stderr)


if __name__ == '__main__':
    unittest.main()
