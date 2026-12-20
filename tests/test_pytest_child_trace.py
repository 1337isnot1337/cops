from importlib.util import find_spec
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from cops_pytest import child_traceback


class ChildTraceTests(unittest.TestCase):
    def test_parse_complete_last_ordinary_trace_only(self):
        first = 'Traceback (most recent call last):\n  File "child.py", line 3, in run\nValueError: first\n'
        last = 'Traceback (most recent call last):\n  File "last.py", line 8\nRuntimeError: last\n'
        self.assertEqual(child_traceback((first + last).encode()), 'last.py:8 RuntimeError: last')
        for text in ('unrelated stderr', first + 'Traceback (most recent call last):\n',
                     'Traceback (most recent call last):\nRuntimeError: missing frame',
                     '  + Exception Group Traceback (most recent call last):\n  | ValueError: example'):
            self.assertIsNone(child_traceback(text))

    @unittest.skipUnless(find_spec('pytest'), 'pytest is optional')
    def test_rewritten_assertions_only_attach_to_the_matching_failure(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            (folder / 'child.py').write_text('raise ValueError("missing child clue")\n')
            (folder / 'test_child.py').write_text(
                'import subprocess, sys\nimport pytest\n'
                'def child(text):\n'
                '    return subprocess.run([sys.executable, "child.py"], capture_output=True, text=text).stderr\n'
                '@pytest.mark.parametrize("text, empty", [(True,""),(False,b""),(False,"")])\n'
                'def test_child(text, empty):\n'
                '    err = child(text)\n'
                '    assert err == empty\n'
                'def test_caught():\n'
                '    with pytest.raises(AssertionError):\n'
                '        assert child(True) == ""\n'
                '    assert 1 == 2\n'
                'def test_same_line():\n'
                '    for err in (child(True), "plain text"):\n'
                '        try:\n'
                '            assert err == ""\n'
                '        except AssertionError:\n'
                '            if err == "plain text": raise\n'
                'def test_unrelated():\n'
                '    assert "expected" == "something else"\n'
            )
            env = {**os.environ, 'PYTEST_DISABLE_PLUGIN_AUTOLOAD': '1', 'PYTHONPATH': str(ROOT / 'src')}
            for key in ('PYTEST_ADDOPTS', 'PYTEST_PLUGINS', 'PYTEST_CURRENT_TEST'):
                env.pop(key, None)
            args = [sys.executable, str(ROOT / 'cops.py'), '526', '-q', '--tb=short']
            run = subprocess.run(args, cwd=folder, env=env, capture_output=True, text=True)
            self.assertEqual(run.returncode, 1, run.stderr)
            data = json.loads(run.stdout)
            log = Path(data['log'])
            self.addCleanup(log.unlink, missing_ok=True)
            self.assertIn('test_child.py:8: in test_child', log.read_text())
            self.assertNotIn('compared traceback:', log.read_text())
            child_reports = data['failures'][:3]
            self.assertEqual(len(data['failures']), 5)
            for row in child_reports:
                self.assertEqual(row['child_traceback'], 'child.py:1 in <module> ValueError: missing child clue')
                self.assertIn('assert', row['message'])
            self.assertTrue(all('child_traceback' not in row for row in data['failures'][3:]))
            env.update(PYTEST_PLUGINS='cops_pytest_agent', TMPDIR=str(folder))
            run = subprocess.run([sys.executable, '-m', 'pytest', '-q', '--tb=short'],
                                 cwd=folder, env=env, capture_output=True, text=True)
            self.assertEqual(run.returncode, 1, run.stderr)
            self.assertEqual(run.stdout.count('compared traceback: child.py:1 in <module> ValueError: missing child clue'), 1)
            self.assertIn('3x test_child.py::test_child', run.stdout)
            self.assertIn('6 failed', run.stdout)


if __name__ == '__main__':
    unittest.main()
