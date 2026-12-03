import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
READER = ROOT / 'build/cops-read'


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
