import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'benchmarks'))
from efficiency_gate import check


class EfficiencyGateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for task, shell, cops in [('small', 100, 20), ('large', 900, 580)]:
            self.attempt(task, 'shell', shell)
            self.attempt(task, 'cops', cops)

    def attempt(self, task, arm, total):
        folder = self.root / task / arm
        folder.mkdir(parents=True, exist_ok=True)
        output = min(10, total)
        usage = dict(input_tokens=total - output, cached_input_tokens=total - output,
                     output_tokens=output)
        event = dict(type='turn.completed', usage=usage)
        (folder / 'events.jsonl').write_text(json.dumps(event))
        (folder / 'exit.txt').write_text('0')
        (folder / 'ok.txt').write_text('1')

    def cli(self, *args):
        return subprocess.run([sys.executable, '-B', ROOT / 'benchmarks/efficiency_gate.py',
                               self.root, *args], text=True, capture_output=True)

    def test_cli_exact_boundary_and_pooled_gross_cost(self):
        args = ('--tasks', 'small', 'large')
        result = self.cli(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual((data['shell_tokens'], data['cops_tokens'], data['savings_pct']),
                         (1000, 600, 40))
        self.attempt('large', 'cops', 581)
        result = self.cli(*args)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertFalse(json.loads(result.stdout)['passed'])

    def test_multiple_studies_require_pinned_plans_and_pool_tokens(self):
        entries = []
        for name in ('small', 'large'):
            group = self.root / (name + '_study')
            group.mkdir()
            task = (self.root / name).rename(group / name)
            attempts = []
            for arm in ('shell', 'cops'):
                attempts.append(dict(task=name, arm=arm))
                path = task / arm / 'events.jsonl'
                path.write_text('{"type":"thread.started"}\n{"type":"turn.started"}\n' + path.read_text())
                (path.parent / 'model1.jsonl').write_bytes(path.read_bytes())
                (path.parent / 'model1.exit').write_text('0')
            data = json.dumps(dict(name=group.name, attempts=attempts)).encode()
            (group / 'plan.json').write_bytes(data)
            entries.append(dict(study=group.name, tasks=[name], plan_sha256=hashlib.sha256(data).hexdigest()))
        plan = self.root / 'studies.json'
        plan.write_text(json.dumps(entries))
        result = self.cli('--plan', plan)
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual((data['tasks'], data['saved_tokens'], data['savings_pct']), (2, 400, 40))
        self.assertFalse(data['studies']['large_study']['passed'])
        for wrong in ([], entries * 2, [dict(entries[0], tasks=['large'])], [dict(entries[0], plan_sha256='')]):
            plan.write_text(json.dumps(wrong))
            self.assertEqual(self.cli('--plan', plan).returncode, 2)
        plan.write_text(json.dumps(entries))
        (self.root / 'large_study/large/cops/ok.txt').write_text('0')
        self.assertEqual(self.cli('--plan', plan).returncode, 2)

    def test_exact_plan_required(self):
        self.assertEqual(self.cli().returncode, 2)
        for plan in [['small'], ['large', 'small', 'missing'], ['small', 'large', 'small']]:
            with self.subTest(plan=plan), self.assertRaises(ValueError):
                check(self.root, plan)

    def test_rejects_missing_bad_or_partial_evidence(self):
        for name, value in [('exit.txt', '1'), ('ok.txt', '0'), ('events.jsonl', 'invalid')]:
            path = self.root / 'small' / 'shell' / name
            original = path.read_text()
            path.unlink()
            with self.subTest(missing=name), self.assertRaises(ValueError):
                check(self.root, ['small', 'large'])
            path.write_text(original + '\n' + value if name == 'events.jsonl' else value)
            with self.subTest(bad=name), self.assertRaises(ValueError):
                check(self.root, ['small', 'large'])
            path.write_text(original)
        self.attempt('small', 'cops', 0)
        result = self.cli('--tasks', 'small', 'large')
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, '')

    def test_task_list_cannot_hide_failed_turn_or_contradictory_launch(self):
        folder = self.root / 'small' / 'cops'
        events = folder / 'events.jsonl'
        complete = json.loads(events.read_bytes())
        for fields in (dict(status='failed'), dict(error='not complete')):
            events.write_text(json.dumps({**complete, **fields}))
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                check(self.root, ['small', 'large'])
        data = b'{"type":"thread.started"}\n{"type":"turn.started"}\n' + json.dumps(complete).encode()
        events.write_bytes(data)
        (folder / 'model1.jsonl').write_bytes(data)
        code = folder / 'model1.exit'
        with self.assertRaises(ValueError):
            check(self.root, ['small', 'large'])
        code.write_text('1')
        with self.assertRaises(ValueError):
            check(self.root, ['small', 'large'])
        code.write_text('0')
        self.assertEqual(check(self.root, ['small', 'large'])['cops_tokens'], 600)

    def test_positive_first_turn_cannot_mask_a_missing_or_zero_receipt_on_retry(self):
        path = self.root / 'small' / 'cops' / 'events.jsonl'
        first = path.read_text().strip()
        start = '{"type":"thread.started"}\n'
        zero = dict(input_tokens=0, cached_input_tokens=0, output_tokens=0)
        for retry in [start, start + start + first, start + json.dumps(dict(type='turn.completed', usage=zero))]:
            path.write_text(first + '\n' + retry)
            with self.subTest(retry=retry), self.assertRaises(ValueError):
                check(self.root, ['small', 'large'])
        path.write_text(first + '\n' + start + '{"type":"turn.started"}\n' + first)
        self.assertEqual(check(self.root, ['small', 'large'])['cops_tokens'], 620)


if __name__ == '__main__':
    unittest.main()
