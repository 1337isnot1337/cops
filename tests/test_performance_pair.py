"""The paired benchmark must not reward an incomplete response."""
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parents[1] / 'benchmarks'
sys.path[:0] = [str(HERE), str(HERE / 'performance_pair')]
from performance_pair import benchmark_env, paired
from workflows import check_diagnostics
del sys.path[:2]


class PairChecks(unittest.TestCase):
    def test_fixture_does_not_inherit_the_callers_repository_or_session(self):
        outer = dict(GIT_DIR='outside', GIT_WORK_TREE='outside', GIT_INDEX_FILE='outside', COPS_READ_SESSION='outside',
                     _COPS_HOST='outside', XDG_STATE_HOME='outside')
        with patch.dict(os.environ, outer):
            env = benchmark_env(Path('temporary'))
        self.assertTrue(outer.keys().isdisjoint(env))
        self.assertEqual(env['HOME'], 'temporary')
        self.assertEqual(env['GIT_CONFIG_GLOBAL'], os.devnull)

    def test_lost_location_or_diagnosis_rejects_a_shorter_summary(self):
        text = (b'test_first tests/unit/test_distinct.py:1 assert 1 == 2\n'
                b'test_next tests/unit/test_distinct.py:2 assert 3 == 4\n2 failed\n')
        check_diagnostics('distinct', text)
        for required in (b'test_first', b'py:2', b'3 == 4', b'2 failed'):
            with self.assertRaises(ValueError):
                check_diagnostics('distinct', text.replace(required, b''))

    def test_time_deltas_are_paired_by_round(self):
        comparison = paired([1, 100, 200], [99, 98, 192])
        self.assertEqual(comparison, dict(wins=2, delta=-2, q1=-5, q3=48))
        self.assertEqual(paired([5], [5]), dict(wins=0, delta=0, q1=0, q3=0))
