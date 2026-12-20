from importlib.util import find_spec
import json
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / 'build/cops'


@unittest.skipUnless(BINARY.is_file(), 'build the native CLI with make')
@unittest.skipUnless(find_spec('pytest'), 'pytest is optional')
class CompactPytest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.workspace = Path(tmp.name)
        self.env = dict(os.environ, PYTEST_DISABLE_PLUGIN_AUTOLOAD='1', PYTEST_ADDOPTS='')

    def invoke(self, *args, cli=BINARY):
        return subprocess.run([cli, *args], cwd=self.workspace, env=self.env, capture_output=True,
                              text=True, timeout=15)

    def log(self, payload):
        path = Path(payload['log'])
        self.addCleanup(path.unlink, missing_ok=True)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        return path.read_text()

    def test_installed_links_and_literal_plugin_arguments(self):
        bindir = self.workspace / 'bin'
        subprocess.run([ROOT / 'cops.py', 'link', bindir, '--native'], check=True, capture_output=True)
        self.assertTrue((bindir / '26').samefile(BINARY))
        self.assertTrue((bindir / '526').samefile(BINARY))
        (self.workspace / 'conftest.py').write_text("def pytest_addoption(parser):\n"
            "    parser.addoption('--literal')\n    parser.addoption('--json', action='store_true')\n")
        (self.workspace / 'test_example.py').write_text("def test_pass(pytestconfig):\n"
            "    assert pytestconfig.getoption('--json')\n"
            "    assert pytestconfig.getoption('--literal') == 'x; touch INJECTED'\n")
        args = ['--literal', 'x; touch INJECTED', '--json']
        result = self.invoke(*args, cli=bindir / '26')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertRegex(result.stdout, r'^1 passed in [\d.]+s\n$')
        for cmd, prefix in ((bindir / '526', []), (ROOT / 'cops.py', ['--json', 'pytest'])):
            result = self.invoke(*prefix, *args, cli=cmd)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn('log', json.loads(result.stdout))
        self.assertFalse((self.workspace / 'INJECTED').exists())

    def test_failure_counts_location_and_complete_output_from_single_run(self):
        (self.workspace / 'test_example.py').write_text(
            "import os, pytest\nfrom pathlib import Path\n"
            "@pytest.mark.parametrize('x', range(7))\ndef test_fail(x):\n"
            "    with Path('runs').open('a') as f: f.write('x')\n"
            "    print('stdout detail')\n    os.write(2,b'stderr detail\\n')\n"
            "    assert x < 0, 'meaningful detail'\n")
        result = self.invoke('526')
        self.assertEqual(result.returncode, 1)
        payload = json.loads(result.stdout)
        self.assertEqual(payload['omitted'], 2)
        self.assertEqual(len(payload['failures']), 5)
        first = payload['failures'][0]
        self.assertEqual(first['node'], 'test_example.py::test_fail[0]')
        self.assertEqual(first['location'], 'test_example.py:8')
        self.assertIn('meaningful detail', first['message'])
        log = self.log(payload)
        for part in ('stdout detail', 'stderr detail', 'test_fail[6]', '7 failed'):
            self.assertIn(part, log)
        self.assertEqual((self.workspace / 'runs').read_text(), 'x' * 7)

    def test_collection_usage_and_no_tests_exit_status(self):
        filename = self.workspace / 'test_import.py'
        filename.write_text('import missing_for_cops_pytest_test\n')
        for args, status, message in (([], 2, 'missing_for_cops_pytest_test'),
                                      (['--unknown-cops-option'], 4, '--unknown-cops-option'),
                                      (['-k', 'nothing', 'test_empty.py'], 5, 'no tests ran')):
            (self.workspace / 'test_empty.py').touch()
            result = self.invoke('526', *args)
            self.assertEqual(result.returncode, status, result.stdout)
            payload = json.loads(result.stdout)
            self.assertEqual(payload['exit_code'], status)
            self.assertIn(message, result.stdout)
            self.assertIn(message, self.log(payload))

    def test_quiet_summary_keeps_pytest_outcomes(self):
        (self.workspace / 'test_xfail.py').write_text(
            "import pytest\n@pytest.mark.xfail\ndef test_bug(): assert False\n"
            "@pytest.mark.xfail\ndef test_fixed(): pass\n")
        result = self.invoke('26', '-qq')
        self.assertEqual(result.returncode, 0)
        self.assertIn('1 xfailed', result.stdout)
        self.assertIn('1 xpassed', result.stdout)

    def test_requested_reports_are_recoverable(self):
        (self.workspace / 'test_report.py').write_text('def test_example(): pass\n')
        for cli in (BINARY, ROOT / 'cops.py'):
            for option, needle in (('--collect-only', 'test_report.py::test_example'),
                                   ('--markers', '@pytest.mark.skip'),
                                   ('--durations=1', 'slowest')):
                result = self.invoke('526', '-q', option, cli=cli)
                self.assertEqual(result.returncode, 0, result.stdout)
                self.assertIn(needle, self.log(json.loads(result.stdout)))

    def test_cancelled_process_and_log(self):
        (self.workspace / 'test_wait.py').write_text(
            "from pathlib import Path\nimport os,time\ndef test_wait():\n"
            "    Path('ready').write_text(str(os.getpid()))\n    time.sleep(30)\n")
        for cli in (BINARY, ROOT / 'cops.py'):
            for sig, status in ((signal.SIGINT, 2), (signal.SIGTERM, 143)):
                ready = self.workspace / 'ready'
                ready.unlink(missing_ok=True)
                with subprocess.Popen([cli, '526'], cwd=self.workspace, env=self.env, stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE, text=True) as proc:
                    for _ in range(250):
                        if ready.exists() and ready.stat().st_size:
                            break
                        time.sleep(.02)
                    self.assertTrue(ready.exists())
                    worker = int(ready.read_text())
                    proc.send_signal(sig)
                    stdout, stderr = proc.communicate(timeout=10)
                    self.assertEqual(proc.returncode, status, stderr)
                    result = json.loads(stdout)
                    log = self.log(result)
                    if sig == signal.SIGINT:
                        self.assertIn('KeyboardInterrupt', stdout)
                        self.assertIn('KeyboardInterrupt', log)
                    with self.assertRaises(ProcessLookupError):
                        os.kill(worker, 0)
