"""Keep the reason a pytest run stopped after earlier failures."""
from importlib.util import find_spec
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(find_spec('pytest'), 'pytest is optional')
class PytestInterruptTests(unittest.TestCase):
    def test_maxfail_from_project_config_keeps_the_stop_reason(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, PYTEST_DISABLE_PLUGIN_AUTOLOAD='1', PYTEST_ADDOPTS='',
                       PYTHONPATH=str(ROOT / 'src'), PYTEST_PLUGINS='', COPS_PYTEST='1',
                       TMPDIR=tmp, TMP=tmp, TEMP=tmp)
            (Path(tmp) / 'pytest.ini').write_text('[pytest]\naddopts = --maxfail=1\n')
            (Path(tmp) / 'test_stop.py').write_text(
                'def test_fail(): assert False\ndef test_later(): assert False\n')
            for cli in (['-m', 'pytest', '-p', 'cops_pytest_agent'], [str(ROOT / 'cops.py'), '526']):
                with self.subTest(cli=cli):
                    p = subprocess.run([sys.executable, *cli, '-q'], cwd=tmp, env=env,
                                       capture_output=True, text=True, timeout=30)
                    self.assertEqual(p.returncode, 1, p.stderr)
                    self.assertIn('test_fail', p.stdout)
                    self.assertNotIn('test_later', p.stdout)
                    if cli[-1] == '526':
                        self.assertIn('stopping after 1 fail', ' '.join(json.loads(p.stdout)['diagnostics']))
                    else:
                        self.assertIn('stopping after 1 fail', p.stdout)
                        self.assertIn('\nlog ', p.stdout)

    def test_maxfail_and_explicit_stop_keep_both_reasons(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, PYTEST_DISABLE_PLUGIN_AUTOLOAD='1', PYTEST_ADDOPTS='',
                       PYTEST_PLUGINS='', TMPDIR=tmp, TMP=tmp, TEMP=tmp)
            (Path(tmp) / 'test_stop.py').write_text(
                'def test_fail(request):\n'
                '    request.session.shouldstop = "service offline"\n    assert False\n')
            p = subprocess.run([sys.executable, str(ROOT / 'cops.py'), '526', '-x'],
                               cwd=tmp, env=env, capture_output=True, text=True, timeout=30)
            diagnostics = ' '.join(json.loads(p.stdout)['diagnostics'])
            self.assertIn('service offline', diagnostics)
            self.assertIn('stopping after 1 fail', diagnostics)

    def test_interruption_after_failure_and_collection_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, PYTEST_DISABLE_PLUGIN_AUTOLOAD='1', PYTEST_ADDOPTS='',
                       PYTHONPATH=str(ROOT / 'src'), PYTEST_PLUGINS='', COPS_PYTEST='1',
                       TMPDIR=tmp, TMP=tmp, TEMP=tmp)
            agent = [sys.executable, '-m', 'pytest', '-p', 'cops_pytest_agent']
            command = [sys.executable, str(ROOT / 'cops.py'), '526']
            for stop, status in (
                    ('raise KeyboardInterrupt("stop reason")', 2),
                    ('pytest.exit("stop reason")', 2),
                    ('pytest.exit("stop reason", returncode=0)', 0),
                    ('request.session.shouldstop = "stop reason"', 2),
                    (None, 2)):
                test = ('import pytest\ndef test_fail(): assert False\n'
                        f'def test_stop(request): {stop}\n' if stop else 'import missing_cops_module\n')
                (Path(tmp) / 'test_stop.py').write_text(test)
                for cli in (agent, command):
                    with self.subTest(stop=stop, cli=cli):
                        p = subprocess.run([*cli, '-q'], cwd=tmp, env=env,
                                           capture_output=True, text=True, timeout=30)
                        self.assertEqual(p.returncode, status, p.stderr)
                        if stop:
                            self.assertIn('test_fail', p.stdout)
                            self.assertIn('stop reason', p.stdout)
                        else:
                            self.assertIn('missing_cops_module', p.stdout)
                            self.assertNotIn('Interrupted:', p.stdout)
                        if cli is command:
                            result = json.loads(p.stdout)
                            self.assertEqual(result['exit_code'], status)
                            if stop:
                                self.assertIn('test_fail', Path(result['log']).read_text(errors='replace'))

    def test_stop_without_terminal_and_exit_during_session_finish(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, PYTEST_DISABLE_PLUGIN_AUTOLOAD='1', PYTEST_ADDOPTS='',
                       PYTEST_PLUGINS='', TMPDIR=tmp, TMP=tmp, TEMP=tmp)
            (Path(tmp) / 'test_ok.py').write_text('def test_ok(): pass\n')
            for status, args, hook in (
                    (2, ['-p', 'no:terminal'],
                     'def pytest_runtest_setup(item): item.session.shouldstop = "stop reason"\n'
                     'def pytest_unconfigure(config): print("cleanup")\n'),
                    (0, ['-q'], 'import pytest\n@pytest.hookimpl(trylast=True)\n'
                     'def pytest_sessionfinish(session): pytest.exit("stop reason", returncode=0)\n')):
                with self.subTest(status=status):
                    (Path(tmp) / 'conftest.py').write_text(hook)
                    p = subprocess.run([sys.executable, str(ROOT / 'cops.py'), '526', *args],
                                       cwd=tmp, env=env, capture_output=True, text=True, timeout=30)
                    self.assertEqual(p.returncode, status, p.stderr)
                    result = json.loads(p.stdout)
                    self.assertEqual(result['exit_code'], status)
                    self.assertIn('stop reason', ' '.join(result['diagnostics']))
