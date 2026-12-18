import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

BENCH = Path(__file__).resolve().parents[1] / 'benchmarks'
sys.path.insert(0, str(BENCH))
import call_costs
import paired_attempts
import paired_usage


def model(tokens):
    def item(when, kind):
        return dict(type='item.' + when, item=dict(type=kind, id='private-' + kind,
                                                 tool='exec', command='private command'))
    return [
        dict(type='thread.started', thread_id='private'),
        dict(type='item.completed', item=dict(type='error', message='private')),
        dict(type='turn.started'), item('started', 'tool_call'), item('started', 'command_execution'),
        item('completed', 'command_execution'), item('completed', 'tool_call'),
        dict(type='turn.completed', usage=dict(input_tokens=tokens, cached_input_tokens=tokens // 2,
                                               output_tokens=2, extra='private')),
    ]


class PairedAttemptsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.shell = self.lane('shell', model(80))
        self.cops = self.lane('cops', model(20) + model(40))

    def lane(self, arm, records, code=0):
        folder = self.root / 'private-task' / arm
        folder.mkdir(parents=True, exist_ok=True)
        (folder / 'events.jsonl').write_text(''.join(json.dumps(e) + '\n' for e in records))
        (folder / 'exit.txt').write_text(str(code))
        (folder / 'ok.txt').write_text(str(int(not code)))
        return folder

    def check(self, lane, i, passed=True):
        path = lane / f'visible{i}'
        path.mkdir(exist_ok=True)
        row = dict(upstream=dict(passed=passed, exit=0 if passed else 1),
                   authored=dict(passed=True), errors=['private'])
        (path / 'checks.json').write_text(json.dumps(row))

    def test_repair_costs_and_public_report_parity(self):
        self.check(self.cops, 1, False)
        self.check(self.cops, 2)
        report = paired_attempts.report(self.root, 'neither')
        paired = paired_usage.report(self.root)['totals']
        calls = call_costs.report(self.root)
        for arm, row in report['totals'].items():
            for k in (*paired_usage.TOKENS, 'total_tokens'):
                self.assertEqual(row[k], paired[arm][k])
            for k in ('exec_tool_calls', 'shell_only', 'edit_only', 'other'):
                self.assertEqual(row[k], calls[arm][k])
        row = report['totals']['cops']
        self.assertEqual((row['model_starts'], row['retries'], row['total_tokens']), (2, 1, 64))
        self.assertEqual(row['retry_causes'], {'visible_test_failure': {'count': 1, 'total_tokens': 42}})
        self.assertEqual([a['reason'] for a in report['attempts']], ['initial', 'initial', 'visible_test_failure'])
        self.assertNotIn('private', json.dumps(report))

    def test_infer_rejection_only_in_successful_proposal_arm(self):
        self.check(self.cops, 1)
        self.assertEqual(paired_attempts.report(self.root, 'cops')['attempts'][-1]['reason'], 'rejected_patch')
        self.assertEqual(paired_attempts.report(self.root, 'neither')['attempts'][-1]['reason'], 'unknown')
        self.lane('cops', model(20) + model(40), code=2)
        data = paired_attempts.report(self.root, 'both')
        self.assertEqual(data['attempts'][-1]['reason'], 'unknown')
        self.assertEqual(data['totals']['cops']['retry_tokens'], 42)
        self.check(self.cops, 2)
        self.assertEqual(paired_attempts.report(self.root, 'both')['attempts'][-1]['reason'], 'other')

    def test_damaged_and_pending_lanes(self):
        zero = model(0)
        zero[-1]['usage']['output_tokens'] = 0
        for bad in [model(20)[1:], model(20)[:-1], model(20) * 3,
                    model(20) + [dict(type='turn.failed')], model(20) + [None], model(20) + zero]:
            self.lane('shell', bad)
            with self.assertRaises(ValueError):
                paired_attempts.report(self.root, 'neither', partial=True)
        self.lane('shell', model(20)[:-1])
        (self.shell / 'exit.txt').unlink()
        with self.assertRaises(ValueError):
            paired_attempts.report(self.root, 'neither')
        report = paired_attempts.report(self.root, 'neither', partial=True)
        self.assertFalse(report['complete'])
        self.assertEqual(report['totals']['shell']['pending_lanes'], 1)
        self.assertEqual(len(report['attempts']), 2)

    def test_uncertain_repair_and_incomplete_grade(self):
        self.check(self.cops, 1)
        (self.cops / 'visible2').mkdir()
        (self.cops / 'ok.txt').unlink()
        report = paired_attempts.report(self.root, 'both')
        self.assertEqual(report['attempts'][-1]['reason'], 'unknown')
        self.assertEqual(report['totals']['cops']['reviewed'], 0)
        (self.cops / 'ok.txt').write_text('invalid')
        with self.assertRaises(ValueError):
            paired_attempts.report(self.root, 'both')

    def test_combined_receipt_must_include_each_launch_in_order(self):
        for i, tokens in enumerate((20, 40), 1):
            (self.cops / f'model{i}.jsonl').write_text(''.join(json.dumps(e) + '\n' for e in model(tokens)))
            (self.cops / f'model{i}.exit').write_text('0')
        self.assertEqual(paired_attempts.report(self.root, 'both')['totals']['cops']['model_starts'], 2)
        self.lane('cops', model(40) + model(20))
        with self.assertRaises(ValueError):
            paired_attempts.report(self.root, 'both')
        self.lane('cops', model(40))
        with self.assertRaises(ValueError):
            paired_attempts.report(self.root, 'both')

    def test_cli_is_deterministic_and_hides_errors(self):
        def run():
            return subprocess.run([sys.executable, '-B', BENCH / 'paired_attempts.py',
                                   self.root, '--proposal-arms', 'both'], capture_output=True)
        result = run()
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, run().stdout)
        self.assertNotIn(b'private', result.stdout)
        (self.shell / 'events.jsonl').write_text('private invalid receipt')
        result = run()
        self.assertEqual(result.returncode, 2)
        self.assertNotIn(b'private', result.stderr + result.stdout)
