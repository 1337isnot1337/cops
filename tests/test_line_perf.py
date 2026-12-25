"""Previews count skipped rows in blocks and keep the exact edges."""
import gzip
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


BINARY = Path(__file__).resolve().parents[1] / 'build/cops'
BLOCK = 65536
EDGES = [(3, 3), (0, 1), (1, 0), (0, 0), (0, 32), (31, 1)]


def preview(data, head, tail):
    rows = data.split(b'\n')
    if not rows[-1]:
        rows.pop()
    gap = len(rows) - head - tail
    if gap > 0:
        rows[head:len(rows) - tail] = [b'... %d more' % gap]
    return b''.join((row if len(row) <= 160 else row[:160] + '…'.encode()) + b'\n' for row in rows)


@unittest.skipUnless(BINARY.is_file(), 'build the native CLI with make')
class LinePerfTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='cops lines ')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.ids = subprocess.check_output([BINARY, '--native-ids']).split()
        # An empty PATH keeps a deferred read from passing through Python.
        self.env = dict(os.environ, PATH=str(self.root), XDG_STATE_HOME=str(self.root / 'state'))

    def run_native(self, *args, data=b''):
        result = subprocess.run([BINARY, *args], cwd=self.root, env=self.env, input=data,
                                capture_output=True, timeout=20)
        self.assertEqual((result.returncode, result.stderr), (0, b''))
        return result.stdout

    def inputs(self):
        rows = b''.join(b'row %d\n' % i for i in range(30000))
        yield 'short rows', rows
        yield 'no final newline', rows + b'partial'
        yield 'CRLF', rows.replace(b'\n', b'\r\n') + b'partial\r'
        yield 'blank rows', b'\n' * (2 * BLOCK + 1)
        # About 21 rows per block, so the longest heads and tails span blocks.
        yield 'long rows', b''.join(b'%d' % i + b'.' * 3000 + b'\n' for i in range(100))
        # A row ends just before, at or after the block boundary.
        for shift in range(-2, 3):
            start = b'a\nb\nc\n' + b'mid\n' * ((BLOCK - 106) // 4)
            start += b'k' * (BLOCK + shift - len(start) - 1)
            for end in (b'\n', b'\nx', b'\nx\ny\nz\n', b'\n' + b'end\n' * 2000):
                yield f'boundary {shift} {end[:7]}', start + end
        # The next block skips the end of a row that this one started.
        yield 'split row', b'q\n' * (BLOCK // 2 - 50) + b'split' * 30 + b'\n' + b'r\n' * 40000 + b's'

    def test_skipped_rows_leave_exact_counts_and_edges(self):
        for name, data in self.inputs():
            (self.root / 'log').write_bytes(data)
            sources = [('log',), ()]
            if b'53' in self.ids:
                (self.root / 'log.gz').write_bytes(gzip.compress(data, 1))
                sources.append(('log.gz',))
            for head, tail in EDGES:
                expected = preview(data, head, tail)
                for source in sources:
                    with self.subTest(name=name, head=head, tail=tail, source=source):
                        self.assertEqual(self.run_native('119', f'-n{head}', f'-t{tail}', *source,
                                                         data=b'' if source else data), expected)

    def test_checked_command_preview_counts_the_same_rows(self):
        if b'53' not in self.ids:
            self.skipTest('native verification requires zlib')
        data = b''.join(b'row %d\n' % i for i in range(30000)) + b'partial'
        (self.root / 'log').write_bytes(data)
        output, path, _ = self.run_native('53', '-p', '/bin/cat', 'log').rsplit(b'\n', 2)
        self.assertEqual(output + b'\n', b'ok\n' + preview(data, 3, 3))
        self.assertEqual(gzip.decompress(Path(os.fsdecode(path)).read_bytes()), data)


if __name__ == '__main__':
    unittest.main()
