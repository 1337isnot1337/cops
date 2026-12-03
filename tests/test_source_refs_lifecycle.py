"""Measure written reader usage separately from recoverable text in model-visible output."""

import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(
    all(
        importlib.util.find_spec(x)
        for x in ('tree_sitter', 'tree_sitter_bash', 'tiktoken')
    ),
    'optional benchmark reporting dependencies',
)
class SourceReferenceReport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ROOT / 'benchmarks'))
        import report_source_refs

        cls.report = report_source_refs
        cls.parser = report_source_refs.Parser(
            report_source_refs.Language(report_source_refs.tree_sitter_bash.language())
        )

    @classmethod
    def tearDownClass(cls):
        sys.path.remove(str(ROOT / 'benchmarks'))

    def test_mixed_batch(self):
        script = "r src/file 1 9; rg needle .; r @1:2-8; r \"$file\"; echo 'r hidden'; false && r other; f(){ r a; }"
        c = self.report.source_routes(script, self.parser)
        self.assertEqual(
            (
                c['written_reader_calls'],
                c['written_file_reads'],
                c['dynamic_reader_arguments'],
                c['written_literal_recoveries'],
            ),
            (4, 2, 1, 1),
        )

    def test_expansion_preserves_surrounding_shell_output(self):
        # The saved bytes can lack a final LF. A marker line can be printed by
        # a later shell action, so attribute its exposure independently of adoption.
        class Bytes:
            @staticmethod
            def encode(text, disallowed_special=()):
                return text.encode()

        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            (root / 'reader-state').mkdir()
            reader = root / 'reader'
            reader.write_text(
                "#!/bin/sh\ncase $1 in @2:3-5) printf 'old';; *) exit 2;; esac\n"
            )
            reader.chmod(0o700)
            (root / 'row.json').write_text(json.dumps(dict(thread_id='t')))
            item = dict(
                type='commandExecution',
                id='a',
                command='cat cached; echo ends',
                exitCode=0,
                aggregatedOutput='begins\n@2:3-5\nends\n  11\t@2:3-5\n@88\n',
            )
            event = dict(
                method='item/completed',
                params=dict(threadId='t', turnId='one', item=item),
            )
            (root / 'events.jsonl').write_text(json.dumps(event) + '\n')
            c = self.report.observe(root, reader, self.parser, Bytes())['one']
            self.assertEqual(c['written_reader_calls'], 0)
            self.assertEqual(
                (
                    c['visible_range_markers'],
                    c['numbered_marker_lines'],
                    c['markers_without_saved_contents'],
                ),
                (1, 1, 1),
            )
            self.assertEqual(
                c['marker_item_bytes'] - c['expanded_item_bytes'],
                len('@2:3-5\n') - len('old'),
            )
            self.assertEqual(
                c['expanded_item_estimated_tokens'], c['expanded_item_bytes']
            )


if __name__ == '__main__':
    unittest.main()
