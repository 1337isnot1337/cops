"""Distinct values should survive grouped pytest output."""
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

SRC = Path(__file__).resolve().parents[1] / 'src'


class PytestGroupingTests(unittest.TestCase):
    def grouped(self, entries, child=False):
        with patch.object(sys, 'path', [str(SRC), *sys.path]):
            from cops_pytest import Reports, child_traceback, failure_lines

        reports = Reports(group_diagnostics=True)
        for param, message in entries:
            crash = SimpleNamespace(path='test_city.py', lineno=12, message=message)
            report = SimpleNamespace(nodeid=f'test_city.py::test_lookup[{param}]', when='call',
                                     longrepr=SimpleNamespace(reprcrash=crash))
            if child:
                report.cops_child_traceback = child_traceback(
                    'Traceback (most recent call last):\n  File "worker.py", line 3\n' + message)
            reports._record(report)
        return failure_lines(reports.failures)

    def test_only_exact_repeats_in_pytest_where_lines_are_abbreviated(self):
        value = repr('Usage: tool [OPTIONS]\n--long-option   Show status\n')
        first = f"AssertionError: assert 'ready' in {value}"
        row, = self.grouped([('one', first + f'\n +  where {value} = <Result>.output')])
        self.assertIn(first + ' (from <Result>.output)', row)
        self.assertEqual(row.count(value), 1)
        for other in (value.replace('   ', '  '), value.replace('Show', 'Hide')):
            row, = self.grouped([('two', first + f'\n +  where {other} = <Result>.output')])
            self.assertIn(first, row)
            self.assertIn(other + ' = <Result>.output', row)
        original = f"AssertionError: assert 'ready' in {value} +  where {value} = output"
        self.assertIn(original, self.grouped([('three', original)])[0])

    def test_where_abbreviation_keeps_the_json_message_and_group_identity(self):
        with patch.object(sys, 'path', [str(SRC), *sys.path]):
            from cops_pytest import Reports

        value = repr('a long assertion operand shared with the explanation')
        first = f"assert 'x' in {value}"
        original = first + f'\n +  where {value} = result.output'
        grouped, raw = Reports(group_diagnostics=True), Reports()
        for message in (original, first + ' (from result.output)'):
            crash = SimpleNamespace(path='test_city.py', lineno=12, message=message)
            report = SimpleNamespace(nodeid='test_city.py::test_lookup', when='call',
                                     longrepr=SimpleNamespace(reprcrash=crash))
            raw._record(report)
            grouped._record(report)
        self.assertEqual(raw.failures[0]['message'], original.replace('\n ', ' '))
        self.assertEqual(len(grouped.failures), 2)
        self.assertNotEqual(grouped.failures[0]['diagnosis'], grouped.failures[1]['diagnosis'])

    def test_mixed_phases_share_the_text_limit_but_json_keeps_input_order(self):
        with patch.object(sys, 'path', [str(SRC), *sys.path]):
            from cops_pytest import Reports

        for first, late in [('call', 'setup'), ('setup', 'call')]:
            text = Reports(group_diagnostics=True)
            raw = Reports()
            for index, phase in enumerate([first] * 6 + [late] * 2 + ['teardown'] * 2):
                report = SimpleNamespace(nodeid=f'test.py::case{index}', failed=True, when=phase,
                                         longrepr='cleanup' if phase == 'teardown' else f'error {index}')
                text.pytest_runtest_logreport(report)
                raw.pytest_runtest_logreport(report)
            self.assertEqual([row['phase'] for row in text.failures], [first, first, late, late, 'teardown'])
            self.assertEqual(text.failures[-1]['reports'], 2)
            self.assertEqual(text.omitted(), 4)
            self.assertEqual([row['phase'] for row in raw.failures], [first] * 5)
            self.assertEqual(raw.omitted(), 5)

    def test_spaces_in_failure_values_and_parameter_ids_survive(self):
        entries = [(name, f'ValueError: invalid city {name!r}') for name in ('new york', 'new  york')]
        for child in (False, True):
            with self.subTest(child=child):
                lines = self.grouped(entries, child)
                self.assertEqual(len(lines), 2, lines)
                for line, (name, message) in zip(lines, entries):
                    self.assertIn(f'[{name}]', line)
                    self.assertIn(message, line)
        row, = self.grouped([(name, 'LookupError: missing') for name, _ in entries])
        self.assertIn('2x test_city.py::test_lookup[new york] [new  york]', row)

    def test_long_parameter_variants_keep_both_suffixes_in_the_row_budget(self):
        prefix = 'https://example.invalid/records?' + 'include=contact&' * 18
        row, = self.grouped([(prefix + 'status=' + state, 'RuntimeError: 503')
                             for state in ('active', 'archived')])
        self.assertTrue(row.startswith('2x test_city.py::test_lookup['), row)
        self.assertIn('status=active]', row)
        self.assertIn('status=archived]', row)
        self.assertLessEqual(len(row), 260 + 160 + len('2x  test_city.py:12 RuntimeError: 503'))

    def test_same_ends_keep_different_regions(self):
        def case(region):
            return 'include=address&' * 12 + 'region=' + region + '&sort=created_at' * 6, 'ValueError: busy'

        row, = self.grouped([case('north'), case('north'), case('south')])
        self.assertTrue(row.startswith('3x test_city.py::test_lookup['), row)
        self.assertEqual(row.count('region=north'), 1)
        self.assertIn('region=south', row)
        self.assertLessEqual(len(row), 260 + 160 + len('3x  test_city.py:12 ValueError: busy'))

    def test_indistinguishable_overlong_ids_signal_omission(self):
        ids = ['x' * 2000 + name + 'y' * 2000 for name in ('north', 'south')]
        row, = self.grouped([(name, 'ValueError: busy') for name in ids])
        self.assertIn(' … test_city.py:12', row)

    def test_tabs_cannot_expand_a_bounded_preview(self):
        text = 'a' + '\t' * 200 + 'b'
        for child in (False, True):
            with self.subTest(child=child):
                row, = self.grouped([(text, 'ValueError: ' + text)], child)
                self.assertNotIn('\t', row)
                self.assertIn(r'a\t', row)
                self.assertIn(r'\tb', row)
                self.assertLess(len(row), 700)

    def test_overflow_marker_stays_inside_the_name_budget(self):
        ids = ['first', 'a' * 77, 'b' * 77, 'last']
        row, = self.grouped([(x, 'ValueError: bad') for x in ids])
        self.assertIn(' … ', row)
        self.assertLessEqual(len(row), len('4x test_city.py::test_lookup[first] test_city.py:12 ValueError: bad') + 160)
