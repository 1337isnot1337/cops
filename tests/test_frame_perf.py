from pathlib import Path
import sys
import tracemalloc
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from cops_relevance import rank_sources
sys.path.pop(0)

FILLER = 'x = 1\n'


class Source(bytes):
    decodes = 0

    def decode(self, *args):
        self.decodes += 1
        return super().decode(*args)


def index(*bodies):
    """Pad the index to eight files so that rare terms carry enough weight."""
    bodies += (FILLER,) * (8 - len(bodies))
    return [(f'src/{chr(97 + i)}.py', Source(body.encode())) for i, body in enumerate(bodies)]


class RelatedRanking(unittest.TestCase):
    def test_short_task_keeps_line_offsets_and_skips_files_with_one_term(self):
        body = FILLER * 100 + 'render widget\n' * 5 + FILLER * 95
        for newline in ('\n', '\r\n', '\r'):
            sources = index(body.replace('\n', newline), 'widget\n' * 40)
            with self.subTest(newline=newline):
                self.assertEqual(rank_sources('Render widget quickly', sources),
                                 [('src/a.py', {'73-120'}, '73-120')])
                self.assertEqual([data.decodes for _, data in sources], [2] + [1] * 7)

    def test_short_task_does_not_join_terms_from_separate_windows(self):
        near = 'render\n' * 5 + FILLER * 11 + 'widget\n' * 5
        far = 'render\n' * 5 + FILLER * 35 + 'widget\n' * 5
        self.assertEqual(rank_sources('Render widget quickly', index(near)), [('src/a.py', set(), '1-21')])
        self.assertEqual(rank_sources('Render widget quickly', index(far)), [])

    def test_common_words_and_plurals_keep_their_meaning(self):
        task = 'Check tests for widgets'
        self.assertEqual(rank_sources(task, index('tests widget\n' * 5)), [('src/a.py', set(), '1-5')])
        self.assertEqual(rank_sources(task, index('test widget\n' * 5)), [])

    def test_long_task_keeps_its_window_and_drops_copies(self):
        body = FILLER * 200 + 'redaction nested records\n' * 8 + FILLER * 192
        sources = index(body, body, 'nested records\n' * 40)
        task = 'Improve redaction of nested records. ' * 4
        self.assertEqual(rank_sources(task, sources), [('src/a.py', set(), '129-208')])
        self.assertEqual([data.decodes for _, data in sources[:3]], [1, 0, 1])

    def test_words_at_a_chunk_boundary_and_invalid_files(self):
        # A split in the middle of a word must neither lose nor invent a match.
        prefix = 'é' + ' ' * 32762
        files = index(prefix + 'render widget\n' * 8, prefix + 'prerender widget\n' * 8)
        files[-1] = ('bad.py', b'render widget\xff')
        self.assertEqual(rank_sources('Render widget quickly', files), [('src/a.py', set(), '1-8')])
        self.assertEqual(rank_sources('Improve redaction of nested records. ' * 4, files), [])

    def test_ranking_does_not_hold_every_decoded_file(self):
        sources = index(*[FILLER * 87381] * 8)  # 4 MiB, the largest ranked index.
        tracemalloc.start()
        try:
            self.assertEqual(rank_sources('Render widget quickly', sources), [])
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertLess(peak, 3 * 1024 * 1024)


if __name__ == '__main__':
    unittest.main()
