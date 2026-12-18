"""Validate benchmark receipts without running an agent or fetching Git history."""
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from benchmarks import report_handoffs as report


class HandoffReportTests(unittest.TestCase):
    def test_retries_need_a_complete_turn_in_each_attempt(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        usage = dict(input_tokens=52, cached_input_tokens=40, output_tokens=7)
        for name in ('first', 'second'):
            folder = root / name
            folder.mkdir()
            events = [dict(type='turn.started'), dict(type='turn.completed', usage=usage)]
            (folder / 'stdout.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in events))
        self.assertEqual(list(report.attempts(root)), [usage, usage])
        (root / 'second/stdout.jsonl').write_text('{"type":"turn.started"}\n')
        with self.assertRaisesRegex(ValueError, 'complete turn'):
            list(report.attempts(root))

    def test_rejects_mismatched_source_even_with_valid_shas(self):
        digest = sha256(b'original').hexdigest()
        plan = dict(primer='original', primer_sha256=digest,
                    source_sha256=dict(runner=digest, tasks=digest, adapter=digest))
        with patch.object(report.subprocess, 'check_output', return_value=b'original'):
            report.verify_sources('prepared', 'a' * 40, plan)
            plan['source_sha256']['adapter'] = sha256(b'changed').hexdigest()
            with self.assertRaisesRegex(ValueError, 'recorded plan'):
                report.verify_sources('prepared', 'a' * 40, plan)

    def test_published_studies_include_failures_and_cache_hits_once(self):
        root = Path(__file__).resolve().parents[1] / 'benchmarks/results'
        studies = {}
        for table in ('lookup-trials', 'maintenance-trials', 'click-handoffs'):
            studies.update(json.loads((root / (table + '.json')).read_bytes()))
        self.assertEqual(set(studies), set(report.RUNS))
        for name, study in studies.items():
            for arm in report.ARMS:
                rows = [r for r in study['rows'] if r['arm'] == arm]
                pairs = {'optional': 6, 'prepared': 6, 'click': 2}.get(name, 4)
                self.assertEqual(sorted(r['pair'] for r in rows), list(range(1, pairs + 1)))
                totals = study['totals'][arm]
                for field in ('attempts', 'correct', 'input_tokens', 'cached_input_tokens',
                              'output_tokens', 'tool_calls', 'total_tokens'):
                    self.assertEqual(totals[field], sum(r[field] for r in rows))
                self.assertEqual(totals['total_tokens'], totals['input_tokens'] + totals['output_tokens'])
                self.assertEqual(totals['uncached_plus_output'], totals['total_tokens'] - totals['cached_input_tokens'])
