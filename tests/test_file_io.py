"""File replacement, save failures, and real shell/repository behavior."""
import contextlib
from datetime import datetime, timezone
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import cops

CLI = [sys.executable, str(Path(__file__).resolve().parents[1] / 'cops.py')]


class FileIOTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def invoke(self, *args):
        return subprocess.run([*CLI, *map(str, args)], capture_output=True, text=True, timeout=5)

    def invoke_main(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cops.main(list(map(str, args)))
        return code, out.getvalue(), err.getvalue()

    def test_snapshot_timestamp_belongs_to_the_file_that_was_read(self):
        source, replacement = self.root / 'result.json', self.root / 'next.json'
        source.write_text('{"status":"running","progress":1}')
        replacement.write_text('{"status":"running","progress":2}')
        os.utime(source, (1000, 1000)); os.utime(replacement, (5000, 5000))
        original_read = cops.read_json
        def read_then_replace(*args, **kwargs):
            value = original_read(*args, **kwargs)
            replacement.replace(source)
            return value
        with patch.object(cops, 'read_json', side_effect=read_then_replace):
            result, _ = cops.job_snapshot(source)
        self.assertEqual(result['summary']['progress'], 1)
        self.assertEqual(result['updated_at'], datetime.fromtimestamp(1000, timezone.utc).isoformat())

    def test_directory_save_cannot_create_a_higher_priority_input(self):
        for method in ['status', 'watch']:
            for name in ['result.json', 'status.json']:
                with self.subTest(method=method, destination=name):
                    job = self.root / f'{method}-{name}'
                    job.mkdir(); (job / 'progress.json').write_text('{"status":"running"}')
                    args = ['job', method, job, '--save', job / name, '--json']
                    if method == 'watch':
                        args += ['--until', 'change', '--interval', '.001', '--timeout', '.03']
                    result = self.invoke(*args)
                    self.assertEqual(result.returncode, 2)
                    self.assertFalse((job / name).exists())

    def test_nonfinite_selected_numbers_fail_without_invalid_json(self):
        path = self.root / 'numbers.json'
        for number in ['NaN', 'Infinity', '-Infinity', '1e999']:
            with self.subTest(number=number):
                path.write_text('{"metric":' + number + '}')
                result = self.invoke('json', 'get', path, 'metric', '--json')
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, '')
                self.assertNotIn('Traceback', result.stderr)

    def test_failed_full_save_keeps_old_destination_and_cleans_tempfile(self):
        source, destination = self.root / 'result.json', self.root / 'saved.json'
        source.write_text('{"status":"completed","unused":NaN}')
        previous = '{"previous":true}\n'
        destination.write_text(previous)
        result = self.invoke('job', 'status', source, '--save', destination, '--json')
        self.assertEqual(result.returncode, 2)
        self.assertEqual(destination.read_text(), previous)
        self.assertEqual(list(self.root.glob('.saved.json.*')), [])

    def test_closed_stdout_pipe_finishes_cleanly(self):
        source = self.root / 'large-output.json'
        source.write_text(json.dumps({'text': 'x' * 100000}))
        proc = subprocess.Popen([*CLI, 'json', 'get', str(source), 'text', '--chars', '100001', '--json'],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            proc.stdout.close()
            code = proc.wait(timeout=5)
            err = proc.stderr.read()
            self.assertEqual(code, 0)
            self.assertEqual(err, b'')
        finally:
            if proc.poll() is None:
                proc.kill(); proc.wait()
            proc.stderr.close()

    def test_watch_recovers_a_partial_json_write(self):
        source = self.root / 'result.json'
        source.write_text('{"status":')
        with patch.object(cops.time, 'sleep', side_effect=lambda _: source.write_text('{"status":"completed"}')):
            code, out, err = self.invoke_main('job', 'watch', source, '--json')
        self.assertEqual(code, 0, err)
        self.assertTrue(json.loads(out)['terminal'])

    def test_active_account_memory_selection(self):
        account = self.root / 'account2'
        memory = account / 'memories'
        memory.mkdir(parents=True); (memory / 'MEMORY.md').write_text('Unique account sentinel.\n')
        with patch.object(cops.Path, 'home', return_value=self.root), patch.dict(os.environ, {'CODEX_HOME': str(account)}):
            code, out, err = self.invoke_main('context', 'search', 'unique sentinel', '--memory', '--json')
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)['matches'][0]['file'], str(memory / 'MEMORY.md'))

    def git(self, *args, check=True):
        return subprocess.run(['git', '-C', str(self.root), '-c', 'user.name=Cops Test',
                               '-c', 'user.email=cops@example.invalid', *args],
                              capture_output=True, text=True, check=check)

    def commit_file(self, content):
        (self.root / 'conflict name.txt').write_text(content)
        self.git('add', '.'); self.git('commit', '-m', content)

    def test_repository_merge_conflict(self):
        self.git('init', '-b', 'main'); self.commit_file('base\n')
        self.git('checkout', '-b', 'side'); self.commit_file('side\n')
        self.git('checkout', 'main'); self.commit_file('main\n')
        self.assertEqual(self.git('merge', 'side', check=False).returncode, 1)
        index = (self.root / '.git/index').read_bytes()
        result = self.invoke('repo', 'inspect', self.root, '--json')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn({'status': 'UU', 'path': 'conflict name.txt'}, json.loads(result.stdout)['changes'])
        self.assertEqual((self.root / '.git/index').read_bytes(), index)

    def test_locked_detached_worktree(self):
        self.git('init', '-b', 'main'); self.commit_file('base\n')
        worktree = self.root / 'detached'
        self.git('worktree', 'add', '--detach', str(worktree))
        self.git('worktree', 'lock', '--reason', 'QA held worktree', str(worktree))
        result = self.invoke('repo', 'inspect', worktree, '--json')
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data['branch']['head'], '(detached)')
        entry = next(w for w in data['worktrees'] if w['worktree'] == str(worktree))
        self.assertEqual(entry['locked'], 'QA held worktree')


if __name__ == '__main__':
    unittest.main()
