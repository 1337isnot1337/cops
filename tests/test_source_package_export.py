"""The aggregate export keeps interrupted attempts, whose usage is incomplete."""
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


class ExportTests(unittest.TestCase):
    def setUp(self):
        # Only the prompt token count needs tiktoken.
        encoding = SimpleNamespace(encode=str.split)
        spec = importlib.util.spec_from_file_location('source_package_export', ROOT / 'benchmarks/source_package/export.py')
        self.export = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, tiktoken=SimpleNamespace(get_encoding=lambda name: encoding)):
            spec.loader.exec_module(self.export)
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def aggregate(self, arms, rows):
        plan = dict(order=list(arms), prompts_by_arm={'1-auto': ['read the package'], '1-plain': ['read']},
                    source_reader_sha256='reader', model='model', effort='low')
        (self.root / 'plan.json').write_text(json.dumps(plan))
        digest = hashlib.sha256((self.root / 'plan.json').read_bytes()).hexdigest()
        (self.root / 'summary.json').write_text(json.dumps(dict(
            plan_sha256=digest, arms=arms, groups={}, grading_environment={})))
        for name in arms:
            private = self.root / 'submissions' / name
            private.mkdir(parents=True)
            if name in rows:
                (private / 'row.json').write_text(rows[name])
                (private / 'events.jsonl').write_text('{"method":"item/compl')
        return self.export.aggregate(self.root)['arms']

    def test_interrupted_arms_keep_their_graded_stages(self):
        # The report grades saved snapshots but leaves out usage and reader counts.
        tests = dict(unit=dict(passed=3, total=4))
        partial = dict(status='timeout', process_seconds=9.5, all_milestones_correct=False,
                       stages=[dict(stage='first', submission_sha256='abc', tests=tests)])
        unstarted = dict(status='interrupted_without_final_row', all_milestones_correct=False, stages=[])
        arms = self.aggregate({'1-auto': partial, '1-plain': unstarted},
                              {'1-auto': '{"status": "compl'})
        self.assertEqual((arms['1-auto']['status'], arms['1-auto']['process_seconds']), ('timeout', 9.5))
        self.assertIsNone(arms['1-auto']['provider_receipt'])
        self.assertIsNone(arms['1-auto']['source_reads'])
        stage, = arms['1-auto']['milestones']
        self.assertEqual((stage['stage'], stage['passed'], stage['checks'], stage['suites']), ('first', 3, 4, tests))
        self.assertIsNone(stage['source_reads'])
        self.assertIsNone(stage['provider_tokens'])
        self.assertEqual(arms['1-plain']['status'], 'interrupted_without_final_row')
        self.assertIsNone(arms['1-plain']['process_seconds'])

    def test_completed_arm_with_missing_counts_is_still_an_error(self):
        broken = dict(status='completed', all_milestones_correct=True, stages=[dict(stage='first', tests={})])
        with patch.object(self.export, 'last_usage', return_value=None), self.assertRaisesRegex(KeyError, 'seconds'):
            self.aggregate({'1-auto': broken}, {'1-auto': '{"status": "completed", "process_seconds": 1}'})


if __name__ == '__main__':
    unittest.main()
