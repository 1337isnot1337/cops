"""File, pipe and gzip previews select the same physical lines."""
import gzip
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tests.portable_cli import run_cli


ROOT = Path(__file__).resolve().parents[1]


class PeekTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def invoke(self, *args, data=None, status=0):
        if data is not None:
            p = subprocess.run([sys.executable, '-BS', ROOT / 'cops.py', *args],
                               cwd=self.root, capture_output=True, input=data,
                               env={**os.environ, 'PYTHONUTF8': '1'}, timeout=15)
        else:
            p = run_cli(self.root, *args)
        self.assertEqual(p.returncode, status, p.stderr)
        if status:
            self.assertEqual(p.stdout, b'')
            self.assertNotIn(b'Traceback', p.stderr)
        return p.stdout.decode()

    def test_empty_single_and_overlapping_inputs(self):
        self.assertEqual(self.invoke('119', data=b''), '')
        self.assertEqual(self.invoke('119', data=b'\n'), '\n')
        (self.root / 'one').write_bytes(b'a\nb\nc\nd')
        (self.root / 'two').write_bytes(b'e\r\n')
        self.assertEqual(self.invoke('peek', 'one', 'two'), 'one\na\nb\nc\nd\ntwo\ne\r\n')
        self.assertEqual(self.invoke('119', '-n0', '-t2', 'one'), '... 2 more\nc\nd\n')
        self.assertEqual(self.invoke('119', '-n1', '-t0', 'one'), 'a\n... 3 more\n')

    def test_stream_gzip_and_regular_file_omit_the_same_lines(self):
        body = ('🍊😀x\n\n' + 'mid\n' * 40000 + 'end\nlast').encode()
        (self.root / 'log').write_bytes(body)
        (self.root / 'log.gz').write_bytes(gzip.compress(body))
        for source in ([], ['log'], ['log.gz']):
            with self.subTest(source=source):
                data = None if source else body
                args = ['-n2', '-t2', '-W2', *source]
                self.assertEqual(self.invoke('119', *args, data=data), '🍊😀…\n\n... 40000 more\nen…\nla…\n')
                row, = json.loads(self.invoke('619', *args, data=data))['files']
                self.assertEqual(row, dict(path=source[0] if source else '-', total=40004,
                                           omitted=40000, head=['🍊😀x', ''], tail=['end', 'last']))

    def test_oversize_record_keeps_line_boundary_and_saves_the_full_selection(self):
        value = b'x' * 300000
        body = value + b'\nend\n'
        (self.root / 'log').write_bytes(body)
        for source in ([], ['log']):
            self.assertEqual(self.invoke('119', '-W4', *source, data=body if not source else None), 'xxxx…\nend\n')
        self.invoke('119', '-W4', 'log', '--save-gz', 'result.gz')
        row, = json.loads(gzip.decompress((self.root / 'result.gz').read_bytes()))['files']
        self.assertEqual(row['head'], [value.decode(), 'end'])
        self.assertEqual(row['tail'], [])

    def test_stream_boundaries_match_physical_lines(self):
        self.enterContext(patch.object(sys, 'path', [str(ROOT), str(ROOT / 'src'), *sys.path]))
        from cops_reads import clip_line, peek_file

        block = 65536
        bodies = [
            b'x' * (block - 1) + b'\n\nabc\r\n',
            b'x' * block + b'\nlast',
            b'mid\n' * (block // 4 - 1) + b'\nxy' + '🍊'.encode() + b'\n\nend',
            b'first\n' + b'y' * (4 * block) + b'\nabc\r\n\n' + b'z' * block,
        ]
        for index, body in enumerate(bodies):
            lines = [row.removesuffix(b'\n').decode() for row in BytesIO(body)]
            for head, tail in ((0, 0), (1, 0), (0, 4), (2, 3)):
                rest = lines[head:]
                selected = rest[-tail:] if tail else []
                for full in (False, True):
                    with self.subTest(body=index, head=head, tail=tail, full=full):
                        args = SimpleNamespace(head=head, tail=tail, width=3, json=full)
                        result = peek_file(args, None, BytesIO(body))
                        self.assertEqual(result['total'], len(lines))
                        self.assertEqual(result['omitted'], len(rest) - len(selected))
                        for key, expected in (('head', lines[:head]), ('tail', selected)):
                            actual = result[key]
                            if not full:
                                actual = [clip_line(row, args.width) for row in actual]
                                expected = [clip_line(row, args.width) for row in expected]
                            self.assertEqual(actual, expected)

    def test_errors_do_not_replace_an_earlier_save_or_input(self):
        (self.root / 'good').write_bytes(b'safe\n')
        (self.root / 'bad.gz').write_bytes(gzip.compress(b'a\n' * 2000)[:-2])
        self.invoke('119', 'good', 'bad.gz', '--save', 'receipt', status=2)
        self.assertFalse((self.root / 'receipt').exists())
        self.invoke('119', 'good', '--save', 'good', status=2)
        self.assertEqual((self.root / 'good').read_bytes(), b'safe\n')
