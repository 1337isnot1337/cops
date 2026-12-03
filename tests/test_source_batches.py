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
