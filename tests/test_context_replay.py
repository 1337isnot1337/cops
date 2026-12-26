from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'benchmarks'))
from context_output_replay import emitted_blocks


class ContextReplay(unittest.TestCase):
    def test_patterns_and_directory_frames_consume_the_counted_body(self):
        for frame, raw in [
            (b'@@2\t/\na\nb\n', b'/a\n/b\n'),
            (b'@@3\ttest_command_*.py\na:2\nb\nc\n',
             b'test_command_a.py:2\ntest_command_b.py\ntest_command_c.py\n'),
            (b'@@2\tsrc/*/\n@@3:p\nfile\n', b'src/*/@@3:p\nsrc/*/file\n'),
        ]:
            self.assertEqual(list(emitted_blocks(frame)), [(raw, frame)])

    def test_unrelated_frames_end_a_numbered_context(self):
        first = '@@2±1\tp\na\nb\nc\n'.encode()
        for frame in (b'@@2:q\nu\nv\n', b'@@2\tq:\n1:u\n3:v\n', b'@@2\tq/\nu\nv\n'):
            stream = first + frame + b'@@5\nx\ny\nz\n'
            self.assertEqual([packed for _, packed in emitted_blocks(stream)], [first, frame])
