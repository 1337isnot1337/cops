"""Job snapshot and stream parity for the native CLI."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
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

    def write(self, value):
        pending = self.job / 'pending'
        pending.write_text(json.dumps(value))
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

    def test_text_status(self):
        self.write({'status': 'Completed', 'message': 'café'})
        result = self.invoke(1, self.source)
        self.assertEqual((result.returncode, result.stderr), (0, ''))
        self.assertEqual(result.stdout.splitlines()[2:], [
            'Summary: {"status": "Completed", "message": "café"}',
            'Process: not checked; pass --pid PID',
        ])


if __name__ == '__main__':
    unittest.main()
