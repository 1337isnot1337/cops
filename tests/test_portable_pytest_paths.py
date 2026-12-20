"""Windows drive boundaries and non-UTF-8 pipes in the pytest reporters."""
from importlib.util import find_spec
from io import StringIO
import json
import ntpath
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

SRC = Path(__file__).resolve().parents[1] / 'src'


class PortablePytestTests(unittest.TestCase):
    def test_grouped_nodes_keep_file_and_class_boundaries_and_cap_the_list(self):
        with patch.object(sys, 'path', [str(SRC), *sys.path]):
            from cops_pytest import Reports, failure_lines

        def grouped(nodes):
            crash = SimpleNamespace(path='helper.py', lineno=4, message='ValueError: bad value')
            reports = Reports(group_diagnostics=True)
            for node in nodes:
                reports._record(SimpleNamespace(nodeid=node, longrepr=SimpleNamespace(reprcrash=crash)))
            row, = failure_lines(reports.failures)
            self.assertIn('helper.py:4 ValueError: bad value', row)
            self.assertEqual(reports.omitted(), 0)
            return row

        first = 'a.py::TestA::test_read[id::one]'
        row = grouped([first, first, 'a.py::TestB::test_read[id::one]', 'b.py::TestA::test_read[id::one]'])
        self.assertTrue(row.startswith('4x ' + first))
        self.assertEqual(row.count(first), 1)
        self.assertIn('a.py::TestB::test_read[id::one]', row)
        self.assertIn('b.py::TestA::test_read[id::one]', row)
        self.assertNotIn('…', row)
        row = grouped(f'a.py::test_load[{i}]' for i in range(500))
        self.assertIn('500x a.py::test_load[0]', row)
        self.assertIn('[7] …', row)
        self.assertNotIn('[8]', row)
        row = grouped([first, 'c.py::test_' + 'x' * 200])
        self.assertIn('…', row)
        self.assertNotIn('xxxx', row)

    @unittest.skipUnless(find_spec('pytest'), 'pytest is optional')
    def test_darwin_claude_capture_and_explicit_redirect(self):
        with patch.object(sys, 'path', [str(SRC), *sys.path]):
            from cops_pytest_agent import _is_agent_output_stream
        from unittest.mock import Mock
        fcntl = SimpleNamespace(F_GETPATH=50, fcntl=Mock())
        with tempfile.TemporaryFile() as stream, patch.dict(os.environ, CLAUDECODE='1'), \
                patch.object(sys, 'platform', 'darwin'), patch.dict(sys.modules, fcntl=fcntl):
            fcntl.fcntl.return_value = b'/private/tmp/claude-501/work/session/tasks/x.output\0'.ljust(1024, b'\0')
            self.assertTrue(_is_agent_output_stream(stream))
            fcntl.fcntl.return_value = b'/private/tmp/project/report.txt\0'
            self.assertFalse(_is_agent_output_stream(stream))
            fcntl.fcntl.side_effect = OSError()
            self.assertFalse(_is_agent_output_stream(stream))

    @unittest.skipUnless(sys.platform == 'darwin' and find_spec('pytest'), 'requires macOS and pytest')
    def test_real_darwin_claude_capture(self):
        with patch.object(sys, 'path', [str(SRC), *sys.path]):
            from cops_pytest_agent import _is_agent_output_stream
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        tasks = root / 'claude-501/work/session/tasks'
        tasks.mkdir(parents=True)
        with patch.dict(os.environ, CLAUDECODE='1'), (tasks / 'a.output').open('wb') as stream:
            self.assertTrue(_is_agent_output_stream(stream))

    def test_cross_drive_crash_keeps_absolute_location(self):
        with patch.object(sys, 'path', [str(SRC), *sys.path]):
            import cops_pytest
        path = r'Z:\env\dependency.py' if Path.cwd().drive.upper() != 'Z:' else r'Y:\env\dependency.py'
        crash = SimpleNamespace(path=path, lineno=4, message='ValueError: bad value')
        report = SimpleNamespace(nodeid='test_example.py::test_error',
                                 longrepr=SimpleNamespace(reprcrash=crash))
        reports = cops_pytest.Reports()
        with patch.object(cops_pytest, 'os', SimpleNamespace(path=ntpath)):
            reports._record(report)
        self.assertEqual(reports.failures[0]['location'], path + ':4')

    @unittest.skipUnless(find_spec('pytest'), 'pytest is optional')
    def test_cross_drive_pass_recognizes_absolute_test_path(self):
        with patch.object(sys, 'path', [str(SRC), *sys.path]):
            import cops_pytest
            from cops_pytest_agent import _ordinary_pass
        path = r'D:\tests\test_example.py'
        config = SimpleNamespace(option=SimpleNamespace(verbose=0, durations=None))
        session = SimpleNamespace(config=config, items=[SimpleNamespace(path=path)])
        terminal = SimpleNamespace(startpath=r'C:\work', stats={}, pytest_report_header=lambda config: [])
        log = StringIO(f'{path} . [100%]\n')
        with patch.object(cops_pytest, 'os', SimpleNamespace(path=ntpath)):
            self.assertTrue(_ordinary_pass(log, session, terminal, '1 passed'))

    @unittest.skipUnless(find_spec('pytest'), 'pytest is optional')
    def test_import_file_mismatch_names_both_paths(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        root = Path(temp)
        env = dict(os.environ, PYTHONPATH=str(SRC), PYTEST_PLUGINS='', COPS_PYTEST='1',
                   PYTEST_DISABLE_PLUGIN_AUTOLOAD='1', PYTEST_ADDOPTS='', TMPDIR=temp, TEMP=temp, TMP=temp)
        # Relative to the working directory, the loaded file would have
        # exactly the same path as the other file's root-relative node ID.
        paths = ['tests/tests/first dir/test_names.py', 'tests/first dir/test_names.py']
        for path in paths:
            (root / path).parent.mkdir(parents=True)
            (root / path).write_text('def test_ok(): pass\n')
        for cli in (['-m', 'pytest', '-p', 'cops_pytest_agent'], [str(SRC.parent / 'cops.py'), '526']):
            with self.subTest(cli=cli):
                p = subprocess.run([sys.executable, *cli, '-q', '--import-mode=prepend',
                                    '--rootdir', root, *(root / path for path in paths)],
                                   cwd=root / 'tests', env=env, text=True, capture_output=True, timeout=30)
                self.assertEqual(p.returncode, 2, (p.stdout, p.stderr))
                if cli[-1] == '526':
                    result = json.loads(p.stdout)
                    failure, = result['failures']
                    self.assertEqual(failure['node'], paths[1])
                    message = failure['message']
                else:
                    message = p.stdout.splitlines()[0]
                    self.assertTrue(message.startswith(paths[1] + ' import file mismatch'), message)
                self.assertIn('import file mismatch', message)
                self.assertIn(os.path.normpath(paths[0]), message)

    @unittest.skipUnless(find_spec('pytest'), 'pytest is optional')
    def test_collection_errors_point_to_the_imported_module(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        root = Path(temp)
        env = dict(os.environ, PYTHONPATH=str(SRC), PYTEST_PLUGINS='cops_pytest_agent', COPS_PYTEST='1',
                   PYTEST_DISABLE_PLUGIN_AUTOLOAD='1', PYTEST_ADDOPTS='', TMPDIR=temp, TEMP=temp, TMP=temp)
        for name in ('test_one.py', 'test_two.py'):
            (root / name).write_text('import broken_converter\n')
        for source, error in [('if value = 1:', 'SyntaxError'),
                              ('import missing_converter_dependency', 'ModuleNotFoundError')]:
            with self.subTest(error=error):
                (root / 'broken_converter.py').write_text('# converter\n' + source + '\n')
                for args in (['-m', 'pytest'], [str(SRC.parent / 'cops.py'), '526']):
                    p = subprocess.run([sys.executable, *args, '-q'], cwd=root, env=env,
                                       text=True, capture_output=True, timeout=30)
                    self.assertEqual(p.returncode, 2, (p.stdout, p.stderr))
                    if args[0] == '-m':
                        diagnostic, summary, log = p.stdout.splitlines()
                        self.assertIn(f'2x test_one.py test_two.py broken_converter.py:2 {error}', diagnostic)
                        self.assertEqual(summary, '2 errors')
                        path = log.removeprefix('log ')
                    else:
                        payload = json.loads(p.stdout)
                        locations = [r['location'] for r in payload['failures']]
                        self.assertEqual(locations, ['broken_converter.py:2'] * 2)
                        path = payload['log']
                    report = Path(path).read_text(encoding='utf-8')
                    self.assertIn('ERROR collecting test_two.py', report)
                    self.assertIn(error, report)
        (root / 'test_one.py').write_text('from broken_converter import missing\n')
        (root / 'broken_converter.py').write_text('# importable now\n')
        p = subprocess.run([sys.executable, '-m', 'pytest', '-q', 'test_one.py'], cwd=root,
                           env=env, text=True, capture_output=True, timeout=30)
        self.assertEqual(p.returncode, 2, (p.stdout, p.stderr))
        self.assertTrue(p.stdout.startswith('test_one.py:1 ImportError:'), p.stdout)

    @unittest.skipUnless(find_spec('pytest'), 'pytest is optional')
    def test_narrow_pipe_keeps_status_and_utf8_log(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        root = Path(temp)
        env = dict(os.environ, PYTHONPATH=str(SRC), PYTEST_PLUGINS='cops_pytest_agent',
                   PYTEST_DISABLE_PLUGIN_AUTOLOAD='1', PYTEST_ADDOPTS='', PYTHONIOENCODING='cp1252:strict',
                   TMPDIR=temp, TEMP=temp, TMP=temp)
        (root / 'test_example.py').write_text(
            'import pytest\n'
            'def test_error(): raise ValueError("bad ➡")\n'
            'def test_skip(): pytest.skip("skip ➡")\n', encoding='utf-8')

        def run(test, status, *options):
            p = subprocess.run([sys.executable, '-m', 'pytest', '-q', *options, 'test_example.py::' + test],
                               cwd=root, env=env, capture_output=True, timeout=20)
            self.assertEqual(p.returncode, status, (p.stdout, p.stderr))
            return p.stdout.decode('cp1252')

        compact = run('test_error', 1)
        self.assertIn(r'ValueError: bad \u27a1', compact)
        self.assertIn('1 failed', compact)
        self.assertTrue(compact.splitlines()[-1].startswith('log '))
        log, = root.glob('cops-pytest-*')
        self.assertIn('ValueError: bad ➡', log.read_text(encoding='utf-8'))
        ordinary = run('test_skip', 0, '-o', 'addopts=-rs')
        self.assertIn(r'skip \u27a1', ordinary)
        self.assertIn('1 skipped', ordinary)
