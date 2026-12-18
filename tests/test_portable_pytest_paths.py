"""Windows drive boundaries and non-UTF-8 pipes in the pytest reporters."""
from importlib.util import find_spec
from io import StringIO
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
