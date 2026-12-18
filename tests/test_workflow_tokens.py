import shutil
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'benchmarks'))
import workflow_tokens as bench
import behavior_context


class Words:
    """Stand-in to test separate encoding boundaries without tiktoken."""

    @staticmethod
    def encode_ordinary(text):
        return text.split()


class WorkflowTokensTest(unittest.TestCase):
    def test_edit_windows_require_original_positions_and_actual_source_lines(self):
        # A header newline used to stand in for missing blank line 168.
        excerpt = {'partial': 'selected lines', 'text': 'L169-171\nfirst\nL1-1\nlast\n\nL174-175\n\nend'}
        blocks = list(behavior_context.source_blocks(excerpt))
        self.assertEqual(blocks, [(169, ['first', 'L1-1', 'last']), (174, ['', 'end'])])
        excerpt['text'] = excerpt['text'].replace('last\n\nL174', 'last\nL174')
        self.assertEqual(list(behavior_context.source_blocks(excerpt)), blocks)
        self.assertFalse(behavior_context.contains(blocks, 168, ['', 'first']))
        self.assertFalse(behavior_context.contains(blocks, 14, ['first', 'L1-1']))
        self.assertTrue(behavior_context.contains(blocks, 170, ['L1-1', 'last']))
        self.assertTrue(behavior_context.contains(blocks, 174, ['', 'end']))
        self.assertEqual(list(behavior_context.source_blocks({'text': 'A\r\nB\r\n'})), [(1, ['A', 'B'])])
        self.assertEqual(list(behavior_context.source_blocks({'partial': 'Python outline', 'text': 'L1-1\nA'})), [])

    @unittest.skipUnless(all(shutil.which(cmd) for cmd in ("git", "rg", "jq")), "need Git, ripgrep and jq")
    def test_pairs_and_recovery(self):
        report = bench.benchmark({'words': Words()})
        cases = report['workflows']
        self.assertEqual(set(cases), {'source', 'review', 'triage'})
        for case in cases.values():
            self.assertEqual(case['ordinary']['answer'], case['cops']['answer'])
        self.assertEqual(cases['review']['cops']['answer']['timeout'], 45)
        self.assertEqual(cases['triage']['ordinary']['answer']['job'], 'J21')
        for arm in ('ordinary', 'cops'):
            attempts = cases['triage'][arm]['steps']
            self.assertEqual([step['status'] for step in attempts], [0, 1, 0])
            self.assertIn('current.json', attempts[1]['command'])
            self.assertIn('archive.json', attempts[2]['command'])
            total = 0
            for case in cases.values():
                steps = case[arm]['steps']
                self.assertGreaterEqual(len(steps), 2)
                count = sum(len(step[field].split()) for step in steps
                            for field in ('command', 'stdout', 'stderr'))
                self.assertEqual(case[arm]['cost']['words']['total'], count)
                total += count
            self.assertEqual(report['totals'][arm]['words']['total'], total)

    def test_failed_command_charges_both_streams(self):
        steps = [dict(command='lookup x', status=1, stdout='partial', stderr='missing x\n'),
                 dict(command='retry', status=0, stdout='found', stderr='')]
        cost = bench.measure(steps, {'words': Words()})
        self.assertEqual(cost['words'], dict(command=3, stdout=2, stderr=2, total=7))
        self.assertEqual(cost['utf8_bytes']['stderr'], 10)

    def test_matching_wrong_answers_fail(self):
        with patch.object(bench, 'execute', return_value=({'attempts': 99}, [])):
            with self.assertRaisesRegex(ValueError, 'source ordinary'):
                bench.benchmark({})

    def test_without_tiktoken(self):
        with patch.dict(sys.modules, {'tiktoken': None}):
            self.assertEqual(bench.tokenizers(), {})


if __name__ == '__main__':
    unittest.main()
