"""Receipts for checks run without a shell."""
import gzip
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from tests.portable_cli import run_cli


ROOT = Path(__file__).resolve().parents[1]


class VerifyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='cops verify ')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def invoke(self, *args, status=0, native=False, isolated=False):
        env = dict(os.environ, XDG_STATE_HOME=str(self.root))
        env.pop('CTEST_NO_TESTS_ACTION', None)
        data = b'no input for the child\n'
        # The check itself always runs as a subprocess. Start a separate
        # Python CLI when checking the process boundary or its exit status.
        if native or isolated:
            cli = [ROOT / 'build/cops'] if native else [sys.executable, '-BS', ROOT / 'cops.py']
            child = subprocess.run([*cli, *args], cwd=self.root, env=env, input=data,
                                   capture_output=True, timeout=20)
        else:
            child = run_cli(self.root, *args, data=data, env=env)
        self.assertEqual(child.returncode, status, child.stderr)
        return child

    def test_exit_only_keeps_args_and_discards_success_log(self):
        script = ('import sys; assert not sys.stdin.read(); '
                  'assert sys.argv[1:]==["--json", "-k", "a b", ";", "--s"]; print("noise" * 40000)')
        for native in (True, False) if (ROOT / 'build/cops').is_file() else (False,):
            result = self.invoke('53', sys.executable, '-c', script, '--json', '-k', 'a b', ';', '--s',
                                 native=native, isolated=True)
            self.assertEqual(result.stdout, b'ok\n')
            self.assertEqual(result.stderr, b'')
            self.assertFalse(list(self.root.rglob('verify-*')))

    def test_check_assignments_only_change_the_child_environment(self):
        script = ('import os, sys; '
                  'assert os.environ["PYTHONPATH"] == "src"; '
                  'assert os.environ["_TEST2"] == "a b=x;$HOME"; '
                  'assert os.environ["BLANK"] == ""; '
                  'assert sys.argv[1:] == ["FOO=arg", "--json"]; print("ran")')
        command = ['PYTHONPATH=src', '_TEST2=old', '_TEST2=a b=x;$HOME', 'BLANK=',
                   'XDG_STATE_HOME=' + str(self.root / 'child'), sys.executable,
                   '-c', script, 'FOO=arg', '--json']
        for native in (True, False) if (ROOT / 'build/cops').is_file() else (False,):
            result = self.invoke('53', '-n1', *command, native=native)
            self.assertEqual(result.stdout.splitlines(), [b'ok', b'ran'])
            missing = self.invoke('53', 'KEY=sensitive', native=native, status=2)
            self.assertIn(b'provide a command', missing.stderr)
            self.assertNotIn(b'sensitive', missing.stderr)
        row = json.loads(self.invoke('553', '-k', *command).stdout)
        self.assertEqual(gzip.decompress(Path(row['log']).read_bytes()).splitlines(), [b'ran'])
        self.assertFalse((self.root / 'child').exists())

    def test_unittest_reports_tests_run_including_skips_and_expected_failures(self):
        (self.root / 'test_sample.py').write_text(
            "import unittest\nclass Example(unittest.TestCase):\n"
            "    @unittest.skip('offline')\n    def test_a(self): pass\n"
            "    @unittest.expectedFailure\n    def test_b(self): self.fail()\n")
        run = [sys.executable, '-m', 'unittest', 'discover']
        counts = '2 tests, skipped=1, expected failures=1'
        for native in (True, False) if (ROOT / 'build/cops').is_file() else (False,):
            result = self.invoke('53', *run, native=native)
            self.assertEqual(result.stdout.splitlines(), [f'ok ({counts})'.encode()])
            self.assertEqual(self.invoke('53', '-n0', *run, native=native).stdout.splitlines(), [b'ok'])
        row = json.loads(self.invoke('553', '-k', *run).stdout)
        self.assertEqual(row['unittest_summary'], counts)
        self.assertIn(b'Ran 2 tests in ', gzip.decompress(Path(row['log']).read_bytes()))

    def test_interpreter_flags_before_test_modules(self):
        (self.root / 'test_example.py').write_text(
            'import unittest\nclass Example(unittest.TestCase):\n    def test_ok(self): pass\n')
        (self.root / 'pytest.py').write_text('print("2 passed in 0.01s")\n')
        for native in (True, False) if (ROOT / 'build/cops').is_file() else (False,):
            for args, expected in [
                (['-B', '-m', 'unittest', '-q'], b'ok (1 test)'),
                (['-Bu', '-E', '-m', 'pytest'], b'ok (2 passed)'),
                (['-B', '-c', 'print("2 passed in 0.01s")', '-m', 'pytest'], b'ok'),
                (['-B', 'pytest.py', '-m', 'pytest'], b'ok'),
            ]:
                with self.subTest(args=args, native=native):
                    result = self.invoke('53', sys.executable, *args, native=native)
                    self.assertEqual(result.stdout.splitlines(), [expected])
        row = json.loads(self.invoke('553', sys.executable, '-B', '-m', 'pytest').stdout)
        self.assertEqual(row['pytest_summary'], '2 passed')

    @unittest.skipUnless(os.name == 'posix', 'executable symlink')
    def test_unittest_interpreter_build_suffixes(self):
        names = ('python3.14t', 'python3.11d', 'python3.15td', 'python3.tool')
        for name in names:
            (self.root / name).symlink_to(sys.executable)
        (self.root / 'test_build.py').write_text(
            'import unittest\nclass Build(unittest.TestCase):\n    def test_run(self): pass\n')
        for native in (True, False) if (ROOT / 'build/cops').is_file() else (False,):
            for name in names:
                with self.subTest(name=name, native=native):
                    result = self.invoke('53', self.root / name, '-m', 'unittest', native=native)
                    expected = b'ok' if name == 'python3.tool' else b'ok (1 test)'
                    self.assertEqual(result.stdout.splitlines(), [expected])

    def test_unittest_requires_a_final_success_footer(self):
        (self.root / 'unittest.py').write_text(
            "import sys\nsys.stdout.buffer.write(open('report', 'rb').read())\n")
        run = [sys.executable, '-m', 'unittest']
        empty = b'Ran 0 tests in 0.000s\r\n\r\nOK\r\n'
        one = b'x' * 4200 + b'\nRan 1 test in 0.001s\n\n\x1b[32mOK\x1b[0m\n'
        for native in (True, False) if (ROOT / 'build/cops').is_file() else (False,):
            for report, result in ((one, b'ok (1 test)'), (one + b'other\n', b'ok'),
                                   (b'\0' + empty, b'ok'), (empty, b'ok (0 tests)')):
                (self.root / 'report').write_bytes(report)
                self.assertEqual(self.invoke('53', *run, native=native).stdout.splitlines(), [result])
            other = self.invoke('53', sys.executable, 'unittest.py', native=native)
            self.assertEqual(other.stdout.splitlines(), [b'ok'])
        self.assertTrue(json.loads(self.invoke('553', *run).stdout)['no_tests'])

    def test_pytest_footer_counts_and_color_leave_the_saved_log_intact(self):
        (self.root / 'pytest.py').write_text(
            "import sys\nsys.stdout.buffer.write(open('report', 'rb').read())\n")
        run = [sys.executable, '-m', 'pytest']
        counts = b'2 passed, 1 skipped'
        timed = counts + b' in 0.03s'
        colored = b'\x1b[32m===== \x1b[1m' + counts + b'\x1b[0m in 0.03s ======\x1b[0m\r\n'
        for native in (True, False) if (ROOT / 'build/cops').is_file() else (False,):
            for report in (b'==== ' + timed + b' =====\n', colored,
                           b'\x1b[32m' + timed + b'\x1b[0m\n', b'x' * 4500 + b'\n' + colored):
                (self.root / 'report').write_bytes(report)
                result = self.invoke('53', *run, native=native)
                self.assertEqual(result.stdout.splitlines(), [b'ok (' + counts + b')'])
            for report in (b'==== ' + counts + b' ====\n', b'==== ' + timed + b'\n',
                           timed + b' ====\n', colored + b'extra\n', b'\0' + colored,
                           b'x' * 100 + b'=' * (4096 - len(timed) - 6) + b' ' + timed + b' ===\n'):
                (self.root / 'report').write_bytes(report)
                self.assertEqual(self.invoke('53', *run, native=native).stdout.splitlines(), [b'ok'])
        (self.root / 'report').write_bytes(colored)
        result = json.loads(self.invoke('553', '-k', *run).stdout)
        self.assertEqual(result['pytest_summary'], counts.decode())
        self.assertEqual(gzip.decompress(Path(result['log']).read_bytes()), colored)

    def test_only_pytest_counts_match_complete_summaries(self):
        from cops_verify import python_test_summary

        native = (ROOT / 'build/cops').is_file()
        pytest = self.root / 'pytest'
        if native:
            pytest.write_text('#!/bin/sh\nprintf "%s\\n" "$1"\n')
            pytest.chmod(0o755)

        def summary(report, counts=None):
            data = (report + '\n').encode()
            expected = ('pytest_summary', counts) if counts else None
            self.assertEqual(python_test_summary(['pytest'], data, len(data)), expected, report)
            if native:
                text = self.invoke('53', pytest, report, native=True).stdout
                self.assertEqual(text, f'ok ({counts})\n'.encode() if counts else b'ok\n', report)

        summary('...\n4 passed, 1 skipped in 1.23s', '4 passed, 1 skipped')
        summary('15 deselected, 1 xfailed', '15 deselected, 1 xfailed')
        counts = '1 passed, 3 deselected, 2 subtests passed'
        summary(counts, counts)
        summary('==== ' + counts + ' in 0.02s ====', counts)
        summary('2 subtests passed')
        summary('1 test collected in 0.12s', '1 test collected')
        summary('== 6/8 tests collected (2 deselected) in 0.02s ==', '6/8 tests collected (2 deselected)')
        for counts in ('4 deselected, 1 xpassed, 1 warning', '3 deselected, 1 xfailed, 1 xpassed, 1 warning'):
            summary(counts + ' in 0.01s', counts)
        for fragment in ('15 deselected', '15 deselected, 1 warning', '15 deselected, 1 xfailed, 2 passed'):
            summary(fragment)
        long_run = '26921 passed, 6 warnings in 65.42s (0:01:05)'
        summary(long_run, '26921 passed, 6 warnings')
        summary(long_run + ' extra')
        summary('4 passed\nnext stage')
        summary('1 passed, private')
        summary('1 passed\n')

    def test_only_pytest_counts_are_kept_from_passing_runs(self):
        (self.root / 'pytest.py').write_text('import sys\nprint(sys.argv[1])\nsys.exit(int(sys.argv[2]))\n')
        run = [sys.executable, '-S', '-m', 'pytest']
        report = '175 passed, 41 warnings\nlog /tmp/cops-pytest-private'
        for native in (True, False) if (ROOT / 'build/cops').is_file() else (False,):
            def check(*args, status=0):
                return self.invoke('53', *args, native=native, status=status).stdout.splitlines()
            self.assertEqual(check('PYTHONPATH=.', *run, report, '0'), [b'ok (175 passed, 41 warnings)'])
            self.assertEqual(check(*run, 'x' * 4100 + '\n12 passed', '0'), [b'ok (12 passed)'])
            self.assertEqual(check(*run, '1 passed', '1', status=1)[0], b'exit 1')
            self.assertEqual(check(sys.executable, '-c', 'print("1 passed")'), [b'ok'])
            self.assertEqual(check('-n0', *run, report, '0'), [b'ok'])
            self.assertEqual(check('-n1', *run, '1 passed', '0'), [b'ok', b'1 passed'])
        result = json.loads(self.invoke('553', *run, report, '0').stdout)
        self.assertEqual(result['pytest_summary'], '175 passed, 41 warnings')
        self.assertNotIn('private', json.dumps(result))

    @unittest.skipUnless(shutil.which('ctest'), 'requires CTest')
    def test_quiet_ctest_distinguishes_no_match_from_a_pass(self):
        (self.root / 'CTestTestfile.cmake').write_text(
            f'add_test(known "{Path(sys.executable).as_posix()}" "-V")\n')
        missing = (shutil.which('ctest'), '-R', '^unknown$')
        for native in (True, False) if (ROOT / 'build/cops').is_file() else (False,):
            with self.subTest(native=native):
                self.assertEqual(self.invoke('53', *missing, native=native).stdout, b'ok (0 tests)\n')
                self.assertEqual(self.invoke('53', 'FOO=1', *missing, native=native).stdout, b'ok (0 tests)\n')
                if shutil.which('env'):
                    wrapped = ('env', 'LANG=C', 'FOO=1', *missing)
                    self.assertEqual(self.invoke('53', *wrapped, native=native).stdout, b'ok (0 tests)\n')
                    self.assertTrue(json.loads(self.invoke('553', *wrapped, native=native).stdout)['no_tests'])
                    known = self.invoke('53', 'env', 'LANG=C', 'ctest', '-R', '^known$', native=native)
                    self.assertEqual(known.stdout, b'ok (1 passed)\n')
                self.assertEqual(self.invoke('53', *missing, '-N', native=native).stdout, b'ok (0 tests)\n')
                known = self.invoke('53', 'ctest', '-R', '^known$', native=native)
                self.assertEqual(known.stdout, b'ok (1 passed)\n')
                self.assertEqual(self.invoke('53', '-n0', *missing, native=native).stdout, b'ok\n')
                other = self.invoke('53', sys.executable, '-c', 'print("No tests were found!!!")', native=native)
                self.assertEqual(other.stdout, b'ok\n')
        row = json.loads(self.invoke('553', '-k', *missing).stdout)
        self.assertTrue(row['no_tests'])
        self.assertEqual(row['exit_code'], 0)
        self.assertIn(b'No tests were found!!!', gzip.decompress(Path(row['log']).read_bytes()))

    @unittest.skipUnless(shutil.which('ctest'), 'requires CTest')
    def test_ctest_counts_fixture_entries_but_not_skips_or_disabled_tests(self):
        python = Path(sys.executable).as_posix()
        (self.root / 'CTestTestfile.cmake').write_text(
            f'add_test(setup "{python}" "-V")\n'
            'set_tests_properties(setup PROPERTIES FIXTURES_SETUP db)\n'
            f'add_test(use "{python}" "-V")\n'
            'set_tests_properties(use PROPERTIES FIXTURES_REQUIRED db)\n'
            f'add_test(skip "{python}" "-IS" "-c" "raise SystemExit(77)")\n'
            'set_tests_properties(skip PROPERTIES SKIP_RETURN_CODE 77)\n'
            f'add_test(disabled "{python}" "-V")\n'
            'set_tests_properties(disabled PROPERTIES DISABLED TRUE)\n')
        for native in (True, False) if (ROOT / 'build/cops').is_file() else (False,):
            for args in [(), ('-V',)]:
                for include, expected in [('use', b'ok (2 passed)\n'), ('skip|use', b'ok\n'),
                                          ('disabled|use', b'ok\n')]:
                    with self.subTest(native=native, args=args, include=include):
                        child = self.invoke('53', 'ctest', *args, '-R', include, native=native)
                        self.assertEqual(child.stdout, expected)
        row = json.loads(self.invoke('553', 'ctest', '-R', 'use').stdout)
        self.assertEqual(row['ctest_summary'], '2 passed')

    @unittest.skipIf(os.name == 'nt', 'POSIX executable fixture')
    def test_ctest_requires_matching_results_and_a_complete_footer(self):
        program = self.root / 'ctest'
        program.write_text('#!/bin/sh\nprintf %s "$1"\nexit "$2"\n')
        program.chmod(0o700)
        row = '1/1 Test #5: case ......................   Passed    0.01 sec\n\n'
        footer = '100% tests passed, 0 tests failed out of 1\n\nTotal Test time (real) =   0.02 sec\n'
        report = row + footer
        for native in (True, False) if (ROOT / 'build/cops').is_file() else (False,):
            def check(data, *options, status=0):
                return self.invoke('53', *options, program, data, str(status), native=native, status=status).stdout
            self.assertEqual(check(report.replace('\n', '\r\n')), b'ok (1 passed)\n')
            colored = row[:-1] + '\x1b[32m\n' + footer.replace('\n\n', '\n\x1b[0m\n')
            self.assertEqual(check(colored), b'ok (1 passed)\n')
            self.assertEqual(check(colored.replace('Passed', '***Skipped')), b'ok\n')
            failed = (report.replace('Passed', '***Failed').replace('100%', '0%')
                      .replace('0 tests failed', '1 tests failed'))
            verbose = row + 'The following tests passed:\n\tcase\n\n' + footer
            self.assertEqual(check(verbose), b'ok (1 passed)\n')
            for data in (footer, report[:-1], report + 'more\n', report + report, report + '\n' + footer,
                         report + 'No tests were found!!!\n', report + 'Total Tests: 0\n',
                         'No tests were found!!!\n' + report, 'Total Tests: 0\n' + report,
                         'Total Tests: 0\nNo tests were found!!!\n',
                         row + 'Total Tests: 0\n', verbose.replace('\tcase', '\t100% tests passed'),
                         report.replace('Passed', '***Skipped') + report, failed + report,
                         row.replace('Passed', '***Not Run') + report, footer + report,
                         'x' * 4100 + '\n' + report, row + '***Skipped\n\n' + footer,
                         report.replace('1/1', '1/2'), report.replace('out of 1', 'out of 2'),
                         report.replace('Passed', '***Skipped')):
                self.assertEqual(check(data), b'ok\n', data)
            self.assertEqual(check(report, '-n0'), b'ok\n')
            self.assertEqual(check(report, '-n1'), b'ok\n...\n' + footer.splitlines()[-1].encode() + b'\n')
            self.assertEqual(check(report, status=8).splitlines()[0], b'exit 8')
            self.assertEqual(self.invoke('53', 'printf', '%s', report, native=native).stdout, b'ok\n')

    def test_quiet_googletest_requires_a_complete_zero_run_summary(self):
        ran = b'[==========] 0 tests from 0 test suites ran.'
        passed = b'[  PASSED  ] 0 tests.\n'
        empty = ran + b' (0 ms total)\n' + passed
        warning = b'WARNING: filter "Typo.*" did not match any test; no tests were run\n'
        skipped = b'[==========] 1 test from 1 test suite ran.\n' + passed
        success = b'[==========] 1 test from 1 test suite ran.\n[  PASSED  ] 1 test.\n'
        for data, expected in (
                (success + empty, False), (empty + success, False), (empty + empty, False),
                (b'x' * 4096 + b'\n' + empty, False),
                (empty, True), (ran + b'\n' + passed + b'\n  YOU HAVE 1 DISABLED TEST\n\n', True),
                (b'\x1b[0;32m' + empty.replace(b'\n', b'\r\n') + b'\x1b[m' + warning, True),
                (skipped, False), (passed, False), (empty + b'later build succeeded\n', False)):
            command = (sys.executable, '-c', f'import os; os.write(1, {data!r})')
            for native in (True, False) if (ROOT / 'build/cops').is_file() else (False,):
                answer = self.invoke('53', *command, native=native)
                self.assertEqual(answer.stdout, b'ok (0 tests)\n' if expected else b'ok\n', data)
        command = (sys.executable, '-c', f'import os; os.write(1, {empty!r})')
        row = json.loads(self.invoke('553', '-k', *command).stdout)
        self.assertTrue(row['no_tests'])
        self.assertEqual(gzip.decompress(Path(row['log']).read_bytes()), empty)
        self.assertNotIn('no_tests', json.loads(self.invoke('553', '-n0', *command).stdout))
        mixed = (sys.executable, '-c', f'import os; os.write(1, {success + empty!r})')
        self.assertNotIn('no_tests', json.loads(self.invoke('553', *mixed).stdout))

    def test_failure_retains_full_merged_bytes_and_only_runs_once(self):
        script = ("import os; open('ran','x').close(); os.write(1, b'a\\n'*50000); "
                  "os.write(2, b'bad\\xff\\r\\nmissing\\x00'); raise SystemExit(7)")
        child = self.invoke('553', '-n2', '--', sys.executable, '-c', script, status=7, isolated=True)
        receipt = json.loads(child.stdout)
        self.assertEqual(receipt['exit_code'], 7)
        self.assertEqual(receipt['tail'], ['bad\ufffd', 'missing\x00'])
        self.assertTrue(receipt['truncated'])
        log = Path(receipt['log'])
        exact = b'a\n' * 50000 + b'bad\xff\r\nmissing\x00'
        self.assertEqual(receipt['bytes'], len(exact))
        self.assertEqual(gzip.decompress(log.read_bytes()), exact)
        if os.name != 'nt':
            self.assertEqual(log.stat().st_mode & 0o077, 0)

    def test_hidden_compiler_error_precedes_the_unchanged_tail(self):
        first = 'src/naïve file.cpp:28:3: fatal error: missing header'
        colored = first.replace('fatal error:', '\x1b[01;31m\x1b[Kfatal error:\x1b[m\x1b[K')
        prefix = b'x' * 65526 + b'\n'
        data = (colored + '\r\nsecond.c:3: error: hidden\n' + 'note\n' * 10).encode()
        script = (f"import os; open('once','x').close(); os.write(1,b'x'*65526+b'\\n'); "
                  f"os.write(2,{data!r}); raise SystemExit(3)")
        child = self.invoke('53', sys.executable, '-c', script, status=3)
        *lines, path = child.stdout.decode().splitlines()
        self.assertEqual(lines, ['exit 3', first, '...', *(['note'] * 8)])
        self.assertEqual(gzip.decompress(Path(path).read_bytes()), prefix + data)

    def failure_receipt(self, data, status, *flags):
        (self.root / 'check').write_bytes(data)
        script = f"import sys\nwith open('check', 'rb') as f: sys.stdout.buffer.write(f.read())\nsys.exit({status})"
        result = self.invoke('553', *flags, sys.executable, '-IS', '-c', script, status=status)
        row = json.loads(result.stdout)
        self.assertEqual(gzip.decompress(Path(row['log']).read_bytes()), data)
        return row

    def test_structured_build_error_and_explicit_preview_controls(self):
        for line in ('x.c:7: error: no such type', 'src/a.ts(12,5): error TS2304: unknown name',
                     'src/lib.rs:28:3: error[E0425]: cannot find value',
                     "src/demo.c:(.text+0xa): undefined reference to `start'",
                     "src/my app.cpp:17: undefined reference to `open_db()'",
                     'ld.lld: error: undefined symbol: parse(int)',
                     'ld.lld: error: duplicate symbol: parse(int)',
                     '/usr/bin/ld.bfd: cannot find -lwidgets: No such file or directory',
                     'ld: cannot find -l:libwidgets.so',
                     '/usr/bin/ld.gold: error: cannot find libwidgets.so',
                     'ld.lld-20: error: unable to find library -lwidgets',
                     'test/round trip.cc:71: Failure',
                     'demo.c:(.text+0x1): multiple definition of main',
                     'main.go:3:13: undefined: noStart', 'pkg/cli.go:14:8: cannot use nil as int',
                     'FAIL: test_bad_header (test_compare.ParseTests.test_bad_header)',
                     'FAIL: test_read (test_csv.Parser.test_read) [header] (n=2)',
                     'ERROR: test_read (test_csv.Parser.test_read) (<subtest>)',
                     'ERROR: setUpClass (test_compare.ParseTests)',
                     'src/test.py:7: AssertionError', 'my file.py:16: ValueError: missing argument',
                     r'C:\src\demo.c(42): fatal error C1083: missing include'):
            data = (line + '\n' + 'progress\n' * 10).encode()
            row = self.failure_receipt(data, 2)
            self.assertEqual(row['first_error'], line)
            self.assertEqual(row['tail'], ['progress'] * 8)
        for flag in ('-p', '-n0', '-n8', '-e2'):
            row = self.failure_receipt(data, 2, flag)
            self.assertNotIn('first_error', row)

    def test_cmake_install_failure_above_a_long_call_stack(self):
        where = 'CMake Error at build with spaces/install.cmake:47 (file):'
        why = 'file INSTALL cannot find "build with spaces/libgmock_main.a": No such file or directory.'
        data = (f'\x1b[31m{where}\r\n  file INSTALL cannot find\x1b[0m\r\n'
                '  "build with\r\n  spaces/libgmock_main.a": No such file or directory.\r\n'
                'Call Stack (most recent call first):\n'
                + '  test/cmake_install.cmake:48 (include)\n' * 9).encode()
        row = self.failure_receipt(data, 1)
        self.assertEqual(row['first_error'], f'{where} {why}')
        self.assertEqual(row['tail'], ['  test/cmake_install.cmake:48 (include)'] * 8)

    def test_rust_location_belongs_to_the_immediately_preceding_error(self):
        header = b'\x1b[1;31merror[E0308]\x1b[0m: mismatched types\r\n'
        where = b'  \x1b[34m-->\x1b[0m src/my lib.rs:2:24\r\n'
        for data in (header + where + b'warning\n' * 7,
                     b'x' * (65535 - len(header)) + b'\n' + header + where + b'warning\n' * 11,
                     b'error: invalid syntax\n\n --> old.rs:1:1\n' + header + where + b'warning\n' * 11):
            row = self.failure_receipt(data, 1)
            self.assertEqual(row['first_error'], 'src/my lib.rs:2:24: error[E0308]: mismatched types')

    def test_diagnostic_is_bounded_and_does_not_copy_terminal_controls(self):
        first = 'foo.c:20: error: ' + '失' * 380
        data = ('bad.c:8: error: \x1b[2J\n' + first + '\n' * 12).encode()
        row = self.failure_receipt(data, 1)
        self.assertEqual(row['first_error'], first[:240] + '…')

    def test_no_duplicate_or_invented_diagnostics(self):
        for lines in (['progress'] * 12 + ['src/a.c:2: error: visible'],
                      ['progress'] * 12 + ['error: bad input', ' --> src/main.rs:2:5'],
                      ['progress'] * 12 + ['CMake Error at CMakeLists.txt:7 (message):', '  stop'],
                      ['progress'] * 12 + ['CMake Error at file.cmake:8 (file):', '  file INSTALL cannot find',
                                           '  "missing.a": No such file or directory.'],
                      ['CMake Error at file.cmake:8 (file):', 'unrelated', '  old error',
                       'CMake Warning at file.cmake:5 (file):', '  ignore'] + ['done'] * 10,
                      ['warning: bad', ' --> src/main.rs:2:5', 'error: elsewhere', 'note',
                       ' --> src/old.rs:3:6', 'app.go:2:5: note: ok', 'x.py:2: UserWarning'] + ['ok'] * 10,
                      ['warning: expected error: x', 'ok.c:1: note: error: x'] + ['progress'] * 12,
                      ['note: undefined reference to start', 'demo.o: multiple definition of',
                       'help: error: undefined symbol: demo', 'foo.c:2: undefined reference to '] + ['done'] * 10,
                      ['progress'] * 12 + ['ld.lld: error: undefined symbol: parse(int)'],
                      ['progress'] * 12 + ['ld: cannot find -lwidgets'],
                      ['build: cannot find -lwidgets', 'warning: cannot find -lwidgets',
                       'ld: cannot find -l', 'ld.lld: error: unable to find library -l',
                       'ld: warning: cannot find entry symbol _start'] + ['done'] * 10,
                      ['Readme:1: Failure', 'check.cc:8: Failure expected here'] + ['done'] * 10,
                      ['ERROR: test runner crashed', 'FAIL: test_name (unknown)',
                       'FAIL: test_a (a.b) ignored', 'note: ERROR: test_b (a.b)'] + ['done'] * 10,
                      ['done'] * 10 + ['FAIL: test_a (example.Tests.test_a)'],
                      ['x.c:2: error: repeat'] * 12):
            output = ('\n'.join(lines) + '\n').encode()
            row = self.failure_receipt(output, 7)
            self.assertNotIn('first_error', row)
            self.assertEqual(row['tail'], lines[-8:])

    def test_peek_saves_skipped_rows_without_rerunning(self):
        script = ("import os; open('ran','x').close(); os.write(1, b'a\\r\\nb\\nc\\n' + "
                  "b'gap\\n' * 90000); os.write(2, b'x\\ny\\nz')")
        child = self.invoke('53', '-p', sys.executable, '-c', script)
        lines = child.stdout.decode().splitlines()
        self.assertEqual(lines[:-1], ['ok', 'a', 'b', 'c', '... 90000 more', 'x', 'y', 'z'])
        self.assertEqual(gzip.decompress(Path(lines[-1]).read_bytes()),
                         b'a\r\nb\nc\n' + b'gap\n' * 90000 + b'x\ny\nz')

    def test_peek_recovers_exact_omitted_range(self):
        missing = 'four\n五\nsix\n'.encode()
        data = b'a\nb\nc\n' + missing + b'x\ny\nz'
        script = f'import sys; sys.stdout.buffer.write({data!r})'
        for native in (True, False) if (ROOT / 'build/cops').is_file() else (False,):
            with self.subTest(native=native):
                child = self.invoke('53', '-p', sys.executable, '-c', script, native=native)
                *preview, log = child.stdout.decode().splitlines()
                self.assertEqual(preview, ['ok', 'a', 'b', 'c', '... 3 more', 'x', 'y', 'z'])
                self.assertIn(' ', log)
                recovered = self.invoke('114', '-b', f'{log}:4-6', native=native)
                self.assertEqual(recovered.stdout, missing)

    def test_edges_preserve_exit_and_recover_skipped_lines(self):
        script = "import os; os.write(1,b'a\\nb\\nc\\n'); os.write(2,b'd'); raise SystemExit(7)"
        child = self.invoke('53', '-e1', '--', sys.executable, '-c', script, status=7)
        *preview, log = child.stdout.decode().splitlines()
        self.assertEqual(preview, ['exit 7', 'a', '... 2 more', 'd'])
        self.assertEqual(gzip.decompress(Path(log).read_bytes()), b'a\nb\nc\nd')
        self.assertEqual(self.invoke('114', '-b', f'{log}:2-3').stdout, b'b\nc\n')

    def test_edges_merge_overlap_and_leave_child_options_literal(self):
        script = "import sys; print(*sys.argv[1:], sep='\\n')"
        child = self.invoke('553', '--edges', '2', sys.executable, '-c', script, '10', '-e1', '--peek')
        result = json.loads(child.stdout)
        self.assertEqual((result['head'], result['tail']), (['10', '-e1'], ['--peek']))
        self.assertEqual((result['omitted'], result['truncated'], result['log']), (0, False, None))

    def test_edges_require_positive_count_and_one_preview_mode(self):
        for flags in [('-e0',), ('--edges', '-1'), ('-e1', '-n2'), ('-p', '-e2')]:
            with self.subTest(flags=flags):
                self.invoke('53', *flags, sys.executable, '-c', 'pass', status=2)

    def test_peek_clips_by_character_even_without_a_gap(self):
        row = '字' * 150000
        (self.root / 'data').write_bytes(row.encode())
        script = "import os; os.write(1,open('data','rb').read())"
        result = json.loads(self.invoke('553', '--peek', sys.executable, '-c', script).stdout)
        self.assertEqual(result['head'], [row[:160] + '…'])
        self.assertEqual((result['tail'], result['omitted'], result['truncated']), ([], 0, True))
        self.assertEqual(gzip.decompress(Path(result['log']).read_bytes()), row.encode())

    def test_peek_short_output_and_failure(self):
        script = "print('one'); print('two')"
        self.assertEqual(self.invoke('53', '-p', sys.executable, '-c', script).stdout, b'ok\none\ntwo\n')
        self.assertFalse(list(self.root.rglob('verify-*')))
        script = "import os; os.write(2,b'bad\\xff\\n'); raise SystemExit(7)"
        result = json.loads(self.invoke('553', '-p', sys.executable, '-c', script, status=7).stdout)
        self.assertEqual((result['head'], result['tail'], result['exit_code']), (['bad\ufffd'], [], 7))
        self.assertEqual(gzip.decompress(Path(result['log']).read_bytes()), b'bad\xff\n')
        self.invoke('53', '-p', '-n1', sys.executable, '-c', 'pass', status=2)

    def test_peek_retains_lossy_success_without_confusing_a_real_replacement_character(self):
        for raw, shown, keep in [(b'bad\xff\n', 'bad\ufffd', True),
                                 (b'progress\r', 'progress', True),
                                 (b'good\r\n', 'good', False),
                                 ('bad\ufffd\n'.encode(), 'bad\ufffd', False)]:
            with self.subTest(raw=raw):
                script = f'import os; os.write(1, {raw!r})'
                result = json.loads(self.invoke('553', '-p', sys.executable, '-c', script).stdout)
                self.assertEqual(result['head'], [shown])
                self.assertEqual(result['truncated'], keep)
                if keep:
                    self.assertEqual(gzip.decompress(Path(result['log']).read_bytes()), raw)
                else:
                    self.assertIsNone(result['log'])

    def test_global_save_leaves_child_options_literal(self):
        child = self.invoke('--save', 'receipt', 'verify', '-n1', sys.executable, '-c',
                            'import sys; print(sys.argv[1])', '--sav')
        self.assertTrue(child.stdout.startswith(b'ok\n--sav\n'))
        self.assertEqual(json.loads((self.root / 'receipt').read_bytes())['exit_code'], 0)

    def test_success_tail_and_saved_receipt(self):
        data = os.urandom(360000) + b'\nlast'
        (self.root / 'check.bin').write_bytes(data)
        script = "import sys; sys.stdout.buffer.write(open('check.bin','rb').read())"
        child = self.invoke('verify', '-kn1', '--save-gz', 'receipt.gz', sys.executable, '-c', script)
        self.assertTrue(child.stdout.startswith(b'ok\n...\nlast\n'), child.stdout[:150])
        receipt = json.loads(gzip.decompress((self.root / 'receipt.gz').read_bytes()))
        self.assertEqual(receipt['tail'], ['last'])
        self.assertEqual(gzip.decompress(Path(receipt['log']).read_bytes()), data)

    def test_silent_failure_and_argument_errors(self):
        self.assertEqual(self.invoke('53', sys.executable, '-c', 'raise SystemExit(9)',
                                     status=9, isolated=True).stdout, b'exit 9\n')
        self.assertIn(b'provide a command', self.invoke('53', '--', status=2).stderr)
        self.assertNotIn(b'Traceback', self.invoke('53', 'missing-cops-check-fixture', status=2).stderr)
        self.assertNotIn(b'Traceback', self.invoke('53', '-n-2', 'missing', status=2).stderr)

    @unittest.skipIf(os.name == 'nt', 'POSIX return codes')
    def test_signal_has_shell_status(self):
        self.invoke('53', sys.executable, '-c', 'import os,signal;os.kill(os.getpid(),signal.SIGTERM)',
                    status=143, isolated=True)
