import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'benchmarks'))
from paired_usage import report


def turn(inputs, cached=0, outputs=0):
    return dict(type='turn.completed', usage=dict(input_tokens=inputs, cached_input_tokens=cached,
                                                 output_tokens=outputs, reasoning_output_tokens=3))


class PairedUsageTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def run_arm(self, task, arm, events, code=0, ok=None):
        folder = self.root / task / arm
        folder.mkdir(parents=True, exist_ok=True)
        if events is not None:
            with (folder / 'events.jsonl').open('wb') as stream:
                for event in events:
                    stream.write((event if isinstance(event, bytes) else json.dumps(event).encode()) + b'\n')
        for name, value in [('exit', code), ('ok', ok)]:
            if value is not None:
                (folder / f'{name}.txt').write_text(f'{value}\n')

    def test_cli_multiturn_cache_commands_and_privacy(self):
        command = dict(type='command_execution', id='secret-id', command='secret command')
        self.run_arm('one', 'shell', [
            dict(type='turn.started', usage=turn(500)['usage']),
            dict(type='item.started', item=command),
            dict(type='item.completed', item=dict(command, aggregated_output='secret output')),
            dict(type='item.completed', item=dict(type='agent_message', text='secret reply')),
            turn(80, 50, 20), dict(type='turn.started'),
            dict(type='item.started', item=command),
            dict(type='item.completed', item=dict(type='command_execution', exit_code=1)),
            turn(40, 10, 10)])
        self.run_arm('one', 'cops', [turn(60, 30, 15)])
        result = subprocess.run([sys.executable, '-B', ROOT / 'benchmarks/paired_usage.py', self.root],
                                check=True, text=True, capture_output=True)
        self.assertEqual(result.stderr, '')
        self.assertNotIn('secret', result.stdout)
        self.assertNotIn(str(self.root), result.stdout)
        data = json.loads(result.stdout)
        row = data['tasks']['one']['shell']
        self.assertEqual((row['turns'], row['command_count']), (2, 3))
        self.assertEqual((row['input_tokens'], row['cached_input_tokens'], row['uncached_input_tokens'],
                          row['output_tokens'], row['total_tokens']), (120, 60, 60, 30, 150))
        self.assertEqual((row['success'], row['reviewed'], row['correct']), (1, 0, 0))
        self.assertEqual(data['comparison'], dict(token_delta=-75, token_change_pct=-50,
                                                  equal_correctness=None))

    def test_completed_exec_tool_calls_are_separate_from_shell_commands(self):
        call = dict(id='item_1', type='tool_call', tool='exec')
        self.run_arm('one', 'shell', [
            dict(type='item.started', item=call),
            dict(type='item.completed', item=dict(id='item_2', type='command_execution')),
            dict(type='item.completed', item=call),
            dict(type='item.completed', item=dict(call, id='item_3', tool='wait')),
            dict(type='item.started', item=dict(call, id='item_4')), turn(50)])
        self.run_arm('two', 'shell', [dict(type='item.completed', item=call), turn(20)], code=1)
        data = report(self.root)
        self.assertEqual(data['tasks']['one']['shell']['exec_tool_calls'], 1)
        totals = data['totals']['shell']
        self.assertEqual((totals['command_count'], totals['exec_tool_calls']), (1, 2))
        self.assertEqual(data['totals']['cops']['exec_tool_calls'], 0)

    def test_pools_failures_and_rejected_answers_even_when_they_reverse_the_result(self):
        for arm, cheap, expensive in [('shell', 90, 5), ('cops', 10, 140)]:
            self.run_arm('pass', arm, [turn(cheap)], ok=1)
            self.run_arm('fail', arm, [turn(expensive)], code=1, ok=0)
            self.run_arm('wrong', arm, [turn(5)], ok=0)
        data = report(self.root)
        for arm, cost in [('shell', 100), ('cops', 155)]:
            row = data['totals'][arm]
            self.assertEqual((row['success'], row['failed'], row['missing']), (2, 1, 0))
            self.assertEqual((row['reviewed'], row['correct']), (3, 1))
            self.assertEqual(row['total_tokens'], cost)
            self.assertEqual(row['tokens_per_correct'], cost)
        self.assertEqual(data['comparison'], dict(token_delta=55, token_change_pct=55,
                                                  equal_correctness=True))

    def test_equal_pass_counts_can_hide_different_correct_tasks(self):
        for task, grade in [('a', 0), ('b', 1)]:
            self.run_arm(task, 'shell', [turn(100)], ok=grade)
            self.run_arm(task, 'cops', [turn(50)], ok=1 - grade)
        self.assertIs(report(self.root)['comparison']['equal_correctness'], False)

    def test_failed_exit_with_a_positive_grade_costs_tokens_but_cannot_count_as_correct(self):
        self.run_arm('a', 'shell', [turn(100)], ok=1)
        self.run_arm('a', 'cops', [turn(50)], code=1, ok=1)
        data = report(self.root)
        row = data['totals']['cops']
        self.assertEqual((row['total_tokens'], row['correct'], row['tokens_per_correct']), (50, 0, None))
        self.assertIs(data['comparison']['equal_correctness'], False)

    def test_missing_arm_and_unreported_failure_keep_observed_costs(self):
        self.run_arm('a', 'shell', [turn(40)], ok=1)
        self.run_arm('b', 'shell', [turn(10)], code=2, ok=0)
        self.run_arm('b', 'cops', [dict(type='turn.failed')], code=1, ok=0)
        data = report(self.root)
        self.assertIsNone(data['comparison'])
        self.assertEqual(data['totals']['shell']['total_tokens'], 50)
        row = data['totals']['cops']
        self.assertEqual((row['missing'], row['failed'], row['usage_missing']), (1, 1, 2))
        self.assertIsNone(row['total_tokens'])
        self.assertIsNone(data['totals']['shell']['tokens_per_correct'])

    def test_missing_or_empty_event_log_is_not_zero_usage(self):
        self.run_arm('t', 'shell', [turn(10)], ok=1)
        for events in (None, [], [b'  ', dict(type='thread.started')]):
            with self.subTest(events=events):
                self.run_arm('t', 'cops', events, ok=1)
                data = report(self.root)
                self.assertIsNone(data['totals']['cops']['total_tokens'])
                self.assertIsNone(data['comparison'])

    def test_optional_totals_and_cache_writes_must_reconcile(self):
        self.run_arm('t', 'shell', [turn(100)], ok=1)
        valid = turn(40, 30, 2)
        valid['usage'].update(cache_write_input_tokens=10, total_tokens=42)
        self.run_arm('t', 'cops', [valid], ok=1)
        self.assertIsNotNone(report(self.root)['comparison'])
        for change in (dict(total_tokens=500), dict(total_tokens=42.0),
                       dict(cache_write_input_tokens=11), dict(cache_write_input_tokens=-1)):
            with self.subTest(change=change):
                bad = dict(valid, usage=dict(valid['usage'], **change))
                self.run_arm('t', 'cops', [valid, bad], ok=1)
                result = report(self.root)
                self.assertEqual(result['totals']['cops']['total_tokens'], 42)
                self.assertEqual(result['totals']['cops']['usage_missing'], 1)
                self.assertIsNone(result['comparison'])

    def test_damaged_or_incomplete_stream_preserves_only_verified_turns(self):
        self.run_arm('t', 'shell', [turn(40)], ok=1)
        for bad in (b'{"secret":', b'\xff', [], dict(type='turn.started'), dict(type='turn.failed'),
                    dict(type='turn.completed'), dict(type='turn.completed', usage={'input_tokens': 5}),
                    turn(True), turn(1, 2), turn(2, -1), turn(3, 0, 1.5)):
            with self.subTest(bad=bad):
                self.run_arm('t', 'cops', [turn(2), bad, dict(type='turn.started'), turn(5)], ok=1)
                data = report(self.root)
                row = data['totals']['cops']
                self.assertEqual((row['total_tokens'], row['usage_missing']), (7, 1))
                self.assertIsNone(data['comparison'])
                self.assertNotIn('secret', json.dumps(data))

    def test_missing_exit_bad_review_and_zero_baseline(self):
        self.run_arm('t', 'shell', [turn(0)], ok=0)
        for code in (None, 'secret'):
            self.run_arm('t', 'cops', [turn(7)], code=code, ok='secret')
            data = report(self.root)
            self.assertEqual(data['totals']['cops']['missing'], 1)
            self.assertIsNone(data['comparison'])
        self.run_arm('t', 'cops', [turn(7)], ok='secret')
        data = report(self.root)
        self.assertEqual(data['comparison'], dict(token_delta=7, token_change_pct=None,
                                                  equal_correctness=None))
        self.assertNotIn('secret', json.dumps(data))

    def test_cli_rejects_empty_cohort_without_printing_private_path(self):
        result = subprocess.run([sys.executable, '-B', ROOT / 'benchmarks/paired_usage.py', self.root],
                                text=True, capture_output=True)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, '')
        self.assertNotIn(str(self.root), result.stderr)


if __name__ == '__main__':
    unittest.main()
