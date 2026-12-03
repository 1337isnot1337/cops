import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'benchmarks'))
from request_costs import compare, load_arm


class RequestCostTests(unittest.TestCase):
    def test_exact_matched_stage_decomposition(self):
        base = {'scored1': (2, 7), 'scored2': (1, 19)}
        new = {'scored1': (2, 5), 'scored2': (3, 40)}
        first, second = compare(base, new)
        self.assertEqual(first[5:], (0, -2, -2))
        self.assertEqual(second[5] + second[6], 21)
        self.assertEqual(second[5] * 3, 80)
        self.assertEqual(second[6] * 3, -17)
        with self.assertRaisesRegex(ValueError, 'matching'):
            list(compare(base, {'scored1': (2, 5)}))

    def test_raw_deduplication_and_validation(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            phases = [dict(stage='practice1', turn_id='a', inputTokens=8, outputTokens=2, status='completed'),
                      dict(stage='scored1', turn_id='b', inputTokens=15, outputTokens=5, status='completed')]
            (path / 'row.json').write_text(json.dumps({'turns': phases}))
            events = []
            for turn, total, inputs, outputs in [('a', 10, 8, 2), ('b', 20, 7, 3), ('b', 20, 7, 3), ('b', 30, 8, 2)]:
                events.append(dict(method='thread/tokenUsage/updated', params=dict(turnId=turn,
                    tokenUsage=dict(total={'totalTokens': total}, last=dict(inputTokens=inputs, outputTokens=outputs)))))
            (path / 'events.jsonl').write_text(''.join(json.dumps(e) + '\n' for e in events))
            self.assertEqual(load_arm(folder, False), {'scored1': (2, 20)})
            self.assertEqual(load_arm(folder, True)['practice1'], (1, 10))
            phases[1]['inputTokens'] += 1
            (path / 'row.json').write_text(json.dumps({'turns': phases}))
            with self.assertRaisesRegex(ValueError, 'inconsistent'):
                load_arm(folder, False)
