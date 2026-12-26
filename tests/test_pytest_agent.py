from importlib.util import find_spec
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
HAS_BUILTIN_SUBTESTS = find_spec('_pytest') is not None and find_spec('_pytest.subtests') is not None


@unittest.skipUnless(find_spec('pytest'), 'pytest is optional')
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

    def test_quiet_check_keeps_counts_with_warning_examples(self):
        self.test.write_text(
            'import warnings\ndef test_two():\n'
            '    warnings.warn("private example")\n'
            '    warnings.warn("another example", DeprecationWarning)\n')
        commands = [[sys.executable, ROOT / 'cops.py']]
        if (ROOT / 'build/cops').is_file():
            commands.append([ROOT / 'build/cops'])
        for cli in commands:
            for mode in ('warnings', 'detail'):
                with self.subTest(cli=cli, mode=mode):
                    self.env['COPS_PYTEST'] = mode
                    p = self.invoke('-q', command=[*cli, '53', sys.executable, '-m', 'pytest'])
                    self.assertEqual(p.returncode, 0, p.stderr)
                    self.assertEqual(p.stdout, 'ok (1 passed, 2 warnings)\n')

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

    def test_fixture_errors_survive_a_full_page_of_failures(self):
        self.test.write_text(
            'import pytest\n'
            '@pytest.mark.parametrize("n", range(6))\n'
            'def test_bad(n): assert n < 0, f"bad {n}"\n'
            '@pytest.fixture\n'
            'def missing(): raise RuntimeError("missing data")\n'
            '@pytest.fixture\n'
            'def cleanup():\n'
            '    yield\n'
            '    raise RuntimeError("cleanup failed")\n'
            'def test_open(missing): pass\n'
            'def test_close(cleanup): pass\n'
        )
        p = self.invoke('-q')
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertIn('test_bad[0]', p.stdout)
        self.assertIn('setup test_example.py::test_open', p.stdout)
        self.assertIn('RuntimeError: missing data', p.stdout)
        self.assertIn('teardown test_example.py::test_close', p.stdout)
        self.assertIn('RuntimeError: cleanup failed', p.stdout)
        self.assertIn('+3 more failed reports', p.stdout)
        self.assertIn('test_bad[5]', Path(p.stdout.splitlines()[-1].removeprefix('log ')).read_text())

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
            self.assertNotIn('short test summary info', p.stdout)
            self.assertNotIn(' in ', p.stdout)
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

    def test_project_reasons_survive_compact_failure_and_full_log(self):
        (self.root / 'pytest.ini').write_text('[pytest]\naddopts = -ra --color=yes\n')
        self.test.write_text(
            'import pytest\n'
            '@pytest.mark.parametrize("x", range(4))\n'
            'def test_skip(x): pytest.skip("needs network")\n'
            '@pytest.mark.xfail(reason="waiting for fix")\ndef test_later(): assert False\n'
            '@pytest.mark.xfail(reason="works here")\ndef test_now(): pass\n'
            'def test_bad(): print("SKIPPED [9] fake"); assert 1 == 2\n')
        for flags in ((), ('-q',)):
            p = self.invoke(*flags)
            self.assertEqual(p.returncode, 1, p.stderr)
            self.assertIn('test_bad test_example.py:8 assert 1 == 2', p.stdout)
            for row in ('SKIPPED [4] test_example.py:3: needs network',
                        'XFAIL test_example.py::test_later - waiting for fix',
                        'XPASS test_example.py::test_now - works here'):
                self.assertEqual(p.stdout.count(row), 1, p.stdout)
            self.assertIn('1 failed, 4 skipped, 1 xfailed, 1 xpassed\n', p.stdout)
            self.assertNotIn('fake', p.stdout)
            log = Path(p.stdout.splitlines()[-1].removeprefix('log ')).read_text()
            self.assertIn('SKIPPED [9] fake', log)
            self.assertIn('short test summary info', log)
            self.assertIn('needs network', log)
        for flags, env in ((('-ra',), ''), ((), '-rs')):
            self.env['PYTEST_ADDOPTS'] = env
            full = self.invoke(*flags)
            self.assertIn('short test summary info', full.stdout)
            self.assertIn('SKIPPED [9] fake', full.stdout)

    def test_unrecognized_multiline_reason_keeps_original_report(self):
        (self.root / 'pytest.ini').write_text('[pytest]\naddopts = -ra\n')
        for reason in ('first\nsecond', 'first\nFAILED during setup', 'first\nERROR in fixture'):
            self.test.write_text(f'import pytest\ndef test_skip(): pytest.skip({reason!r})\n'
                                 'def test_bad(): assert False\n')
            p = self.invoke('-q')
            self.assertEqual(p.returncode, 1, p.stderr)
            self.assertIn(reason, p.stdout)
            self.assertIn('short test summary info', p.stdout)

    def test_only_the_final_pytest_footer_supplies_reasons(self):
        (self.root / 'pytest.ini').write_text('[pytest]\naddopts = -ra\n')
        self.test.write_text(
            'import pytest\ndef test_skip(): pytest.skip("actual reason")\n'
            'def test_bad():\n'
            '    print("x" * 100000)\n'
            '    print("===== short test summary info =====")\n'
            '    print("SKIPPED [1] fake:1: copied reason")\n'
            '    print("1 failed, 1 skipped in 0.01s")\n'
            '    assert False\n')
        p = self.invoke('-q')
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertIn('SKIPPED [1] test_example.py:2: actual reason', p.stdout)
        self.assertNotIn('copied reason', p.stdout)
        log = Path(p.stdout.splitlines()[-1].removeprefix('log ')).read_text()
        self.assertIn('copied reason', log)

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
    def test_skipped_and_xfailed_subtest_progress(self):
        self.test.write_text(
            'import pytest\ndef test_parts(subtests):\n'
            '    with subtests.test(n=1): pytest.skip("missing")\n'
            '    with subtests.test(n=2): pytest.xfail("later")\n'
        )
        p = self.invoke('-q')
        self.assertEqual((p.returncode, p.stdout), (0, '1 passed, 1 skipped, 1 xfailed\n'), p.stderr)
        self.test.write_text(
            'import pytest\ndef test_skip(): pytest.skip("missing")\n'
            'def test_later(): pytest.xfail("later")\n'
        )
        (self.root / 'conftest.py').write_text(
            'def pytest_sessionstart(session):\n'
            '    session.config.pluginmanager.getplugin("terminalreporter").write_line("-y")\n'
        )
        p = self.invoke('-q')
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn('-y', p.stdout.splitlines())
        self.assertIn('100%', p.stdout)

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
        self.assertIn('test_example.py:5 AssertionError: same reason', p.stdout)
        self.assertIn('test_example.py:6 AssertionError: different reason', p.stdout)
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
        self.assertEqual([f['location'] for f in reported], ['test_example.py:5', 'test_example.py:6'])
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
                self.assertIn('8x test_example.py::test_alpha[0] [1] [2] [3] [4] [5] [6] [7] test_example.py:3',
                              result.stdout)
                self.assertEqual(result.stdout.count('ValueError: first'), 1)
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

    def test_project_addopts_compacted_while_explicit_cli_preserved(self):
        (self.root / 'pytest.ini').write_text('[pytest]\naddopts = -v -ra --durations=5 --color=yes\n')
        self.test.write_text('def test_a(): pass\ndef test_b(): pass\n')
        p = self.invoke()
        self.assertEqual((p.returncode, p.stdout), (0, '2 passed\n'), p.stderr)
        self.assertIn('PASSED', self.invoke('-v').stdout)
        self.assertIn('slowest', self.invoke('--durations=2').stdout)
        self.assertIn('100%', self.invoke('--color=yes').stdout)
        pk = self.invoke('-k', 'test_a')
        self.assertEqual(pk.returncode, 0, pk.stderr)
        self.assertEqual(pk.stdout, '1 passed, 1 deselected\n')

    def test_optin_switch_and_explicit_report_without_autoload(self):
        self.env['PYTEST_PLUGINS'] = 'cops_pytest_optin'
        self.env.pop('COPS_PYTEST', None)
        for mode, args, expected in ((None, (), 'test session starts'),
                                     ('0', (), 'test session starts'),
                                     ('1', (), '1 passed\n'),
                                     ('1', ('-o', 'addopts=-v'), 'PASSED')):
            with self.subTest(mode=mode, args=args):
                if mode is not None:
                    self.env['COPS_PYTEST'] = mode
                run = self.invoke(*args)
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertIn(expected, run.stdout)

    def test_only_effective_addopts_override_requests_a_report(self):
        (self.root / 'pytest.ini').write_text('[pytest]\naddopts = -v\n')
        for args, env, expected in (
                (('-o', 'addopts=--durations=1'), '', 'slowest'),
                (('-oaddopts=-v',), '', 'PASSED'),
                (('--override-ini', 'addopts=-v'), '-o addopts=', 'PASSED'),
                ((), '--override-ini=addopts=--durations=1', 'slowest'),
                (('--override-ini=addopts=',), '-o addopts=-v', '1 passed\n'),
                (('-k', 'test_ok or -v', '-o', 'markers=example: addopts=-v'), '', '1 passed\n')):
            with self.subTest(args=args, env=env):
                self.env['PYTEST_ADDOPTS'] = env
                p = self.invoke(*args)
                self.assertEqual(p.returncode, 0, p.stderr)
                self.assertIn(expected, p.stdout)

    def test_only_effective_verbosity_overrides_request_details(self):
        from pytest import Config
        if not hasattr(Config, 'get_verbosity'):
            self.skipTest('requires per-feature verbosity')
        self.test.write_text('def test_fail(): assert list(range(100)) == list(range(101))\n')
        for args, detail in (
                (('-o', 'verbosity_assertions=2'), 'Full diff'),
                (('--override-ini=verbosity_test_cases=2',), 'test_fail FAILED')):
            with self.subTest(args=args):
                p = self.invoke('-q', *args)
                self.assertEqual(p.returncode, 1, p.stderr)
                self.assertIn(detail, p.stdout)
        self.test.write_text('def test_ok(): pass\n')
        (self.root / 'pytest.ini').write_text('[pytest]\nverbosity_assertions = 2\n')
        self.assertEqual(self.invoke('-q').stdout, '1 passed\n')
        self.env['PYTEST_ADDOPTS'] = '-o verbosity_assertions=2'
        self.assertEqual(self.invoke('-q', '-o', 'verbosity_assertions=0').stdout, '1 passed\n')

    def test_explicit_options_in_every_pytest_argument_form_keep_full_report(self):
        (self.root / 'pytest.ini').write_text('[pytest]\naddopts = -ra\n')
        self.test.write_text(
            'import pytest\ndef test_ok(): pass\ndef test_fail(): assert 1 == 2\n'
            '@pytest.mark.xfail(reason="loose")\ndef test_xpass(): pass\n')
        compact = self.invoke('-o', 'addopts=')
        self.assertEqual(compact.returncode, 1, compact.stderr)
        self.assertNotIn('XPASS', compact.stdout)
        # A project -ra asked for the xpass reason.
        self.assertIn('XPASS', self.invoke().stdout)
        self.test.write_text('def test_ok(): pass\ndef test_fail(): assert 1 == 2\n')
        (self.root / 'args.txt').write_text('-v\n')
        for args, addopts in ((('--report-chars=a', '-o', 'addopts='), ''),
                              (('--report-chars', 'a', '-o', 'addopts='), ''),
                              (('-o', 'addopts=', '--', 'test_example.py'), '-v'),
                              (('-o', 'addopts=', '@args.txt'), '')):
            with self.subTest(args=args, addopts=addopts):
                self.env['PYTEST_ADDOPTS'] = addopts
                p = self.invoke(*args)
                if p.returncode == 4:
                    self.skipTest(f'this pytest lacks the argument form: {p.stderr.strip()[:80]}')
                self.assertEqual(p.returncode, 1, p.stderr)
                self.assertIn('FAILURES', p.stdout)

    def test_detail_mode_duration_grouped_warnings_and_caller_breadcrumbs(self):
        self.env['COPS_PYTEST'] = 'detail'
        (self.root / 'helper.py').write_text('def boom(x):\n    raise ValueError(f"bad={x}")\n')
        self.test.write_text(
            'import warnings\n'
            'def test_w():\n'
            '    for code in ("E411", "E410", "E410", "E410", "E410"):\n'
            '        warnings.warn("a" * 768 + " code=" + code)\n'
        )
        p = self.invoke('-q', '-W', 'always')
        self.assertEqual(p.returncode, 0, p.stderr)
        lines = p.stdout.splitlines()
        self.assertRegex(lines[0], r'^1 passed, 5 warnings in [\d.]+s$')
        self.assertRegex(lines[1], r'^warn 4x UserWarning: a+…a+ code=E410$')
        self.assertRegex(lines[2], r'^warn UserWarning: a+…a+ code=E411$')
        self.assertLessEqual(len(lines[1]), len('warn 4x ') + 160)
        self.assertTrue(lines[3].startswith('log '))
        self.test.write_text(
            'import helper\n'
            'def check(a, b):\n'
            '    assert a == b\n'
            'def test_diff():\n'
            '    check({"a": 1, "b": 2}, {"a": 1, "b": 99})\n'
            'def test_err():\n'
            '    helper.boom(-7)\n'
        )
        pf = self.invoke('-q')
        self.assertEqual(pf.returncode, 1, pf.stderr)
        self.assertIn('(via test_example.py:5)', pf.stdout)
        self.assertIn('(via test_example.py:7)', pf.stdout)
        self.assertNotIn('Use -v to get more diff', pf.stdout)
        self.assertIn("{'b': 2} != {'b': 99}", pf.stdout)
        self.assertIn('ValueError: bad=-7', pf.stdout)

    def test_claude_code_capture_file_compacts_while_explicit_redirect_stays_full(self):
        self.env['PYTEST_PLUGINS'] = 'cops_pytest_optin'
        self.env['CLAUDECODE'] = '1'
        self.env['CLAUDE_CODE_SESSION_ID'] = 'test-sid-123'
        self.test.write_text('def test_ok(): assert True\n')
        tasks_dir = self.root / 'test-sid-123' / 'tasks'
        tasks_dir.mkdir(parents=True)
        capture = tasks_dir / 'b1.output'
        for mode, pattern in [('detail', r'^1 passed in [\d.]+s$'), ('1', r'^1 passed$')]:
            self.env['COPS_PYTEST'] = mode
            with self.subTest(mode=mode):
                with capture.open('wb') as out:
                    run = self.invoke(stdout=out)
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertRegex(capture.read_text().strip(), pattern)
        for redirect in (self.root / 'report.txt', tasks_dir / 'report.txt'):
            with self.subTest(path=redirect):
                with redirect.open('wb') as out:
                    run = self.invoke(stdout=out)
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertIn('test session starts', redirect.read_text())

    def test_antigravity_pty_compacts_while_human_pty_stays_full(self):
        import pty
        self.test.write_text('def test_ok(): assert True\n')
        # agy's run_command PTY has TERM=dumb. A terminal opened from it sets its own TERM.
        for agy_id, term, expect_compact in (('conv-abc', 'dumb', True), ('', 'dumb', False),
                                             ('conv-abc', 'xterm-256color', False)):
            with self.subTest(agy=bool(agy_id), term=term):
                env = dict(self.env, COPS_PYTEST='detail', TERM=term)
                if agy_id:
                    env['ANTIGRAVITY_CONVERSATION_ID'] = agy_id
                else:
                    env.pop('ANTIGRAVITY_CONVERSATION_ID', None)
                master, slave = pty.openpty()
                try:
                    proc = subprocess.Popen(
                        [sys.executable, '-m', 'pytest'],
                        cwd=self.root, env=env, stdin=subprocess.DEVNULL, stdout=slave, stderr=slave,
                    )
                    os.close(slave)
                    chunks = []
                    while True:
                        try:
                            data = os.read(master, 4096)
                        except OSError:
                            break
                        if not data:
                            break
                        chunks.append(data)
                    proc.wait(timeout=30)
                finally:
                    os.close(master)
                text = b''.join(chunks).decode('utf-8', 'replace')
                self.assertEqual(proc.returncode, 0, text)
                if expect_compact:
                    self.assertRegex(text.strip(), r'^1 passed in [\d.]+s$')
                else:
                    self.assertIn('test session starts', text)

    def test_quiet_and_no_header_with_header_plugin_and_collection_skip(self):
        self.env['COPS_PYTEST'] = 'detail'
        # Simulate a plugin (such as hypothesis) that registers pytest_report_header.
        # Under -q or --no-header pytest never invokes pytest_report_header, so
        # compaction must still trigger instead of treating progress dots as a custom header.
        (self.root / 'conftest.py').write_text(
            'def pytest_report_header(config): return "custom project header"\n'
        )
        self.test.write_text('def test_a(): assert True\ndef test_b(): assert True\n')
        # Normal mode still preserves the genuine custom header.
        p_norm = self.invoke()
        self.assertEqual(p_norm.returncode, 0, p_norm.stderr)
        self.assertIn('custom project header', p_norm.stdout)
        # -q and --no-header suppress headers in pytest itself, so they compact cleanly.
        for flag in ('-q', '--no-header'):
            with self.subTest(flag=flag):
                p = self.invoke(flag)
                self.assertEqual(p.returncode, 0, p.stderr)
                self.assertRegex(p.stdout.strip(), r'^2 passed in [\d.]+s$')
        # Failing -q run with a header plugin also compacts instead of dumping raw tracebacks.
        self.test.write_text('def test_fail(): assert 1 == 2, "mismatch"\n')
        p_fail = self.invoke('-q')
        self.assertEqual(p_fail.returncode, 1, p_fail.stderr)
        self.assertIn('AssertionError: mismatch', p_fail.stdout)
        self.assertNotIn('FAILURES', p_fail.stdout)
        log = Path(p_fail.stdout.splitlines()[-1].removeprefix('log '))
        self.addCleanup(log.unlink, missing_ok=True)
        self.assertIn('FAILURES', log.read_text())
        # Module-level pytest.skip during collection emits `collected N items / 1 skipped`.
        (self.root / 'conftest.py').unlink()
        (self.root / 'test_modskip.py').write_text('import pytest\npytest.skip("opt dep", allow_module_level=True)\n')
        self.test.write_text('def test_ok(): pass\n')
        p_skip = self.invoke()
        self.assertEqual(p_skip.returncode, 0, p_skip.stderr)
        self.assertRegex(p_skip.stdout.strip(), r'^1 passed, 1 skipped in [\d.]+s$')

    def test_compacted_flag_distinguishes_actual_compaction_from_bailout(self):
        self.env['COPS_PYTEST'] = 'detail'
        self.env['PYTHONPATH'] += os.pathsep + str(ROOT / 'benchmarks')
        self.env['PYTEST_PLUGINS'] += ',pytest_observer'
        receipts = self.root / 'receipts'
        receipts.mkdir()

        def receipt():
            path, = receipts.iterdir()
            data = json.loads(path.read_text())
            path.unlink()
            return data['compact']

        marker = self.root / 'compacted.txt'
        (self.root / 'conftest.py').write_text(
            'from pathlib import Path\n'
            'import pytest_observer\n'
            f'pytest_observer.RECEIPTS = Path({str(receipts)!r})\n'
            'def pytest_report_header(config): return "custom header"\n'
            'def pytest_unconfigure(config):\n'
            f'    Path({str(marker)!r}).write_text('
            'f"{getattr(config, \'_cops_agent_compact\', False)}:{getattr(config, \'_cops_agent_compacted\', False)}")\n'
        )
        p_bail = self.invoke()
        self.assertEqual(p_bail.returncode, 0, p_bail.stderr)
        self.assertEqual(marker.read_text(), 'True:False')
        self.assertFalse(receipt())
        p_ok = self.invoke('-q')
        self.assertEqual(p_ok.returncode, 0, p_ok.stderr)
        self.assertEqual(marker.read_text(), 'True:True')
        self.assertTrue(receipt())

    def test_long_messages_group_before_truncation(self):
        self.test.write_text(
            'import pytest\n'
            '@pytest.mark.parametrize("reason", ["TIMEOUT", "TIMEOUT", "DENIED"], ids=["a", "b", "c"])\n'
            'def test_long(reason):\n'
            '    raise ValueError("x" * 400 + reason)\n')
        p = self.invoke('-q')
        self.assertEqual(p.returncode, 1, p.stderr)
        lines = p.stdout.splitlines()
        self.assertTrue(lines[0].startswith('2x test_example.py::test_long[a]'), p.stdout)
        self.assertTrue(lines[0].endswith('TIMEOUT'), p.stdout)
        self.assertIn('test_long[c]', lines[1])
        self.assertTrue(lines[1].endswith('DENIED'), p.stdout)

    def test_shared_helper_callers_stay_grouped_and_distinct_failures_visible(self):
        self.test.write_text(
            'def check(x):\n    assert x == 0, "nonzero"\n'
            + ''.join(f'def test_h{i}():\n    check(1)\n' for i in range(8))
            + ''.join(f'def test_d{i}():\n    assert {i} == -1\n' for i in range(4)))
        p = self.invoke('-q')
        self.assertEqual(p.returncode, 1, p.stderr)
        lines = p.stdout.splitlines()
        self.assertTrue(lines[0].startswith('8x test_example.py::test_h0 '), p.stdout)
        self.assertIn('test_example.py:2 AssertionError', lines[0])
        for i in range(8):
            self.assertEqual(lines[0].count(f'test_h{i}'), 1)
        self.assertNotIn('(via', lines[0])
        for i in range(4):
            self.assertIn(f'assert {i} == -1', p.stdout)
        self.assertNotIn('more failed reports', p.stdout)

    def test_same_error_at_several_lines_is_printed_once(self):
        self.test.write_text(
            'import pytest\n'
            'def load(path, *, strict): pass\n'
            'def test_a(): load("a")\n'
            'def test_other(): raise ValueError("different bug")\n'
            '@pytest.mark.parametrize("n", range(2))\n'
            'def test_b(n): load("b")\n'
            '@pytest.fixture\n'
            'def data(): load("c")\n'
            'def test_c(data): pass\n')
        setup, repeated = 'setup test_c test_example.py:8', '2x test_b[0] [1] test_example.py:6'
        # The reporter alternates failures with fixture errors. 26 keeps run order.
        for prefix, others in ((None, (setup, repeated)),
                               ([sys.executable, str(ROOT / 'cops.py'), '26'], (repeated, setup))):
            with self.subTest(prefix=prefix):
                p = self.invoke('-q', command=prefix)
                self.assertEqual(p.returncode, 1, p.stderr)
                rows = p.stdout.splitlines()
                log = Path(rows[-1].removeprefix('log '))
                self.addCleanup(log.unlink, missing_ok=True)
                error = "TypeError: load() missing 1 required keyword-only argument: 'strict'"
                self.assertEqual(rows[:-2], [
                    ', '.join(('test_example.py::test_a test_example.py:3', *others)) + ' ' + error,
                    'test_example.py::test_other test_example.py:4 ValueError: different bug'])
                self.assertTrue(rows[-2].startswith('4 failed, 1 error'), p.stdout)
                self.assertIn('test_c', log.read_text())

    def test_mixed_location_shares_only_exact_diagnoses_across_phases(self):
        self.test.write_text(
            'import pytest\n'
            'def message(code): return "a" * 300 + code + "b" * 100\n'
            '@pytest.mark.parametrize("code", ["timeout", "timeout", "denied"], ids=["a", "b", "c"])\n'
            'def test_fetch(code): raise ValueError(message(code))\n'
            '@pytest.fixture\n'
            'def data(): raise ValueError(message("timeout"))\n'
            'def test_use(data): pass\n')
        p = self.invoke('-q')
        self.assertEqual(p.returncode, 1, p.stderr)
        rows = p.stdout.splitlines()
        self.assertEqual(len(rows), 4, p.stdout)
        self.assertTrue(rows[0].startswith('2x test_example.py::test_fetch[a] [b] test_example.py:4, '
                                          'setup test_use test_example.py:6 ValueError: a'), p.stdout)
        self.assertTrue(rows[1].startswith('test_example.py::test_fetch[c] test_example.py:4 ValueError: a'), p.stdout)
        self.assertEqual(rows[2], '3 failed, 1 error')
        log = Path(rows[3].removeprefix('log ')).read_text()
        for code in ('timeout', 'denied'):
            self.assertIn('a' * 300 + code + 'b' * 100, log)

    def test_cheap_repeated_diagnosis_does_not_duplicate_an_expensive_location(self):
        filename = 'test_' + 'x0192a9f_' * 10 + '.py'
        self.test = self.test.rename(self.root / filename)
        self.test.write_text(
            'import pytest\n'
            '@pytest.mark.parametrize("n", [1, 2])\n'
            'def test_alpha(n): raise ValueError("a" * 300 if n == 1 else "other")\n'
            'def test_beta(): raise ValueError("a" * 300)\n')
        p = self.invoke('-q')
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertEqual(p.stdout.count(filename + ':3'), 1, p.stdout)
        self.assertIn('  test_alpha[2] ValueError: other', p.stdout)

    def test_mixed_location_keeps_indentation_when_shorter(self):
        self.test.write_text(
            'import pytest\n'
            '@pytest.mark.parametrize("n", [1, 2])\n'
            'def test_alpha(n): raise KeyError(n)\n'
            'def test_beta(): raise KeyError(1)\n')
        p = self.invoke('-q')
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertEqual(p.stdout.splitlines()[:-2], [
            'test_example.py::test_alpha[1] test_example.py:3 KeyError: 1',
            '  test_alpha[2] KeyError: 2',
            'test_example.py::test_beta test_example.py:4 KeyError: 1'])

    def test_repeated_error_across_lines_leaves_room_for_a_distinct_diagnosis(self):
        self.test.write_text(''.join(f'def test_{i}(): raise ValueError("same")\n' for i in range(5))
                             + 'def test_last(): raise RuntimeError("other")\n')
        p = self.invoke('-q')
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertEqual(p.stdout.count('ValueError: same'), 1)
        self.assertIn('test_last test_example.py:6 RuntimeError: other', p.stdout)
        self.assertIn('+1 more fail', p.stdout)
        self.assertIn('6 failed', p.stdout)

    def test_errors_that_only_look_alike_after_clipping_stay_separate(self):
        self.test.write_text(''.join(
            f'def test_{code}(): raise ValueError("a" * 300 + "{code}" + "b" * 100)\n'
            for code in ('timeout', 'denied')))
        p = self.invoke('-q')
        self.assertEqual(p.returncode, 1, p.stderr)
        rows = p.stdout.splitlines()[:-2]
        self.assertEqual(len(rows), 2, p.stdout)
        for number, (row, code) in enumerate(zip(rows, ('timeout', 'denied')), 1):
            self.assertTrue(row.startswith(f'test_example.py::test_{code} test_example.py:{number} ValueError: a'), row)

    def test_shared_error_keeps_each_caller(self):
        self.test.write_text(
            'def first(): raise LookupError("no rows")\n'
            'def second(): raise LookupError("no rows")\n'
            'def test_a(): first()\n'
            'def test_b(): second()\n')
        p = self.invoke('-q')
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertEqual(p.stdout.splitlines()[0],
                         'test_example.py::test_a test_example.py:1 (via test_example.py:3), '
                         'test_b test_example.py:2 (via test_example.py:4) LookupError: no rows')

    def test_rows_below_a_shared_location_omit_only_a_repeated_file(self):
        (self.root / 'helper.py').write_text('def check(n):\n    raise ValueError(f"bad {n}")\n')
        for path, numbers in ((self.test, (1, 2)), (self.root / 'test_other.py', (3, 4))):
            path.write_text('from helper import check\n' + ''.join(f'def test_{n}(): check({n})\n' for n in numbers))
        p = self.invoke('-q')
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertEqual(p.stdout.splitlines()[:-2], [
            'test_example.py::test_1 helper.py:2 (via test_example.py:2) ValueError: bad 1',
            '  test_2 (via test_example.py:3) ValueError: bad 2',
            '  test_other.py::test_3 (via test_other.py:2) ValueError: bad 3',
            '  test_4 (via test_other.py:3) ValueError: bad 4'])

    def test_same_import_error_in_several_files_is_printed_once(self):
        (self.root / 'helper.py').write_text('')
        self.test.write_text('from helper import gone\n')
        (self.root / 'test_other.py').write_text('import sys\nfrom helper import gone\n')
        p = self.invoke('-q')
        self.assertEqual(p.returncode, 2, p.stderr)
        rows = p.stdout.splitlines()
        self.assertEqual(len(rows), 3, p.stdout)
        self.assertTrue(rows[0].startswith(
            "test_example.py:1, test_other.py:2 ImportError: cannot import name 'gone' from 'helper'"), p.stdout)
        self.assertEqual(rows[1], '2 errors')

    def test_explicit_verbosity_option_keeps_full_report(self):
        p = self.invoke('--verbosity=2')
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn('test_example.py::test_ok PASSED', p.stdout)
        p = self.invoke('--verbosity', '1')
        self.assertIn('test_example.py::test_ok PASSED', p.stdout)
