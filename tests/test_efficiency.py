"""Concise defaults, repeatable QA, and SSH failure-path regressions."""
import contextlib
import io
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import cops

CLI = [sys.executable, str(Path(__file__).resolve().parents[1] / 'cops.py')]


class EfficiencyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.env = {**os.environ, 'XDG_STATE_HOME': str(self.root / 'state'),
                    'XDG_RUNTIME_DIR': str(self.root / 'runtime')}

    def main(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with patch.dict(os.environ, self.env), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cops.main(list(map(str, args)))
        return code, out.getvalue(), err.getvalue()

    def test_text_budget_keeps_full_rendered_output(self):
        text = 'Important status\n' + 'x' * 20000
        out = io.StringIO()
        with patch.dict(os.environ, self.env), contextlib.redirect_stdout(out):
            cops.emit(SimpleNamespace(), {}, [text])
        shown = out.getvalue()
        self.assertLessEqual(len(shown), 6000)
        self.assertTrue(shown.startswith('Important status'))
        path = Path(re.search(r'Full text: ([^\n]+)', shown)[1])
        self.assertEqual(path.read_text(), text)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_json_contract_is_not_replaced_with_a_preview(self):
        out = io.StringIO(); value = {'data': 'x' * 10000, 'missing': None, 'complete': False}
        with contextlib.redirect_stdout(out):
            cops.emit(SimpleNamespace(json=True), value, ['unused'])
        self.assertEqual(json.loads(out.getvalue()), value)

    def test_short_root_help_preserves_discovery(self):
        text = cops.parser().format_help()
        self.assertLess(len(text), 1900)
        for name in ['ssh', 'job', 'service', 'pr', 'check']:
            self.assertIn(name, text)

    def test_unknown_commands_get_one_hint(self):
        bin = self.root / 'bin'
        bin.mkdir()
        for name in ('mail-work', 'mail-watch', 'grep'):
            (bin / name).write_text('#!/bin/sh\necho "$@"\nexit 3\n')
            (bin / name).chmod(0o755)
        with patch.dict(self.env, PATH=str(bin)):
            for name, hint in [('mail-watch', 'Run the mail-watch program without cops'), ('grep', 'Try 8 grep'),
                               ('outlin', 'Did you mean outline?'), ('two words', "Try 8 'two words'")]:
                with self.subTest(name=name), contextlib.redirect_stderr(io.StringIO()) as err:
                    with self.assertRaises(SystemExit) as stop, patch.dict(os.environ, self.env):
                        cops.main([name, '-x'])
                    self.assertEqual(stop.exception.code, 2)
                    self.assertEqual(err.getvalue().splitlines()[-1].partition(': error: ')[2],
                                     f'{name!r} is not a COPS command. {hint}')
        # Only this program runs with the prefix, with its own arguments, output and status.
        script = Path(cops.__file__).resolve().parent / 'cops.py'
        for path, expected in ((bin, (3, '--task two words\n')), (self.root, (2, ''))):
            result = subprocess.run([sys.executable, script, 'mail-work', '--task', 'two words'],
                                    env={**os.environ, **self.env, 'PATH': str(path)}, capture_output=True, text=True)
            self.assertEqual((result.returncode, result.stdout), expected)

    def test_check_reports_success_and_keeps_log(self):
        result = SimpleNamespace(returncode=0, stdout='', stderr='Ran 123 tests in 0.001s\n\nOK\n')
        with patch.object(cops, 'run', return_value=result):
            code, out, _ = self.main('check', '-j1', '--json')
        data = json.loads(out)
        self.assertEqual(code, 0); self.assertTrue(data['passed']); self.assertEqual(data['tests_run'], 123)
        self.assertEqual(data['suite'], 'cops')
        self.assertNotIn('patterns', data)
        self.assertIn('Ran 123', Path(data['log']).read_text())

    def test_check_selects_names_and_rejects_no_matches(self):
        tests = self.root / 'tests'
        tests.mkdir()
        (tests / 'test_example.py').write_text(
            'import sys, unittest\n'
            'class Example(unittest.TestCase):\n'
            '    def test_first(self): pass\n'
            '    def test_second(self): print("FAIL: earlier run")\n'
            '    def test_skip(self):\n'
            '        print("OK (skipped=12)", file=sys.stderr)\n'
            '        self.skipTest("unavailable")\n'
            '    def test_other(self):\n'
            '        """Check a mismatch."""\n'
            '        print("ERROR: sample output", end="", file=sys.stderr)\n'
            '        self.fail("mismatch")\n')
        with patch.object(cops, '__file__', str(self.root / 'cops.py')):
            code, _, err = self.main('23', '*')
            self.assertNotEqual(code, 0)
            self.assertIn('module', err)
            (tests / 'test_unrelated.py').write_text('raise AssertionError("unrelated import")')
            code, out, err = self.main('523', 'example', '-k', 'first', '-k', 'second')
            (tests / 'test_unrelated.py').unlink()
            self.assertEqual(code, 0, err or out)
            data = json.loads(out)
            self.assertEqual(data['tests_run'], 2)
            self.assertEqual(data['module'], 'test_example')
            self.assertEqual(data['patterns'], ['first', 'second'])
            self.assertEqual(data['failures'], [])
            self.assertIn('FAIL: earlier run', Path(data['log']).read_text())
            code, out, err = self.main('23', '-k', '*first')
            self.assertEqual(code, 0, err or out)
            self.assertEqual(len(out.splitlines()), 1)
            self.assertIn('1 COPS test (filtered', out)
            code, out, err = self.main('23', '-k', 'test_skip')
            self.assertEqual(code, 0, err or out)
            self.assertIn('1 skipped', out)
            self.assertIn('Full test log:', out)
            code, out, err = self.main('23', '-k', 'test_other')
            self.assertEqual(code, 1, err or out)
            self.assertNotIn('sample output', out)
            self.assertIn('test_example.py:11 in test_other AssertionError: mismatch', out)
            self.assertIn('test_example.Example.test_other', out)
            self.assertNotIn('Traceback', out)
            self.assertIn('Traceback', Path(out.split('Full test log: ')[1].strip()).read_text())
            code, out, err = self.main('23', '-k', 'missing')
            self.assertNotEqual(code, 0)
            self.assertIn('0 COPS tests', out)
            self.assertIn('Full test log:', out)
            self.assertIn('filtered', out)
            code, _, err = self.main('check', '-k', ' ')
            self.assertNotEqual(code, 0)
            self.assertIn('-k', err)

    def test_check_runs_modules_in_separate_processes(self):
        tests = self.root / 'tests'
        tests.mkdir()
        body = 'import os, time, unittest\nclass Case(unittest.TestCase):\n    def test_{0}(self):\n        {1}\n'
        for name in ('one', 'two'):
            # Each test waits for the other, so they only pass side by side.
            other = 'two' if name == 'one' else 'one'
            (tests / f'test_{name}.py').write_text(body.format(name, (
                f"open({name!r}, 'x').close(); end = time.monotonic() + 20\n"
                f"        while not os.path.exists({other!r}): self.assertLess(time.monotonic(), end); time.sleep(.01)")))
        (tests / 'test_none.py').write_text('')
        with patch.object(cops, '__file__', str(self.root / 'cops.py')):
            code, out, err = self.main('523', '-j2')
            data = json.loads(out)
            self.assertEqual((code, data['tests_run'], data['passed']), (0, 2, True), err or out)
            (tests / 'test_bad.py').write_text(body.format('bad', 'self.fail("mismatch")'))
            for name in ('one', 'two'):
                (self.root / name).unlink()
            code, out, err = self.main('523', '-j4')
            data = json.loads(out)
            self.assertEqual((code, data['tests_run'], data['passed']), (1, 3, False), err or out)
            self.assertEqual(data['failures'], ['test_bad (test_bad.Case.test_bad)'])
            self.assertIn('mismatch', Path(data['log']).read_text())
            (tests / 'test_bad.py').write_text(body.format('slow', 'time.sleep(30)'))
            code, out, _ = self.main('523', '-j2', '--timeout', '1.5')
            self.assertEqual((code, json.loads(out)['timed_out']), (124, True))

    def test_check_failure_stays_short(self):
        log = ('=' * 70 + '\nFAIL: example_test\n' + '-' * 70 + '\n' +
               'trace ' * 4000 + '\nRan 2 tests in 0.1s\nFAILED (failures=1)\n')
        with patch.object(cops, 'run', return_value=SimpleNamespace(returncode=1, stdout='', stderr=log)):
            code, out, err = self.main('check', '-j1')
        self.assertEqual(code, 1); self.assertLess(len(out), 2000); self.assertNotIn('Traceback', err)
        self.assertIn('example_test', out)
        self.assertIn('2 COPS tests', out)

    def test_check_timeout_retains_partial_log(self):
        failure = subprocess.TimeoutExpired(['test'], 1, output=b'partial stdout', stderr=b'partial stderr')
        with patch.object(cops, 'run', side_effect=failure):
            code, out, _ = self.main('check', '-j1', '--json')
        data = json.loads(out)
        self.assertEqual(code, 124); self.assertTrue(data['timed_out'])
        self.assertIn('partial stdout', Path(data['log']).read_text())

    def fake_ssh(self, body):
        directory = self.root / 'bin'; directory.mkdir()
        path = directory / 'ssh'; path.write_text(f'#!{sys.executable}\n' + body); path.chmod(0o755)
        return {**self.env, 'PATH': str(directory) + os.pathsep + os.environ['PATH']}

    def test_deadline_cleans_pipes_after_parent_exit(self):
        pidfile = self.root / 'child.json'
        body = ('import os,subprocess,sys,json\n'
                'child=subprocess.Popen([sys.executable,"-c","import signal,time;signal.signal(signal.SIGTERM,signal.SIG_IGN);time.sleep(30)"])\n'
                f'open({str(pidfile)!r},"w").write(json.dumps({{"pid":child.pid}}))\n')
        env = self.fake_ssh(body)
        start = time.monotonic()
        try:
            result = subprocess.run([*CLI, 'ssh', 'fixture', '--timeout', '.2', '--json', '--', 'true'],
                                    capture_output=True, text=True, timeout=5, env=env)
            self.assertEqual(result.returncode, 124, result.stderr)
            self.assertLess(time.monotonic() - start, 1.5)
            self.assertTrue(json.loads(result.stdout)['timed_out'])
        finally:
            if pidfile.exists():
                try:
                    os.kill(json.loads(pidfile.read_text())['pid'], signal.SIGKILL)
                except ProcessLookupError:
                    pass

    def test_malformed_worker_record_is_a_clean_protocol_error(self):
        env = self.fake_ssh('print(\'{"cops_packet":1}\',flush=True)\n')
        result = subprocess.run([*CLI, 'json', 'get', '/unused', 'status', '--host', 'fixture', '--json'],
                                capture_output=True, text=True, timeout=5, env=env)
        self.assertEqual(result.returncode, 2)
        self.assertNotIn('Traceback', result.stderr)
        self.assertIn('logs:', result.stderr)


if __name__ == '__main__':
    unittest.main()
