from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'benchmarks'))
from context_output_replay import emitted_blocks


class ContextReplay(unittest.TestCase):
    def test_numbered_repetition_consumes_one_opaque_row(self):
        frame = b'@@3-5:=\tname\n@@2\tfile:\n'
        raw = b''.join(b'name:%d:@@2\tfile:\n' % n for n in (3, 4, 5))
        self.assertEqual(list(emitted_blocks(frame)), [(raw, frame)])

    def test_single_file_sparse_frame_has_an_empty_path(self):
        frame = b'@@6\t\n*4\tcall_with_argument(*\n3:x\n:y\n8:z\n:a\n11,13:other\n'
        raw = (b''.join(b'%d:call_with_argument(%s\n' % (n, s)
                        for n, s in zip((3, 4, 8, 9), (b'x', b'y', b'z', b'a'))) +
               b'11:other\n13:other\n')
        self.assertEqual(list(emitted_blocks(frame)), [(raw, frame)])

    def test_sparse_prefix_expires_before_the_next_match(self):
        frame = b'@@6\tfile.py:\n*4\t    self.assertEqual(*\n3:x\n:y\n8:z\n:a\n11,13:other\n'
        raw = (b''.join(b'file.py:%d:    self.assertEqual(%s\n' % (n, s)
                        for n, s in zip((3, 4, 8, 9), (b'x', b'y', b'z', b'a'))) +
               b'file.py:11:other\nfile.py:13:other\n')
        self.assertEqual(list(emitted_blocks(frame)), [(raw, frame)])

    def test_patterns_and_directory_frames_consume_the_counted_body(self):
        for frame, raw in [
            (b'@@2\t/\na\nb\n', b'/a\n/b\n'),
            (b'@@3\ttest_command_*.py\na:2\nb\nc\n',
             b'test_command_a.py:2\ntest_command_b.py\ntest_command_c.py\n'),
            (b'@@2\tsrc/*/\n@@3:p\nfile\n', b'src/*/@@3:p\nsrc/*/file\n'),
        ]:
            self.assertEqual(list(emitted_blocks(frame)), [(raw, frame)])

    def test_shared_context_uses_the_outermost_hits_for_the_bounds(self):
        first = '@@3-5,7±1\tp\n'.encode() + b'@@8,9\n' * 7
        second = b'@@15,17\n' + b'end\n' * 5
        def source(a, b, hits, body):
            return b''.join(b'p' + sep + str(n).encode() + sep + body for n in range(a, b + 1)
                            for sep in [b':' if n in hits else b'-'])

        self.assertEqual(list(emitted_blocks(first + b'--\n' + second)), [
            (source(2, 8, [3, 4, 5, 7], b'@@8,9\n'), first),
            (source(14, 18, [15, 17], b'end\n'), second),
        ])

    def test_unrelated_frames_end_a_numbered_context(self):
        first = '@@2±1\tp\na\nb\nc\n'.encode()
        for frame in (b'@@2:q\nu\nv\n', b'@@2\tq:\n1:u\n3:v\n', b'@@2\tq/\nu\nv\n'):
            stream = first + frame + b'@@5\nx\ny\nz\n'
            self.assertEqual([packed for _, packed in emitted_blocks(stream)], [first, frame])
