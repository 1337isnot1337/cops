from importlib.util import find_spec
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
HAS_BUILTIN_SUBTESTS = find_spec('_pytest') is not None and find_spec('_pytest.subtests') is not None


class AutomaticPytestTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.test = self.root / 'test_example.py'
        self.test.write_text('def test_ok(): pass\n')
        self.logs = self.root / 'logs'
        self.logs.mkdir()
        self.env = {**os.environ, 'PYTHONPATH': str(ROOT / 'src'), 'PYTEST_PLUGINS': 'cops_pytest_agent',
                    'PYTEST_DISABLE_PLUGIN_AUTOLOAD': '1', 'TMPDIR': str(self.logs)}
        self.env.pop('PYTEST_ADDOPTS', None)
        self.env.pop('PYTEST_CURRENT_TEST', None)

    def invoke(self, *args, command=None, stdout=subprocess.PIPE):
        return subprocess.run([*(command or [sys.executable, '-m', 'pytest']), *args],
                              cwd=self.root, env=self.env, stdout=stdout, stderr=subprocess.PIPE,
                              text=True, stdin=subprocess.DEVNULL, timeout=30)

    def test_ordinary_pytest_entrypoints_and_warning_recovery(self):
        commands = [[sys.executable, '-m', 'pytest']]
        if shutil.which('pytest'):
            commands.append(['pytest'])
        for command in commands:
            p = self.invoke('-q', command=command)
            self.assertEqual((p.returncode, p.stdout, p.stderr), (0, '1 passed\n', ''))
        self.assertFalse(list(self.logs.glob('cops-pytest-*')))
        self.test.write_text('def test_warning():\n    import warnings\n    warnings.warn("detail")\n')
        p = self.invoke('-q')
        self.assertEqual(p.returncode, 0, p.stderr)
        summary, location = p.stdout.splitlines()
        self.assertEqual(summary, '1 passed, 1 warning')
        log = Path(location.removeprefix('log '))
        self.assertEqual(log.stat().st_mode & 0o777, 0o600)
        self.assertIn('UserWarning: detail', log.read_text())

    def test_bounded_warning_example_respects_disabled_summary(self):
        self.env['COPS_PYTEST'] = 'warnings'
        self.test.write_text(
            'import warnings\ndef test_two():\n'
            '    warnings.warn("a" * 900 + "\\nsecond line")\n'
            '    warnings.warn("other", DeprecationWarning)\n')
        result = self.invoke('-q')
        self.assertEqual(result.returncode, 0, result.stderr)
        summary, example, location = result.stdout.splitlines()
        self.assertEqual(summary, '1 passed, 2 warnings')
        self.assertLessEqual(len(example), 163)
        self.assertTrue(example.startswith('eg UserWarning: ') and example.endswith('…'))
        self.assertIn('DeprecationWarning: other', Path(location.removeprefix('log ')).read_text())
        quiet = self.invoke('-q', '--disable-warnings')
        self.assertEqual(quiet.returncode, 0, quiet.stderr)
        self.assertNotIn('UserWarning', quiet.stdout)
        self.assertNotIn('eg ', quiet.stdout)

    def test_many_failures_execute_once_and_recover_full_report(self):
        self.test.write_text(
            'from pathlib import Path\nimport pytest\n'
            '@pytest.mark.parametrize("n",range(8))\ndef test_error(n):\n'
            '    with Path("counter").open("a") as f: f.write(".")\n'
            '    print("recover-" + str(n) + "-" + "a"*20000)\n'
            '    assert n < 0, "meaningful reason"\n'
        )
        p = self.invoke('-q', '--tb=short')
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertEqual((self.root / 'counter').read_text(), '.' * 8)
        self.assertIn('test_example.py::test_error[0] test_example.py:7 AssertionError: meaningful reason', p.stdout)
        self.assertIn('+3 more failed reports\n8 failed\n', p.stdout)
        self.assertLess(len(p.stdout), 1600)
        log = Path(p.stdout.splitlines()[-1].removeprefix('log '))
        self.assertEqual(log.stat().st_mode & 0o777, 0o600)
        self.assertIn('recover-7-' + 'a' * 20000, log.read_text())
        self.assertIn('test_error[7]', log.read_text())

    def test_explicit_status_message_keeps_the_child_exception(self):
        trace = (b'Traceback (most recent call last):\n' +
                 b'  File "launch.py", line 1, in run\n    invoke()\n' * 8 +
                 b'  File "child.py", line 9, in send\nValueError: bad field\n')
        self.test.write_text(
            'from subprocess import CompletedProcess\n'
            f'p = CompletedProcess([], 1, stderr={trace!r})\n'
            'def test_exit(): assert p.returncode == 0, p.stderr.decode()\n'
            'def test_other(): assert p.returncode != 1, p.stderr.decode()\n'
            'def test_incomplete(): assert 1 == 0, "Traceback (most recent call last):\\nValueError: no frame"\n'
        )
        result = self.invoke('-q')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn('assert 1 == 0 | child.py:9 in send ValueError: bad field', result.stdout)
        self.assertEqual(result.stdout.count('AssertionError: Traceback'), 2)
        self.assertIn('3 failed', result.stdout)
        log = Path(result.stdout.splitlines()[-1].removeprefix('log '))
        self.assertIn('File "launch.py"', log.read_text())

    def test_disabled_logging_plugin_preserves_success(self):
        (self.root / 'test_example.py').write_text('def test_one(): pass\n')
        result = self.invoke('-q', '-p', 'no:logging')
        self.assertEqual((result.returncode, result.stdout), (0, '1 passed\n'), result.stderr)

    def test_plain_pipe_keeps_pytest_verbosity_and_project_skip_reason(self):
        (self.root / 'pytest.ini').write_text('[pytest]\naddopts = -rsfE --tb=short\n')
        self.test.write_text('def test_ok(pytestconfig): assert pytestconfig.option.verbose == 0\n')
        result = self.invoke()
        self.assertEqual((result.returncode, result.stdout), (0, '1 passed\n'), result.stderr)
        self.test.write_text('import pytest\ndef test_s(): pytest.skip("requires mount")\n')
        for flags in ((), ('-q',)):
            p = self.invoke(*flags)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIn('SKIPPED', p.stdout)
            self.assertIn('requires mount', p.stdout)
            self.assertNotIn('log /', p.stdout)
        self.test.write_text('def test_a(): raise RuntimeError("broken")\n')
        p = self.invoke()
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertIn('RuntimeError: broken', p.stdout)
        log = Path(p.stdout.splitlines()[-1].removeprefix('log '))
        self.assertIn('test session starts', log.read_text())
        self.assertIn('FAILURES', log.read_text())
        self.assertIn('FAILURES', self.invoke('-rsfE').stdout)
        self.env['PYTEST_ADDOPTS'] = '-rsfE'
        self.assertIn('FAILURES', self.invoke().stdout)

    def test_plain_pipe_preserves_custom_messages(self):
        self.assertIn('test session starts', self.invoke('-v').stdout)
        conf = self.root / 'conftest.py'
        conf.write_text('def pytest_report_header(config): return "project header"\n')
        self.assertIn('project header', self.invoke().stdout)
        self.test.write_text('def test_fail(): assert False\n')
        self.assertIn('project header', self.invoke().stdout)
        self.test.write_text('def test_ok(): pass\n')
        conf.write_text('def pytest_sessionstart(session):\n'
                        '    session.config.pluginmanager.getplugin("terminalreporter").write_line("===")\n')
        self.assertIn('===', self.invoke().stdout.splitlines())

    def test_explicit_modes_and_file_redirection(self):
        for flags, pattern in [
            (['--collect-only'], 'test_example.py::test_ok'),
            (['--durations=1'], 'slowest'),
            (['--tb=long'], '100%'),
            (['-s'], '1 passed in'),
            (['-p', 'no:cops_pytest_agent'], '100%'),
        ]:
            with self.subTest(flags=flags):
                p = self.invoke('-q', *flags)
                self.assertEqual(p.returncode, 0, p.stderr)
                self.assertIn(pattern, p.stdout)
        with (self.root / 'actual.log').open('w') as stream:
            p = self.invoke('-q', stdout=stream)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn('100%', (self.root / 'actual.log').read_text())
        self.assertFalse(list(self.logs.glob('cops-pytest-*')))

    def test_custom_reporters_and_ordinary_non_test_errors(self):
        (self.root / 'conftest.py').write_text(
            'def pytest_terminal_summary(terminalreporter): terminalreporter.write_line("CUSTOM DETAILS")\n'
        )
        p = self.invoke('-q')
        self.assertIn('CUSTOM DETAILS', p.stdout)
        self.assertIn('100%', p.stdout)
        (self.root / 'conftest.py').write_text(
            'def pytest_sessionstart(session):\n'
            '    session.config.pluginmanager.getplugin("terminalreporter").write_line("SETUP DETAILS")\n'
        )
        p = self.invoke('-q')
        self.assertIn('SETUP DETAILS', p.stdout)
        (self.root / 'conftest.py').unlink()
        p = self.invoke('-q', '-k', 'nothing')
        self.assertEqual(p.returncode, 5)
        self.assertIn('1 deselected', p.stdout)
        p = self.invoke('-q', '--not-a-real-option')
        self.assertEqual(p.returncode, 4)
        self.assertIn('--not-a-real-option', p.stderr)
        self.assertFalse(list(self.logs.glob('cops-pytest-*')))

    @unittest.skipUnless(HAS_BUILTIN_SUBTESTS, 'requires built-in pytest subtests')
    def test_builtin_unittest_subtests_and_custom_output(self):
        self.test.write_text(
            'import unittest\nclass Example(unittest.TestCase):\n'
            '    def test_parts(self):\n'
            '        for n in range(4):\n'
            '            with self.subTest(n=n): self.assertTrue(True)\n'
        )
        p = self.invoke('-q')
        self.assertEqual((p.returncode, p.stdout), (0, '1 passed, 4 subtests passed\n'), p.stderr)
        (self.root / 'conftest.py').write_text(
            'def pytest_sessionstart(session):\n'
            '    session.config.pluginmanager.getplugin("terminalreporter").write_line("u")\n'
        )
        p = self.invoke('-q')
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn('u', p.stdout.splitlines())
        self.assertIn('100%', p.stdout)
        self.assertFalse(list(self.logs.glob('cops-pytest-*')))

    @unittest.skipUnless(HAS_BUILTIN_SUBTESTS, 'requires built-in pytest subtests')
    def test_repeated_subtest_diagnoses_leave_room_for_other_failures(self):
        self.test.write_text(
            'import unittest\nclass Example(unittest.TestCase):\n'
            '    def test_a(self):\n'
            '        for n in range(6):\n'
            '            with self.subTest(n=n): self.fail("same reason")\n'
            '    def test_b(self): self.fail("different reason")\n'
        )
        p = self.invoke('-q')
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertEqual(p.stdout.count('AssertionError: same reason'), 1)
        self.assertIn('different reason', p.stdout)
        self.assertIn('6x ', p.stdout)
        log = Path(p.stdout.splitlines()[-1].removeprefix('log '))
        for n in range(6):
            self.assertIn(f'SUBFAILED(n={n})', log.read_text())
        import json
        p = self.invoke('526', '-q', command=[sys.executable, str(ROOT / 'cops.py')])
        self.assertEqual(p.returncode, 1, p.stderr)
        result = json.loads(p.stdout)
        self.addCleanup(Path(result['log']).unlink, missing_ok=True)
        reported = result['failures']
        self.assertTrue(all('reports' not in f for f in reported))
        self.assertEqual(result['omitted'], 5)
        self.assertEqual(sum('AssertionError: same reason' in f['message'] for f in reported), 1)
        self.assertTrue(any('different reason' in f['message'] for f in reported))
        # ID 26 counts the six failed subtest events and the failing second
        # method. Pytest's terminal formatter synthesizes another parent failure.
        self.assertEqual(len(reported) + result['omitted'], 7)
        self.assertTrue(all({'node', 'phase', 'location', 'message'} <= f.keys() for f in reported))

    def test_parametrized_failures_leave_space_for_later_diagnoses(self):
        self.test.write_text(
            'import pytest\n'
            '@pytest.mark.parametrize("n", range(8))\n'
            'def test_alpha(n): raise ValueError("first")\n'
            'def test_beta(): raise RuntimeError("second")\n'
            'def test_gamma(): raise KeyError("third")\n'
            'def test_delta(): raise IndexError("fourth")\n'
            'def test_epsilon(): raise OSError("fifth")\n'
            'def test_zeta(): raise LookupError("sixth")\n'
        )
        for prefix in ([], [sys.executable, str(ROOT / 'cops.py'), '26']):
            with self.subTest(prefix=prefix):
                result = self.invoke('-q', command=prefix or None)
                self.assertEqual(result.returncode, 1)
                self.assertIn('8x test_example.py::test_alpha[0] test_example.py:3', result.stdout)
                self.assertIn('RuntimeError: second', result.stdout)
                self.assertIn('OSError: fifth', result.stdout)
                self.assertNotIn('LookupError: sixth', result.stdout)
                self.assertIn('+1 more failed reports', result.stdout)
                path = Path(result.stdout.splitlines()[-1].removeprefix('log '))
                self.addCleanup(path.unlink, missing_ok=True)
                self.assertIn('LookupError: sixth', path.read_text())

    def test_explicit_numeric_cops_wrapper_preserves_its_own_log(self):
        self.test.write_text('def test_fail():\n    print("raw sentinel")\n    assert False\n')
        p = self.invoke('526', '-q', command=[sys.executable, str(ROOT / 'cops.py')])
        self.assertEqual(p.returncode, 1, p.stderr)
        import json
        result = json.loads(p.stdout)
        log = Path(result['log'])
        self.addCleanup(log.unlink, missing_ok=True)
        self.assertIn('raw sentinel', log.read_text())
        self.assertIn('100%', log.read_text())
        self.assertEqual(len(result['failures']), 1)
