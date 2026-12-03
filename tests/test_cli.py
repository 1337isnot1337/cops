"""Exercise the executable in real subprocesses, including watch lifecycle."""
import hashlib
import json
import os
from pathlib import Path
import select
import signal
import subprocess
import sys
import tempfile
import unittest

CLI = [sys.executable, str(Path(__file__).resolve().parents[1] / 'cops.py')]


class CLITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def invoke(self, *args, env=None):
        return subprocess.run([*CLI, *map(str, args)], capture_output=True, text=True, timeout=5, env=env)

    def start_watch(self, path, *args):
        proc = subprocess.Popen([*CLI, 'job', 'watch', str(path), '--interval', '.01', '--timeout', '2', '--json', *args],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        def cleanup():
            if proc.poll() is None:
                proc.kill()
            proc.communicate()
            proc.stdout.close(); proc.stderr.close()
        self.addCleanup(cleanup)
        self.assertTrue(select.select([proc.stdout], [], [], 3)[0], 'watch did not produce an initial snapshot')
        first = proc.stdout.readline()
        self.assertEqual(json.loads(first)['event'], 'initial')
        return proc, first

    def test_help_routes_and_invalid_options(self):
        for args in [[], ['job'], ['job', 'status'], ['job', 'watch'], ['discussion', 'read'],
                     ['repo', 'inspect'], ['context', 'search'], ['json', 'get']]:
            with self.subTest(help=args):
                self.assertEqual(self.invoke(*args, '--help').returncode, 0)
        for args in [['job', 'watch', 'missing', '--interval', 'nan'],
                     ['job', 'watch', 'missing', '--timeout', '-1'],
                     ['discussion', 'read', 'owner/repo', '1', '--last', '101'],
                     ['discussion', 'read', 'invalid-repo', '1'],
                     ['json', 'get', 'missing.json', 'status']]:
            with self.subTest(invalid=args):
                result = self.invoke(*args)
                self.assertEqual(result.returncode, 2)
                self.assertNotIn('Traceback', result.stderr)

    def test_real_watch_sees_atomic_completion_and_saves(self):
        path, save = self.root / 'result.json', self.root / 'snapshot.json'
        path.write_text('{"status":"running","progress":1}')
        proc, first = self.start_watch(path, '--save', str(save))
        replacement = self.root / 'next.json'
        replacement.write_text('{"status":"completed","progress":2}')
        replacement.replace(path)
        out, err = proc.communicate(timeout=3)
        self.assertEqual(proc.returncode, 0, err)
        records = [json.loads(line) for line in (first + out).splitlines()]
        self.assertEqual(len(records), 2)
        self.assertEqual(records[-1]['summary']['status'], 'completed')
        self.assertEqual(json.loads(save.read_text())['result']['progress'], 2)

    def test_real_watch_timeout_and_interrupt(self):
        path = self.root / 'result.json'
        path.write_text('{"status":"running"}')
        result = self.invoke('job', 'watch', path, '--interval', '.01', '--timeout', '.03', '--json')
        self.assertEqual(result.returncode, 124)
        self.assertEqual(json.loads(result.stdout.splitlines()[-1])['event'], 'timeout')
        proc, _ = self.start_watch(path)
        proc.send_signal(signal.SIGINT)
        _, err = proc.communicate(timeout=3)
        self.assertEqual(proc.returncode, 130)
        self.assertNotIn('Traceback', err)

    def test_repo_does_not_refresh_index(self):
        def git(*args):
            return subprocess.run(['git', '-C', str(self.root), *args], check=True, capture_output=True)
        git('init', '-b', 'main')
        tracked = self.root / 'tracked.txt'
        tracked.write_text('content')
        git('add', '.')
        git('-c', 'user.name=Cops Test', '-c', 'user.email=cops@example.invalid', 'commit', '-m', 'fixture')
        index = self.root / '.git/index'
        before = (hashlib.sha256(index.read_bytes()).hexdigest(), index.stat().st_mtime_ns)
        os.utime(tracked, (tracked.stat().st_atime + 10, tracked.stat().st_mtime + 10))
        result = self.invoke('repo', 'inspect', self.root, '--json')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(before, (hashlib.sha256(index.read_bytes()).hexdigest(), index.stat().st_mtime_ns))

    def test_missing_gh_and_large_input_fail_cleanly(self):
        env = {**os.environ, 'PATH': str(self.root)}
        result = self.invoke('discussion', 'read', 'owner/repo', '1', env=env)
        self.assertEqual(result.returncode, 2)
        self.assertIn('gh', result.stderr)
        self.assertNotIn('Traceback', result.stderr)
        large = self.root / 'large.json'
        with large.open('wb') as f:
            f.truncate(32 * 1024 * 1024 + 1)
        result = self.invoke('json', 'get', large, 'status')
        self.assertEqual(result.returncode, 2)
        self.assertIn('32 MiB', result.stderr)
        self.assertLess(len(result.stderr), 1000)

    def test_save_cannot_replace_input_through_symlink(self):
        path, link = self.root / 'input.json', self.root / 'alias.json'
        original = '{"status":"running"}'
        path.write_text(original); link.symlink_to(path)
        result = self.invoke('json', 'get', path, 'status', '--save', link)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(path.read_text(), original)
        self.assertTrue(link.is_symlink())


if __name__ == '__main__':
    unittest.main()
