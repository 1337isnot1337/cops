"""Nested child stderr from the exact (return code, captured channel) assertion."""
from importlib.util import find_spec
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))


@unittest.skipUnless(find_spec('pytest'), 'pytest is optional')
class ChildStatusPair(unittest.TestCase):
    def test_tuple_diagnosis_does_not_compare_or_format_user_values(self):
        import pytest
        from cops_pytest import child_trace_plugin

        class Meta(type):
            def __eq__(self, other):
                raise AssertionError('compared a user-defined type')

        class Channel(str, metaclass=Meta):
            def __bool__(self):
                raise AssertionError('inspected channel truth')

            def __repr__(self):
                raise AssertionError('formatted channel')

        reporter = child_trace_plugin(pytest)
        value = Channel('payload')
        reporter.pytest_assertrepr_compare('==', (1, value), (0, ''))
        reporter.pytest_assertrepr_compare('==', (value, ''), (0, ''))
        reporter.pytest_assertrepr_compare('==', value, '')
        self.assertIsNone(reporter.matched)

    def test_only_attributable_compared_channel_receives_child_diagnosis(self):
        module = r"""
        import pytest
        trace = 'Traceback (most recent call last):\n  File "job.py", line 42, in dispatch\nTypeError: bad field\n'

        def test_text():
            assert (1, trace) == (0, '')

        def test_bytes_reversed():
            assert (1, b'') == (1, trace.encode())

        def test_nonempty_expectation():
            assert (0, trace) == (0, 'specific warning')

        def test_only_status_differs():
            assert (1, trace) == (0, trace)

        def test_both_tracebacks():
            assert (1, trace) == (1, trace.replace('bad field', 'different'))

        def test_trace_in_unrelated_element():
            assert (1, trace, 'x') == (1, trace, 'y')

        def test_not_equal():
            assert (1, trace) != (1, trace)

        class Text(str):
            def __bool__(self):
                raise AssertionError('must not run for diagnostics')

        def test_custom_channel():
            assert (1, Text(trace)) == (0, '')
        """
        env = dict(os.environ, PYTEST_DISABLE_PLUGIN_AUTOLOAD='1', PYTHONPATH=str(ROOT / 'src'))
        for name in ('PYTEST_ADDOPTS', 'PYTEST_PLUGINS', 'PYTEST_CURRENT_TEST'):
            env.pop(name, None)
        with tempfile.TemporaryDirectory() as d:
            t = Path(d)
            (t / 'test_status.py').write_text(textwrap.dedent(module))
            env['TMPDIR'] = str(t)
            command = [sys.executable, str(ROOT / 'cops.py'), '526', '-q']
            proc = subprocess.run([*command, '-k', 'not (unrelated or not_equal or custom_channel)'],
                                  cwd=t, env=env, capture_output=True, text=True)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            data = json.loads(proc.stdout)
            failures = {item['node'].split('::')[-1]: item for item in data['failures']}
            diag = 'job.py:42 in dispatch TypeError: bad field'
            self.assertEqual(failures['test_text']['child_traceback'], diag)
            self.assertEqual(failures['test_bytes_reversed']['child_traceback'], diag)
            for name in ['test_nonempty_expectation', 'test_only_status_differs', 'test_both_tracebacks']:
                self.assertNotIn('child_traceback', failures[name])
            # Exercise the remaining cases without exceeding the five-row presentation limit.
            proc = subprocess.run([*command, '-k', 'unrelated or not_equal or custom_channel'],
                                  cwd=t, env=env, capture_output=True, text=True)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            rows = json.loads(proc.stdout)['failures']
            self.assertEqual(len(rows), 3)
            self.assertTrue(all('child_traceback' not in row for row in rows))
