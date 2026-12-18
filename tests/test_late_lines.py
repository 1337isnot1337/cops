"""Late positive line ranges on binary logs."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import cops


class LateLines(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(directory) / 'log'

    def invoke(self, *args, status=0):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cops.main(list(map(str, args)))
        self.assertEqual(code, status, err.getvalue())
        if not status:
            self.assertEqual(err.getvalue(), '')
        return out.getvalue(), err.getvalue()

    def test_lf_boundaries_and_partial_last_line(self):
        for offset in (-1, 0, 1):
            with self.subTest(offset=offset):
                n = 262144 + offset
                self.path.write_bytes(b'\n' * n + b'\xff\x00\r\n\nlast')
                out, _ = self.invoke('11', self.path, n + 1, n + 5, '-n')
                self.assertEqual(out, f'{n+1}\t\\udcff\x00\r\n{n+2}\t\n{n+3}\tlast\n')
                self.assertEqual(self.invoke('11', self.path, n * 2)[0], '')

    def test_whole_file_preserves_bytes_at_preview_and_read_boundaries(self):
        with patch.dict(os.environ, XDG_STATE_HOME=str(self.path.parent)):
            for size in (0, 5999, 6000, 65535, 65536, 131073):
                for end in (b'', b'\n', b'\r\n\n', b'\xf0\x9f\x8e\x89\xff\r\n'):
                    data = b'a' * size + end
                    self.path.write_bytes(data)
                    text = data.removesuffix(b'\n').decode('utf-8', 'surrogateescape')
                    expected = text.encode('utf-8', 'backslashreplace')
                    out, _ = self.invoke('11', self.path)
                    if 'Full text: ' in out:
                        self.assertGreaterEqual(len(expected.decode()), 6000)
                        self.assertEqual(Path(out.split('Full text: ')[-1].strip()).read_bytes(), expected)
                        self.assertIn(f'{len(expected.decode())} characters', out)
                    else:
                        self.assertEqual(out.encode(), expected + (b'\n' if data else b''))

    def test_fold_overlaps_gaps_and_resume(self):
        self.path.write_bytes(b'same\n' * 200000 + b'end')
        out, _ = self.invoke('24', self.path, '200000-', '100002-100004', '100001-100003',
                             '1', '-n', 3, '--json')
        result = json.loads(out)
        self.assertEqual(result['runs'], [[1, 1, 'same'], [100001, 100004, 'same'],
                                          [200000, 200000, 'same']])
        self.assertEqual(result['next'], 200001)

    def test_large_plain_tail_streams_the_selected_bytes(self):
        class Log(io.BufferedReader):
            def readline(self, size=-1):
                raise AssertionError('tail materialized a whole line')

        with patch.dict(os.environ, XDG_STATE_HOME=str(self.path.parent)):
            for end in (b'', b'\n', b'\r\n\n'):
                tail = b'x' * 65535 + '🎉'.encode() + b'\xff' + end
                self.path.write_bytes(b'unrequested\n' + tail)
                count = 2 if end.endswith(b'\n\n') else 1
                with Log(self.path.open('rb', buffering=0)) as stream, patch.object(Path, 'open', return_value=stream):
                    out, _ = self.invoke('11', f'-t{count}', self.path)
                text = tail.removesuffix(b'\n').decode('utf-8', 'surrogateescape')
                expected = text.encode('utf-8', 'backslashreplace')
                self.assertIn(f'{len(expected.decode())} characters', out)
                self.assertEqual(Path(out.rsplit('Full text: ', 1)[1].strip()).read_bytes(), expected)

    def test_plain_tail_filters_when_seek_was_unavailable(self):
        self.path.write_bytes(b'first\nlast')
        self.assertEqual(self.invoke('11', '-t1', self.path)[0], 'last\n')
        self.path.write_bytes(b'first\n' * 20000 + b'last')
        for mode in ('nonseekable', 'short read'):
            with self.subTest(mode=mode), self.path.open('rb') as stream:
                if mode == 'nonseekable':
                    stream.seekable = lambda: False
                else:
                    stream.read = lambda size: b''
                with patch.object(Path, 'open', return_value=stream):
                    self.assertEqual(self.invoke('11', '-t1', self.path)[0], 'last\n')

    def test_append_after_seek_still_returns_only_the_tail(self):
        self.path.write_bytes(b'old\n' + b'x' * 131072 + b'\n')
        with self.path.open('rb') as stream, patch.dict(os.environ, XDG_STATE_HOME=str(self.path.parent)):
            seek = stream.seek

            def append_at_start(offset, whence=0):
                if offset == 4:
                    stream.seek = seek
                    with open(self.path, 'ab') as writer:
                        writer.write(b'new\n')
                return seek(offset, whence)

            stream.seek = append_at_start
            with patch.object(Path, 'open', return_value=stream):
                self.assertEqual(self.invoke('11', '-t1', self.path)[0], 'new\n')
            self.assertFalse(list((self.path.parent / 'cops/output').glob('*.txt')))

    def test_window_context_and_eof_in_second_gap(self):
        for ending in (b'', b'\n'):
            with self.subTest(ending=ending):
                self.path.write_bytes(b'x\n' * 100000 + b'a\r\n\xff\nc\n' + b'\x00' * 300000 + ending)
                out, err = self.invoke('114', '-C1', f'{self.path}:100002,200000', '--json', status=2)
                result = json.loads(out)
                self.assertTrue(result['partial'])
                self.assertIn('100004 lines (requested 200000)', err)
                self.assertEqual(result['blocks'], [dict(path=str(self.path), first=100001,
                                                        last=100003, lines=['a\r', '\udcff', 'c'])])

    def test_block_reads_and_nonseekable_fallback(self):
        class Log(io.BytesIO):
            block_bytes = 0

            def read(self, size=-1):
                data = super().read(size)
                self.block_bytes += len(data)
                return data

        prefix = b'x\n' * 500000
        for args in [('11', self.path, 500001), ('24', self.path, '500001'),
                     ('114', '-b', f'{self.path}:500001')]:
            for seekable in (True, False):
                with self.subTest(command=args[0], seekable=seekable):
                    stream = Log(prefix + b'hit\n' + prefix)
                    stream.seekable = lambda: seekable
                    with patch.object(Path, 'open', return_value=stream):
                        out, _ = self.invoke(*args)
                    self.assertEqual(out, '500001\thit\n' if args[0] == '24' else 'hit\n')
                    if seekable:
                        self.assertGreater(stream.block_bytes, len(prefix) // 2)
                        self.assertLess(stream.block_bytes, len(prefix) * 1.5)
                    else:
                        self.assertEqual(stream.block_bytes, 0)

    def test_short_gaps_do_not_materialize_long_lines(self):
        class Log(io.BufferedReader):
            def readline(self, size=-1):
                line = super().readline(size)
                if len(line) > 65536:
                    raise AssertionError('materialized skipped line')
                return line

        data = b'first\n' + b'x' * 300000 + b'\r\nlast\xff'
        for args, expected in [
            (('11', self.path, 3), 'last\\udcff\n'),
            (('114', '-p1', f'{self.path}:1-3'), '@@1-1\nfirst\n... 2-2\n@@3-3\nlast\\udcff\n'),
        ]:
            with self.subTest(command=args[0]), patch.object(Path, 'open', return_value=Log(io.BytesIO(data))):
                self.assertEqual(self.invoke(*args)[0], expected)

    def test_short_gap_read_limit_and_unterminated_eof(self):
        for length in (65535, 65536, 65537):
            self.path.write_bytes(b'x' * length + b'\nlast\n' + b'y' * 131072)
            self.assertEqual(self.invoke('11', self.path, 2)[0], 'last\n')
            out, _ = self.invoke('519', '-C0', f'{self.path}:5', status=1)
            self.assertEqual(json.loads(out)['line_count'], 3)
