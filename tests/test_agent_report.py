"""Hand-computed comparisons, including missing observations and failed attempts."""
import contextlib
import io
import json
import unittest

from benchmarks.agent_report import print_report, summary


def plan():
    pairs = [dict(pair=i+1, task=task, seed=seed, arms=list(arms))
             for i, (task, seed, arms) in enumerate((
                 ('budget', 11, ('treatment', 'control')), ('status', 11, ('control', 'treatment')),
                 ('budget', 22, ('control', 'treatment')), ('status', 22, ('treatment', 'control'))))]
    return dict(model='fixture', effort='low', pairs=pairs)


def record(pair, arm, total, correct=True, **updates):
    row = dict(pair=pair['pair'], task=pair['task'], seed=pair['seed'], position=pair['arms'].index(arm)+1,
               arm=arm, model='fixture', effort='low', status='finished', correct=correct, answer_correct=correct,
               input_tokens=total-1, output_tokens=1, total_tokens=total, cached_input_tokens=0,
               cops_commands=0, baseline_leakage=False, wall_seconds=1.25, private_text='DO NOT EXPORT')
    return dict(row, **updates)


class AgentReportTests(unittest.TestCase):
    def test_paired_differences_missing_arm_and_failure_cost(self):
        cohort = plan()
        a, b, c, d = cohort['pairs']
        rows = [record(a, 'control', 1), record(a, 'treatment', 50, cops_commands=2),
                record(b, 'control', 10, False), record(b, 'treatment', 5, cops_commands=0),
                record(c, 'control', 100), record(c, 'treatment', 60, False, status='timeout',
                                                  answer_correct=None, cops_commands=None),
                record(d, 'control', 1000)]
        result = summary(cohort, reversed(rows))
        # Deltas are +49, -5, -40. Medians by arm would instead imply +40.
        tokens = result['metrics']['total_tokens']
        self.assertEqual(tokens, dict(pairs=3, control_sum=111, treatment_sum=115,
                                       median_difference=-5, treatment_lower=2, tied=0, treatment_higher=1))
        self.assertEqual(result['arms']['control']['tokens_per_success'], 1111 / 3)
        treatment = result['arms']['treatment']
        self.assertEqual((treatment['successes'], treatment['success_observed']), (2, 3))
        self.assertEqual((treatment['cops_used'], treatment['cops_observed']), (1, 2))
        self.assertIsNone(treatment['tokens_per_success'])
        self.assertEqual(treatment['statuses'], {'finished': 2, 'timeout': 1, 'missing': 1})
        self.assertEqual(len(result['rows']), 8)
        self.assertNotIn('DO NOT EXPORT', json.dumps(result))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            print_report(result)
        self.assertIn('status | 22 | treatment | 1000/—', out.getvalue())

    def test_metric_specific_coverage_and_empty_cohort_observations(self):
        cohort = plan()
        first = cohort['pairs'][0]
        rows = [record(first, 'control', 8), record(first, 'treatment', 5, input_tokens=None,
                total_tokens=None, cached_input_tokens=None, output_tokens=2)]
        result = summary(cohort, rows)
        self.assertEqual(result['metrics']['total_tokens']['pairs'], 0)
        self.assertIsNone(result['metrics']['total_tokens']['control_sum'])
        self.assertEqual(result['metrics']['output_tokens']['median_difference'], 1)
        self.assertEqual(result['metrics']['wall_seconds']['tied'], 1)
        self.assertIsNone(result['arms']['control']['tokens_per_success'])
        self.assertEqual(summary(cohort, [])['arms']['treatment']['statuses'], {'missing': 4})

    def test_reject_duplicate_misidentified_and_inconsistent_records(self):
        cohort = plan()
        raw = record(cohort['pairs'][0], 'control', 15)
        for rows in ([raw, raw], [dict(raw, pair=999)], [dict(raw, position=1)], [dict(raw, seed=99)],
                     [dict(raw, total_tokens=30)], [dict(raw, cached_input_tokens=30)]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                summary(cohort, rows)
