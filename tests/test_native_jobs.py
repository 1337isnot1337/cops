"""Job snapshot and stream parity for the native CLI."""
import json
import os
from pathlib import Path
import select
import signal
import subprocess
import sys
import tempfile
import time
import unittest


ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / 'build/cops'


@unittest.skipUnless(BINARY.is_file(), 'build the native CLI with make')
class NativeJobTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ids = subprocess.check_output([BINARY, '--native-ids'], text=True).split()
        if not {'1', '2', '154'} <= set(ids):
            raise unittest.SkipTest('build the native CLI with Jansson')

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.no_python = self.root / 'no-python'
        self.no_python.mkdir()
        self.job = self.root / 'job'
        self.job.mkdir()
        self.source = self.job / 'status.json'

    def write(self, value, *, encoding='utf-8'):
        pending = self.job / 'pending'
        pending.write_text(json.dumps(value), encoding=encoding)
        os.utime(pending, ns=(1_234_567_891, 1_234_567_891))
        pending.replace(self.source)

    def invoke(self, *args, python=False, native_only=True):
        command = [sys.executable, ROOT / 'cops.py'] if python else [BINARY]
        env = {**os.environ, 'PATH': str(self.no_python)} if native_only else None
        return subprocess.run([*command, *map(str, args)], capture_output=True, text=True,
                              cwd=self.root, env=env, timeout=4)

    def compare(self, *args, native_only=True):
        python = self.invoke(*args, python=True, native_only=native_only)
        native = self.invoke(*args, native_only=native_only)
        self.assertEqual((native.returncode, native.stderr), (python.returncode, python.stderr))
        for result in (native, python):
            value = json.loads(result.stdout)
            value.pop('observed_at', None)
            value.pop('age_seconds', None)
            result.snapshot = value
        self.assertEqual(native.snapshot, python.snapshot)
        return native

    def test_status_picks_first_regular_input_and_preserves_summary(self):
        self.write({'job_id': 'café', 'state': 'Running', 'progress': 2, 'pid': True,
                    'coverage': {'search_complete': False}, 'ignored': 4})
        (self.job / 'result.json').mkdir()
        (self.job / 'progress.json').write_text('{"status":"done"}')
        result = self.compare(501, 'job')
        self.assertEqual(result.snapshot['file'], str(self.source))
        self.assertEqual(result.snapshot['updated_at'], '1970-01-01T00:00:01.234568+00:00')
        self.assertFalse(result.snapshot['terminal'])
        self.assertIsNone(result.snapshot['process'])

    def test_watch_terminal_json_named_and_numeric(self):
        self.write({'status': 'CaNcElLeD', 'state': 'completed', 'error': {'code': 3}})
        for args in ((502, self.job), (654, self.job), ('--json', 'job', 'watch', self.job)):
            with self.subTest(args=args):
                result = self.compare(*args)
                self.assertEqual(result.returncode, 3)
                self.assertEqual(result.snapshot['event'], 'initial')
        shortcut = self.no_python / '502'
        shortcut.symlink_to(BINARY)
        result = subprocess.run([shortcut, self.job], env={**os.environ, 'PATH': str(self.no_python)},
                                capture_output=True, text=True, timeout=4)
        self.assertEqual((result.returncode, result.stderr), (3, ''))
        self.assertEqual(json.loads(result.stdout)['event'], 'initial')

    def test_text_status(self):
        self.write({'status': 'Completed', 'message': 'café'})
        future = int(time.time()) + 3600
        os.utime(self.source, (future, future))
        result = self.invoke(1, self.source)
        self.assertEqual((result.returncode, result.stderr), (0, ''))
        self.assertEqual(result.stdout, self.invoke(1, self.source, python=True).stdout)
        self.assertIn(' (0s ago)\n', result.stdout)
        self.assertEqual(result.stdout.splitlines()[2:], [
            'Summary: {"status": "Completed", "message": "café"}',
            'Process: not checked; pass --pid PID',
        ])

    def stream(self, number, *args, native_only=True):
        env = {**os.environ, 'PATH': str(self.no_python)} if native_only else None
        process = subprocess.Popen([BINARY, str(number), self.job, *args], cwd=self.root,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)

        def cleanup():
            if process.poll() is None:
                process.kill()
            process.communicate(timeout=3)

        self.addCleanup(cleanup)
        return process

    def initial(self, process):
        ready, _, _ = select.select([process.stdout], [], [], 2)
        self.assertTrue(ready, 'the watcher did not stream its initial snapshot')
        first = json.loads(process.stdout.readline())
        self.assertEqual(first['event'], 'initial')
        return first

    def test_native_terminal_stream_suppresses_unchanged_selected_fields(self):
        value = {'status': 'running', 'progress': {'foo': 1, 'bar': 2}}
        self.write(value)
        process = self.stream(502, '--interval', '.02', '--timeout', '2')
        self.initial(process)
        self.write({'status': 'running', 'progress': {'bar': 2, 'foo': 1}, 'other': 3})
        ready, _, _ = select.select([process.stdout], [], [], .10)
        self.assertFalse(ready, 'unchanged selected fields triggered a watch event')
        self.write({'status': 'failed', 'progress': 3})
        out, err = process.communicate(timeout=3)
        self.assertEqual((process.returncode, err), (3, ''))
        snapshot = json.loads(out)
        self.assertEqual((snapshot['event'], snapshot['summary']['progress']), ('change', 3))

    def test_native_change_shortcut_stops_on_nonterminal_change(self):
        self.write({'status': 'running', 'progress': 1})
        process = self.stream(654, '--interval', '.02', '--timeout', '2')
        self.initial(process)
        self.write({'status': 'running', 'progress': 2})
        out, err = process.communicate(timeout=3)
        self.assertEqual((process.returncode, err), (0, ''))
        snapshot = json.loads(out)
        self.assertEqual((snapshot['event'], snapshot['terminal']), ('change', False))

    def test_native_timeout_and_interrupt(self):
        self.write({'status': 'running', 'message': 'é 😀\x7f'})
        result = self.invoke(2, self.job, '--interval', '.02', '--timeout', '.08')
        self.assertEqual((result.returncode, result.stderr), (124, ''))
        self.assertEqual(result.stdout.splitlines()[-1],
                         r'Timed out after 0.08s; latest summary: {"status": "running", "message": "\u00e9 \ud83d\ude00\u007f"}')
        process = self.stream(502, '--timeout', '10')
        self.initial(process)
        process.send_signal(signal.SIGINT)
        out, err = process.communicate(timeout=2)
        self.assertEqual((process.returncode, out, err), (130, '', ''))

    def test_midstream_format_change_resumes_at_the_first_unseen_event(self):
        self.write({'status': 'running', 'progress': 1})
        process = self.stream(502, '--interval', '.02', '--timeout', '2', native_only=False)
        self.initial(process)
        self.write({'status': 'done', 'progress': 2}, encoding='utf-16')
        out, err = process.communicate(timeout=3)
        self.assertEqual((process.returncode, err), (0, ''))
        records = [json.loads(line) for line in out.splitlines()]
        self.assertEqual([(r['event'], r['summary']['progress']) for r in records], [('change', 2)])

    def test_midstream_format_change_keeps_the_deadline_and_snapshot(self):
        # Hold the Python fallback until the watch has expired. A restarted
        # timeout would read the newly completed job and report success.
        launcher = self.no_python / 'python3'
        launcher.write_text(
            f'#!{sys.executable}\nimport os, sys, time\nfrom pathlib import Path\n'
            'Path("resume").write_text(os.environ["_COPS_NATIVE_JOB_RESUME"])\n'
            'time.sleep(.85)\nos.execv(sys.executable, [sys.executable, *sys.argv[1:]])\n')
        launcher.chmod(0o755)
        self.write({'status': 'running', 'progress': 1})
        started = time.clock_gettime(time.CLOCK_MONOTONIC)
        process = self.stream(502, '--interval', '.02', '--timeout', '.85')
        first = self.initial(process)
        observed = time.clock_gettime(time.CLOCK_MONOTONIC)
        self.write({'status': 'done', 'progress': 2}, encoding='utf-16')
        out, err = process.communicate(timeout=3)
        self.assertEqual((process.returncode, err), (124, ''))
        deadline, _ = json.loads((self.root / 'resume').read_text())
        self.assertLessEqual(started + .85, deadline)
        self.assertLessEqual(deadline, observed + .85)
        snapshot = json.loads(out)
        self.assertEqual((snapshot['event'], snapshot['summary']), ('timeout', first['summary']))


if __name__ == '__main__':
    unittest.main()
