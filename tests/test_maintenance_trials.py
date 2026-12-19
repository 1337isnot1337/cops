"""Accounting and privacy checks for coding sessions, without a live model."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'benchmarks'))
from maintenance import audit, report


class MaintenanceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / 'pytest-results').mkdir()
        turns = []
        self.events = []
        for n in range(1, 6):
            turn = f'private-turn-{n}'
            delta = dict(inputTokens=100, cachedInputTokens=80, outputTokens=7)
            total = {k: v * n for k, v in delta.items()}
            receipt = dict(method='thread/tokenUsage/updated',
                           params=dict(turnId=turn, tokenUsage=dict(total=total, last=delta)))
            cmd = dict(type='commandExecution', id='private-id', command='private command',
                       aggregatedOutput='private output', exitCode=0)
            self.events.extend([receipt, receipt,
                                dict(method='item/completed', params=dict(turnId=turn, item=cmd)),
                                dict(method='turn/completed', params=dict(turn=dict(id=turn, status='completed')))])
            turns.append(dict(status='completed', turn_id=turn, seconds=1, tool_calls=1, shell_calls=1,
                              successful_shell_calls=1, dispatches=0, **delta))
        record = dict(project='dotenv', ordinal=1, policy='stock', status='completed', turns=turns, startup=0.1)
        (self.root / 'record.json').write_text(json.dumps(record))
        scores = dict(upstream=dict(status=0), acceptance=dict(status=1))
        (self.root / 'scores.json').write_text(json.dumps(scores))
        self.write_events()

    def write_events(self):
        (self.root / 'events.jsonl').write_text(''.join(json.dumps(e) + '\n' for e in self.events))

    def test_usage_deduplicates_receipts_and_keeps_failed_grades(self):
        row = audit.audit(self.root)
        self.assertNotIn('private', json.dumps(row))
        self.assertEqual((row['input'], row['cached'], row['output'], row['updates']), (500, 400, 35, 5))
        self.assertFalse(row['acceptance'])
        self.assertTrue(row['upstream'])
        stream = io.StringIO()
        with redirect_stdout(stream):
            report.replay([row], 'stock')
        replay = subprocess.run([sys.executable, ROOT / 'cops.py', '56', '-d', '-w.025,5', '-'],
                                text=True, input=stream.getvalue(), capture_output=True, check=True)
        self.assertIn('535 total 135 without cache', replay.stdout)
        self.assertIn('5 tool calls 5 commands', replay.stdout)

    def test_lost_and_inconsistent_receipts(self):
        self.events.pop()
        self.write_events()
        with self.assertRaisesRegex(ValueError, 'turn mismatch'):
            audit.audit(self.root)
        self.events[0]['params']['tokenUsage']['last']['outputTokens'] += 1
        self.write_events()
        with self.assertRaisesRegex(ValueError, 'increments'):
            audit.audit(self.root)

    def test_late_command_is_credited_to_the_starting_request(self):
        item = dict(id='late', type='commandExecution', command='private shell', status='inProgress')
        info = dict(threadId='thread', turnId='private-turn-1')
        begin = dict(method='item/started', params=dict(info, item=item))
        end = dict(method='item/completed', params=dict(info, item=dict(item, status='failed', exitCode=130)))
        self.events.insert(1, begin)
        self.write_events()
        row = audit.audit(self.root)
        self.assertEqual((row['unfinished_commands'], row['shell_calls']), (1, 5))
        self.events.insert(8, end)
        self.write_events()
        row = audit.audit(self.root)
        self.assertEqual((row['late_commands'], row['shell_calls'], row['successful_shell_calls']), (1, 6, 5))
        self.assertEqual([r['tool_calls'] for r in row['requests']], [2, 1, 1, 1, 1])
        self.assertEqual([r['shell_calls'] for r in row['requests']], [2, 1, 1, 1, 1])
        self.assertNotIn('private', json.dumps(row))
        rows = [dict(row, policy=name, ordinal=n) for n, name in enumerate(report.PLAN['order'], 1)]
        report.validate(rows, ['dotenv'])
        rows[0]['late_commands'] = 7
        with self.assertRaisesRegex(ValueError, 'command counts'):
            report.validate(rows, ['dotenv'])
        end['params']['item'].update(status='completed', exitCode=0)
        self.write_events()
        self.assertEqual(audit.audit(self.root)['successful_shell_calls'], 6)
        self.events.append(end)
        self.write_events()
        with self.assertRaises(ValueError):
            audit.audit(self.root)
        self.events.pop()
        end['params']['item']['command'] = 'other'
        self.write_events()
        with self.assertRaises(ValueError):
            audit.audit(self.root)

    def test_shortcut_launches_inside_one_shell_call(self):
        sample = audit.audit(self.root)
        self.assertNotIn('shortcuts', sample)
        rows = [dict(sample, policy=name, ordinal=n) for n, name in enumerate(report.PLAN['order'], 1)]
        path = self.root / 'record.json'
        record = json.loads(path.read_text())
        record.update(ordinal=2, policy='cops')
        record['turns'][0]['dispatches'] = 4
        path.write_text(json.dumps(record))
        meter = self.root / 'dispatch-meter/operations'
        meter.parent.mkdir()
        meter.write_bytes(b'g 0\n53 2\n114 0\n53 0\n')
        rows[1] = audit.audit(self.root)
        self.assertEqual(rows[1]['shortcuts'], {'g': dict(calls=1, nonzero=0), '53': dict(calls=2, nonzero=1),
                                                '114': dict(calls=1, nonzero=0)})
        report.validate(rows, ['dotenv'])
        for key, value in [('calls', 3), ('nonzero', 3), ('nonzero', True)]:
            with self.subTest(key=key, value=value), self.assertRaisesRegex(ValueError, 'shortcut'):
                rows[1]['shortcuts']['53'] = {'calls': 2, 'nonzero': 1, key: value}
                report.validate(rows, ['dotenv'])

    def test_reject_malformed_or_missing_shortcut_receipts(self):
        path = self.root / 'record.json'
        record = json.loads(path.read_text())
        record['turns'][0]['dispatches'] = 1
        path.write_text(json.dumps(record))
        meter = self.root / 'dispatch-meter/operations'
        meter.parent.mkdir()
        for raw in (b'', b'private 0\n', b'53 0 x\n', b'53 0', b'g 256\n', b'8 0\ng 0\n', b'\xff 0\n'):
            meter.write_bytes(raw)
            with self.subTest(raw=raw), self.assertRaisesRegex(ValueError, 'dispatch'):
                audit.audit(self.root)
        meter.unlink()
        (self.root / 'outside').write_bytes(b'53 0\n')
        meter.symlink_to(self.root / 'outside')
        with self.assertRaisesRegex(ValueError, 'dispatch'):
            audit.audit(self.root)
        meter.unlink()
        with self.assertRaisesRegex(ValueError, 'dispatch'):
            audit.audit(self.root)

    def test_individual_requests_replay_without_session_grades(self):
        sample = audit.audit(self.root)
        self.assertEqual(len(sample['requests']), 5)
        self.assertEqual(sample['requests'][0], dict(input=100, cached=80, output=7, updates=1,
                                                    tool_calls=1, shell_calls=1, edits=0, dispatches=0))
        rows = [dict(sample, policy=name, ordinal=n) for n, name in enumerate(report.PLAN['order'], 1)]
        rows[1]['requests'] = [dict(r) for r in sample['requests']]
        rows[1]['requests'][4]['cached'] -= 20
        with self.assertRaisesRegex(ValueError, 'request'):
            report.validate(rows, ['dotenv'])
        rows[1]['cached'] -= 20
        report.validate(rows, ['dotenv'])
        last = report.select_request(rows, 5)
        values = report.compare(last)
        self.assertEqual(values['total'][:2], [214, 214])
        self.assertEqual(values['excluding'][:2], [54, 74])
        self.assertNotIn('both', values)
        stream = io.StringIO()
        with redirect_stdout(stream):
            report.replay(last, 'cops')
        replay = subprocess.run([sys.executable, ROOT / 'cops.py', '556', '-d', '-'],
                                text=True, input=stream.getvalue(), capture_output=True, check=True)
        self.assertEqual(json.loads(replay.stdout)['uncached_plus_output'], 74)
        rows[1]['requests'][4]['cached'] = 101
        rows[1]['requests'][0]['cached'] -= 41
        with self.assertRaisesRegex(ValueError, 'request'):
            report.validate(rows, ['dotenv'])

    def test_opening_runs_require_the_matching_grade_and_all_eight_pairs(self):
        path = self.root / 'record.json'
        record = json.loads(path.read_text())
        record['turns'] = record['turns'][:1]
        record['inputs'] = dict(profile_source='a' * 40)
        self.events = self.events[:4]
        self.write_events()
        path.write_text(json.dumps(record))
        with self.assertRaisesRegex(ValueError, 'incomplete'):
            audit.audit(self.root)
        record['inputs']['opening'] = True
        path.write_text(json.dumps(record))
        with self.assertRaisesRegex(ValueError, 'scope'):
            audit.audit(self.root)
        scores = self.root / 'scores.json'
        data = json.loads(scores.read_text())
        data['acceptance']['opening'] = True
        scores.write_text(json.dumps(data))
        row = audit.audit(self.root)
        self.assertEqual((row['turns'], row['input'], row['acceptance']), (1, 100, False))
        rows = [dict(row, ordinal=n, policy=p) for n, p in enumerate(['stock', 'cops', 'cops', 'stock'] * 4, 1)]
        report.validate(rows, ['dotenv'], opening=True)
        self.assertEqual(report.compare(rows)['first_excluding'][:2], [216, 216])
        self.assertEqual(report.compare(rows)['later_excluding'][:2], [0, 0])
        for changes in ({'first_cached': 70}, {'first_input': 79}, {'first_output': None}):
            with self.assertRaisesRegex(ValueError, 'first call'):
                report.validate([dict(rows[0], **changes), *rows[1:]], ['dotenv'], opening=True)
        for bad in (rows + [dict(rows[0], policy=None)], [dict(rows[0], ordinal=True)] + rows[1:]):
            with self.assertRaisesRegex(ValueError, 'order'):
                report.validate(bad, ['dotenv'], opening=True)
        with self.assertRaisesRegex(ValueError, 'missing'):
            report.validate(rows[:-1], ['dotenv'], opening=True)
        with self.assertRaisesRegex(ValueError, 'incomplete'):
            report.validate(rows[:4], ['dotenv'])
        rows[-1]['turns'] = 5
        with self.assertRaisesRegex(ValueError, 'incomplete'):
            report.validate(rows, ['dotenv'], opening=True)

    def test_both_rules_have_tools_and_the_first_call_belongs_to_request_one(self):
        path = self.root / 'record.json'
        record = json.loads(path.read_text())
        record.update(policy='usual', inputs=dict(profile_source='a' * 40))
        path.write_text(json.dumps(record))
        sample = audit.audit(self.root)
        rows = [dict(sample, policy=name, ordinal=n)
                for n, name in enumerate(['usual', 'batch', 'batch', 'usual'], 1)]
        for row in rows:
            row['requests'] = [dict(r) for r in row['requests']]
            row['dispatches'] = row['requests'][0]['dispatches'] = 1
        rows[1]['requests'][-1]['cached'] -= 20
        rows[1]['cached'] -= 20
        report.validate(rows, ['dotenv'], batching=True)
        values = report.compare(rows, ('usual', 'batch'))
        self.assertEqual(values['first_excluding'][:2], [54, 54])
        self.assertEqual(values['later_excluding'][:2], [216, 236])
        with self.assertRaisesRegex(ValueError, 'order'):
            report.validate(rows, ['dotenv'])
        with self.assertRaisesRegex(ValueError, 'order'):
            report.validate([dict(rows[0], policy='stock'), *rows[1:]], ['dotenv'], batching=True)
        with self.assertRaisesRegex(ValueError, 'first call'):
            report.validate([dict(rows[0], first_output=8), *rows[1:]], ['dotenv'], batching=True)
        rows[0].pop('requests')
        with self.assertRaisesRegex(ValueError, 'five requests'):
            report.validate(rows, ['dotenv'], batching=True)

    def test_profile_and_first_prompt_runs_cannot_fill_each_others_slots(self):
        path = self.root / 'record.json'
        record = json.loads(path.read_text())
        record['inputs'] = dict(profile_source='a' * 40, dependencies={'private': 'path'})
        path.write_text(json.dumps(record))
        sample = audit.audit(self.root)
        self.assertEqual(sample['profile_source'], 'a' * 40)
        self.assertNotIn('private', json.dumps(sample))
        rows = [dict(sample, policy=name, ordinal=n) for n, name in enumerate(report.PLAN['order'], 1)]
        report.validate(rows, ['dotenv'])
        rows[1].pop('profile_source')
        with self.assertRaisesRegex(ValueError, 'profile'):
            report.validate(rows, ['dotenv'])
        rows[1]['profile_source'] = 'b' * 40
        with self.assertRaisesRegex(ValueError, 'profile'):
            report.validate(rows, ['dotenv'])
        record['inputs']['profile_source'] = 'private'
        path.write_text(json.dumps(record))
        with self.assertRaisesRegex(ValueError, 'profile'):
            audit.audit(self.root)

    def test_order_and_pooled_weighting(self):
        sample = audit.audit(self.root)
        sample.pop('requests')  # Older reports only have session totals.
        rows = [dict(sample, policy=name, ordinal=n) for n, name in enumerate(report.PLAN['order'], 1)]
        rows[1].update(input=600, cached=550, acceptance=True)
        report.validate(rows, ['dotenv'])
        with self.assertRaisesRegex(ValueError, 'request'):
            report.select_request(rows, 1)
        pooled = report.compare(rows)
        self.assertEqual(pooled['total'][:2], [1070, 1170])
        self.assertEqual(pooled['excluding'][:2], [270, 220])
        self.assertEqual(pooled['weighted1'][:2], [22800, 20950])
        self.assertEqual(pooled['both'][:2], [0, 1])
        for bad in (rows[:-1], rows + rows[:1], rows[:-1] + [dict(rows[-1], policy='cops')]):
            with self.assertRaises(ValueError):
                report.validate(bad, ['dotenv'])
