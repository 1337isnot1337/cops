"""Watch deadlines and process-command error handling."""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import cops

CLI = [sys.executable, str(Path(__file__).resolve().parents[1] / 'cops.py')]


class WatchErrorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / 'result.json'
        self.source.write_text('{"status":"running","progress":1}')

    def invoke(self, *args, env=None):
        return subprocess.run([*CLI, *map(str, args)], capture_output=True, text=True, timeout=3, env=env)

    def test_invalid_pid_is_not_reported_as_an_exited_process(self):
        result = self.invoke('job', 'status', self.source, '--pid', str(2**100), '--json')
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, '')
        self.assertIn('ps:', result.stderr)
        self.assertNotIn('Traceback', result.stderr)

    def test_watch_deadline_bounds_process_checks(self):
        ps = self.root / 'ps'
        ps.write_text(f'#!{sys.executable}\nimport time\ntime.sleep(1)\nprint("1 S 00:01 0.0 100")\n')
        ps.chmod(0o755)
        start = time.monotonic()
        result = self.invoke('job', 'watch', self.source, '--pid', 1, '--timeout', '.03', '--json',
                             env={**os.environ, 'PATH': str(self.root)})
        elapsed = time.monotonic() - start
        self.assertEqual(result.returncode, 124, result.stderr)
        self.assertLess(elapsed, .8)
        self.assertEqual(json.loads(result.stdout.splitlines()[-1])['event'], 'timeout')

    def test_partial_write_retry_respects_watch_deadline(self):
        self.source.write_text('{"status":')
        result = self.invoke('job', 'watch', self.source, '--timeout', '.03', '--json')
        self.assertEqual(result.returncode, 124, result.stderr)
        self.assertEqual(json.loads(result.stdout.splitlines()[-1])['event'], 'timeout')

    def test_remote_timeout_before_first_observation_saves_watch_schema(self):
        saved = self.root / 'saved.json'
        timeout = {'timed_out': True, 'exit_code': 124, 'stdout_log': 'fixture.log'}
        out = io.StringIO()
        with patch('cops_remote.transport', return_value=timeout), contextlib.redirect_stdout(out):
            code = cops.main(['502', 'remote.json', '--host', 'fixture', '--save', str(saved)])
        self.assertEqual(code, 124)
        snapshot = json.loads(out.getvalue())
        self.assertEqual(snapshot['event'], 'timeout')
        self.assertEqual(snapshot.pop('saved_to'), str(saved))
        self.assertEqual(json.loads(saved.read_text()), {'snapshot': snapshot, 'result': None})

    def test_timeout_retains_last_valid_snapshot(self):
        clock, out = [0.], io.StringIO()
        def partial_write(delay):
            clock[0] += delay
            self.source.write_text('{"status":')
        with patch.object(cops.time, 'monotonic', side_effect=lambda: clock[0]), \
                patch.object(cops.time, 'sleep', side_effect=partial_write), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = cops.main(['job', 'watch', str(self.source), '--interval', '.1', '--timeout', '.15', '--json'])
        self.assertEqual(code, 124)
        records = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual([r['event'] for r in records], ['initial', 'timeout'])
        self.assertEqual(records[-1]['summary']['progress'], 1)

    def test_persistent_malformed_json_still_reports_read_failure(self):
        self.source.write_text('{"status":')
        result = self.invoke('job', 'watch', self.source, '--interval', '.001', '--timeout', '1', '--json')
        self.assertEqual(result.returncode, 2)
        self.assertNotIn('Traceback', result.stderr)


if __name__ == '__main__':
    unittest.main()
