import csv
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

    def test_turn_cannot_report_failure_or_error_with_valid_token_counts(self):
        first = model(20)
        first[-1].update(status='completed', error=None)
        self.lane('cops', first + model(40))
        self.assertEqual(paired_attempts.report(self.root, 'both')['totals']['cops']['total_tokens'], 64)
        for detail in (dict(status='failed'), dict(status='incomplete'), dict(error={'message': 'private'})):
            for index in (len(first) - 1, -1):
                records = model(20) + model(40)
                records[index].update(detail)
                self.lane('cops', records)
                with self.subTest(detail=detail, index=index), self.assertRaises(ValueError):
                    paired_attempts.report(self.root, 'both')

    def save_launches(self):
        for i, tokens in enumerate((20, 40), 1):
            (self.cops / f'model{i}.jsonl').write_text(''.join(json.dumps(e) + '\n' for e in model(tokens)))
            (self.cops / f'model{i}.exit').write_text('0')

    def test_success_requires_zero_final_model_exit_and_all_costs_are_retained(self):
        self.save_launches()
        (self.cops / 'model1.exit').write_text('1')
        self.assertEqual(paired_attempts.report(self.root, 'both')['totals']['cops']['total_tokens'], 64)
        (self.cops / 'model2.exit').write_text('7')
        with self.assertRaises(ValueError):
            paired_attempts.attempts(self.cops)
        with self.assertRaises(ValueError):
            paired_attempts.report(self.root, 'both')
        self.lane('cops', model(20) + model(40), code=7)
        row = paired_attempts.report(self.root, 'both')['totals']['cops']
        self.assertEqual((row['failed'], row['total_tokens'], row['retry_tokens']), (1, 64, 42))

    def test_combined_receipt_must_include_each_launch_in_order(self):
        self.save_launches()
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

    def test_published_totals_include_every_planned_arm_and_retry(self):
        results = BENCH / 'results'
        plan = json.loads((BENCH / 'long-workflows.json').read_bytes())
        with (results / 'long-workflows.csv').open(newline='', encoding='utf-8') as source:
            rows = list(csv.DictReader(source))
        keyed = {(r['study'], r['task'], r['arm']): r for r in rows}
        planned = {(entry['study'], task, arm) for entry in plan
                   for task in entry['tasks'] for arm in ('shell', 'cops')}
        self.assertEqual(len(rows), len(planned))
        self.assertEqual(set(keyed), planned)
        for entry in plan:
            study = entry['study']
            usage = json.loads((results / f'astra-{study}.json').read_bytes())
            self.assertEqual(set(usage['tasks']), set(entry['tasks']))
            starts = json.loads((results / f'attempts-{study}.json').read_bytes())['attempts']
            self.assertEqual(len(starts), sum(int(r['launches']) for r in rows if r['study'] == study))
            for index, name in enumerate(sorted(entry['tasks']), 1):
                for arm in ('shell', 'cops'):
                    counts = usage['tasks'][name][arm]
                    row = keyed[study, name, arm]
                    runs = [r for r in starts if r['arm'] == arm and r['pair'] == index]
                    self.assertEqual([r['attempt'] for r in runs], list(range(1, int(row['launches']) + 1)))
                    self.assertEqual(sum(r['total_tokens'] for r in runs[1:]), int(row['retry_tokens']))
                    self.assertEqual(int(row['ok']), counts['correct'])
                    for key, raw in (('cached', 'cached_input_tokens'), ('output', 'output_tokens'),
                                     ('calls', 'exec_tool_calls'), ('total', 'total_tokens')):
                        self.assertEqual(int(row[key]), counts[raw])
                        self.assertEqual(sum(r[raw] for r in runs), counts[raw])
                    self.assertEqual(int(row['uncached']), counts['uncached_input_tokens'])
                    self.assertEqual(int(row['other']), int(row['total']) - int(row['cached']))

        verification = json.loads((BENCH / 'verification-workflows.json').read_bytes())
        selected = {(entry['study'], task, arm) for entry in verification
                    for task in entry['tasks'] for arm in ('shell', 'cops')}
        self.assertEqual(selected, {key for key in keyed if key[0] in ('auto', 'count')})
        self.assertEqual(len(selected), 20)
        self.assertTrue(all(int(keyed[key]['ok']) for key in selected))
        gate = json.loads((results / 'verification-gate.json').read_bytes())
        self.assertEqual(set(gate['studies']), {'auto', 'count'})
        for name, group in [(None, gate), *gate['studies'].items()]:
            subset = [keyed[key] for key in selected if name is None or key[0] == name]
            shell, cops = (sum(int(r['total']) for r in subset if r['arm'] == arm)
                           for arm in ('shell', 'cops'))
            self.assertEqual(group['tasks'] * 2, len(subset))
            self.assertEqual((group['shell_tokens'], group['cops_tokens']), (shell, cops))
            self.assertEqual(group['target_pct'], 40)
            self.assertEqual(group['passed'], 5 * cops <= 3 * shell)
            self.assertEqual(group['saved_tokens'], shell - cops)
            self.assertAlmostEqual(group['savings_pct'], 100 * (shell - cops) / shell)
            for field, column in (('cached_input_delta', 'cached'), ('exec_tool_call_delta', 'calls')):
                delta = sum(int(r[column]) * (1 if r['arm'] == 'cops' else -1) for r in subset)
                self.assertEqual(group[field], delta)
        failed = [key for key in keyed if not int(keyed[key]['ok'])]
        self.assertEqual(failed, [('click', 'click1', 'shell')])
        self.assertEqual(keyed[failed[0]]['launches'], '2')

    def test_launch_costs_reconcile_with_tasks_and_followups(self):
        results = BENCH / 'results'

        def load(name):
            with (results / name).open(encoding='utf-8', newline='') as source:
                return list(csv.DictReader(source))

        starts = {}
        for row in load('followup-starts.csv'):
            key = row['study'], row['task'], row['arm']
            launches = starts.setdefault(key, [])
            self.assertEqual(int(row['launch']), len(launches) + 1)
            self.assertLessEqual(0, int(row['reasoning_output_tokens']))
            self.assertLessEqual(int(row['reasoning_output_tokens']), int(row['output_tokens']))
            self.assertLessEqual(int(row['cached_input_tokens']), int(row['input_tokens']))
            launches.append(row)
        for study in ('matched', 'compact', 'checked', 'proposed'):
            tasks = json.loads((results / f'astra-{study}.json').read_bytes())['tasks']
            for task, pair in tasks.items():
                for arm in ('shell', 'cops'):
                    launch, = starts.pop((study, task, arm))
                    for key in ('input_tokens', 'cached_input_tokens', 'output_tokens', 'exec_tool_calls'):
                        self.assertEqual(int(launch[key]), pair[arm][key])

        planned = {s['study']: s['tasks'] for s in json.loads((BENCH / 'long-workflows.json').read_bytes())}
        later = load('smaller-prompts.csv') + load('default-effort.csv') + load('repair.csv')
        expected = {(study, task, 'cops') for study in ('slim', 'default') for task in planned['auto']}
        expected.update(('boundary', task, 'cops') for task in planned['click'])
        expected.update(('repair', task, arm) for task in planned['count'] for arm in ('without_file', 'with_file'))
        expected.update(('focused', task, 'with_guidance') for task in planned['count'])
        self.assertEqual(expected, {(r['study'], r['task'], r['arm']) for r in later})
        for row in load('long-workflows.csv') + later:
            launches = starts.pop((row['study'], row['task'], row['arm']))
            self.assertEqual(len(launches), int(row['launches']))
            self.assertEqual(sum(int(r['input_tokens']) for r in launches), int(row['uncached']) + int(row['cached']))
            for key, name in [('cached_input_tokens', 'cached'), ('output_tokens', 'output'), ('exec_tool_calls', 'calls')]:
                self.assertEqual(sum(int(r[key]) for r in launches), int(row[name]))
            amounts = [int(r['input_tokens']) + int(r['output_tokens']) for r in launches]
            self.assertEqual(int(row['total']), sum(amounts))
            self.assertEqual(int(row['other']), sum(amounts) - int(row['cached']))
            self.assertEqual(int(row.get('retry_tokens', 0)), sum(amounts[1:]))
        self.assertEqual(starts, {})
