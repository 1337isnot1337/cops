"""SSH transport/worker integration and inspection summaries, without network access."""
import contextlib
import io
import json
import os
import select
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import cops
import cops_inspect
import cops_remote

CLI = [sys.executable, str(Path(__file__).resolve().parents[1] / 'cops.py')]


class ExtensionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.bin = self.root / 'bin'; self.bin.mkdir()
        ssh = self.bin / 'ssh'
        ssh.write_text(f'#!{sys.executable}\nimport os,sys,json\n'
                       'open(os.environ["SSH_ARGS"],"w").write(json.dumps(sys.argv[1:]))\n'
                       'os.execv("/bin/bash",["bash","-s"])\n')
        ssh.chmod(0o755)
        self.env = {**os.environ, 'PATH': str(self.bin) + os.pathsep + os.environ['PATH'],
                    'XDG_STATE_HOME': str(self.root / 'state'), 'XDG_RUNTIME_DIR': str(self.root / 'runtime'),
                    'SSH_ARGS': str(self.root / 'ssh-args.json')}

    def invoke(self, *args):
        return subprocess.run([*CLI, *map(str, args)], capture_output=True, text=True, env=self.env, timeout=10)

    def main(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cops.main(list(map(str, args)))
        return code, out.getvalue(), err.getvalue()

    def test_ssh_argv_quoting_cwd_and_exit(self):
        directory = self.root / "cwd ' spaces"; directory.mkdir()
        value = "quotes ' \" $HOME $(false); whitespace\nnext"
        result = self.invoke('ssh', 'fixture', '--cwd', directory, '--json', '--', sys.executable, '-c',
                             'import json,os,sys;print(json.dumps([os.getcwd(),sys.argv[1]]));sys.exit(7)', value)
        self.assertEqual(result.returncode, 7, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(json.loads(data['stdout']), [str(directory), value])
        options = json.loads((self.root / 'ssh-args.json').read_text())
        self.assertEqual(options[-2:], ['fixture', 'bash -s'])
        self.assertIn('BatchMode=yes', options); self.assertIn('ControlMaster=auto', options)
        self.assertEqual(Path(data['stdout_log']).stat().st_mode & 0o777, 0o600)

    def test_ssh_separator_without_leaf_output_options(self):
        for options in [[], ['--no-reuse']]:
            with self.subTest(options=options):
                result = self.invoke('--json', 'ssh', 'fixture', *options, '--', 'printf', '%s', '--json')
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout)['stdout'], '--json')

    def test_ssh_supports_shell_builtins_without_reinterpreting_arguments(self):
        result = self.invoke('--json', 'ssh', 'fixture', '--', 'command', '-v', 'python3')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)['stdout'].strip().endswith('python3'))

    def test_script_stdin_bounded_output_and_full_logs(self):
        script = self.root / 'script.sh'
        script.write_text(f'{sys.executable} -c \'import sys;print("x"*10000);print("err",file=sys.stderr)\'\n')
        result = self.invoke('ssh', 'fixture', '--script', script, '--chars', 30, '--no-reuse', '--json')
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertTrue(data['stdout_truncated']); self.assertEqual(len(data['stdout']), 30)
        self.assertGreater(Path(data['stdout_log']).stat().st_size, 10000)
        self.assertEqual(Path(data['stderr_log']).read_text(), 'err\n')
        self.assertIn('ControlMaster=no', json.loads((self.root / 'ssh-args.json').read_text()))
        stdin = subprocess.run([*CLI, 'ssh', 'fixture', '--script', '-', '--json'], input='printf stdin-ok\n',
                               text=True, capture_output=True, env=self.env, timeout=10)
        self.assertEqual(json.loads(stdin.stdout)['stdout'], 'stdin-ok')

    def test_ssh_timeout_unknown_completion_and_no_retry(self):
        result = self.invoke('ssh', 'fixture', '--timeout', '.1', '--json', '--', 'sleep', '5')
        self.assertEqual(result.returncode, 124, result.stderr)
        self.assertTrue(json.loads(result.stdout)['remote_completion_unknown'])

    def test_script_save_and_host_argument_protection(self):
        script = self.root / 'input.sh'; script.write_text('exit 0\n')
        result = self.invoke('ssh', 'fixture', '--script', script, '--save', script)
        self.assertEqual(result.returncode, 2); self.assertEqual(script.read_text(), 'exit 0\n')
        with self.assertRaises(cops.CopsError):
            cops_remote.ssh_argv('-oProxyCommand=bad')

    def test_remote_json_full_save_and_metadata(self):
        source = self.root / 'input.json'; source.write_text(json.dumps({'text': 'x' * 4000}))
        saved = self.root / 'output.json'
        result = self.invoke('json', 'get', source, 'text', '--host', 'fixture', '--chars', 20, '--save', saved, '--json')
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertTrue(data['values']['text']['truncated'])
        self.assertIn('hostname', data['remote'])
        self.assertEqual(json.loads(saved.read_text())['values']['text'], 'x' * 4000)
        self.assertFalse((self.root / '.local/lib/cops').exists())

    def test_remote_job_exit_and_read_errors(self):
        source = self.root / 'result.json'; source.write_text('{"status":"cancelled"}')
        result = self.invoke('job', 'status', source, '--host', 'fixture', '--json')
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertTrue(json.loads(result.stdout)['failed'])
        result = self.invoke('json', 'get', self.root / 'missing', 'status', '--host', 'fixture', '--json')
        self.assertEqual(result.returncode, 2)
        self.assertIn('error', json.loads(result.stdout))

    def test_remote_watch_streams_and_terminates(self):
        source = self.root / 'result.json'; source.write_text('{"status":"completed"}')
        result = self.invoke('job', 'watch', source, '--host', 'fixture', '--timeout', '3', '--json')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['summary']['status'], 'completed')
        source.write_text('{"status":"running"}')
        saved = self.root / 'timeout.json'
        result = self.invoke('job', 'watch', source, '--host', 'fixture', '--timeout', '.3', '--save', saved, '--json')
        self.assertEqual(result.returncode, 124, result.stderr)
        self.assertEqual(json.loads(result.stdout.splitlines()[-1])['event'], 'timeout')
        self.assertEqual(json.loads(saved.read_text())['snapshot']['event'], 'timeout')

    def test_remote_same_machine_input_save_protection(self):
        source = self.root / 'result.json'; original = '{"status":"completed"}'
        source.write_text(original)
        result = self.invoke('json', 'get', source, 'status', '--host', 'fixture', '--save', source, '--json')
        self.assertEqual(result.returncode, 2)
        self.assertEqual(source.read_text(), original)

    def test_empty_host_does_not_fall_back_to_local_inspection(self):
        source = self.root / 'result.json'; source.write_text('{"status":"completed"}')
        result = self.invoke('json', 'get', source, 'status', '--host', '', '--json')
        self.assertEqual(result.returncode, 2); self.assertEqual(result.stdout, '')

    def test_remote_same_machine_reserved_job_save_protection(self):
        job = self.root / 'job'; job.mkdir()
        (job / 'progress.json').write_text('{"status":"completed"}')
        result = self.invoke('job', 'status', job, '--host', 'fixture', '--save', job / 'result.json', '--json')
        self.assertEqual(result.returncode, 2)
        self.assertFalse((job / 'result.json').exists())

    def test_connection_failure_preserves_stderr_and_exit(self):
        (self.bin / 'ssh').write_text(f'#!{sys.executable}\nimport sys\nprint("authentication denied",file=sys.stderr)\nsys.exit(255)\n')
        result = self.invoke('ssh', 'fixture', '--json', '--', 'true')
        self.assertEqual(result.returncode, 255)
        self.assertIn('authentication denied', json.loads(result.stdout)['stderr'])
        result = self.invoke('json', 'get', '/missing', 'status', '--host', 'fixture', '--json')
        self.assertEqual(result.returncode, 255)
        self.assertIn('authentication denied', json.loads(result.stdout)['error'])

    def test_remote_streamed_failure_exposes_stderr(self):
        source = self.root / 'result.json'; source.write_text('{"status":"running"}')
        proc = subprocess.Popen([*CLI, 'job', 'watch', str(source), '--host', 'fixture', '--interval', '.01',
                                 '--timeout', '3', '--json'], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, env=self.env)
        try:
            self.assertTrue(select.select([proc.stdout], [], [], 3)[0])
            initial = json.loads(proc.stdout.readline()); self.assertEqual(initial['event'], 'initial')
            source.write_text('{"status":')
            out, err = proc.communicate(timeout=5)
            self.assertEqual(proc.returncode, 2, err)
            final = json.loads(out.splitlines()[-1])
            self.assertIn('error', final); self.assertIn('last_result', final)
            self.assertIn('Expecting', final['transport']['stderr'])
        finally:
            if proc.poll() is None:
                proc.kill(); proc.communicate()
            proc.stdout.close(); proc.stderr.close()

    def test_remote_repository_without_installation(self):
        subprocess.run(['git', '-C', str(self.root), 'init', '-b', 'main'], check=True, capture_output=True)
        result = self.invoke('repo', 'inspect', self.root, '--host', 'fixture', '--json')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['branch']['head'], 'main')

    def test_remote_diff_check_returns_findings_and_saves_full_result(self):
        project = self.root / 'project'
        subprocess.run(['git', 'init', '-q', project], check=True)
        (project / 'sample').write_text('test  \n')
        subprocess.run(['git', '-C', project, 'add', 'sample'], check=True)
        saved = self.root / 'diff.json'
        result = self.invoke('repo', 'check', project, '--host', 'fixture', '--staged', '--save', saved, '--json')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertFalse(json.loads(result.stdout)['passed'])
        self.assertIn('trailing whitespace', json.loads(saved.read_text())['diffs'][0]['diagnostics'])

    def test_remote_process_and_disk_inspection(self):
        for args in [('process', 'inspect', os.getpid()), ('disk', 'inspect', self.root)]:
            with self.subTest(command=args[0]):
                result = self.invoke(*args, '--host', 'fixture', '--limit', 2, '--json')
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('remote', json.loads(result.stdout))

    def test_remote_service_inspection_and_system_scope(self):
        for name, output in [('systemctl', 'Id=fixture.service\\nLoadState=loaded\\nActiveState=inactive\\n'),
                             ('journalctl', '')]:
            path = self.bin / name
            path.write_text('#!/bin/sh\nprintf "' + output + '"\n'); path.chmod(0o755)
        result = self.invoke('service', 'inspect', 'fixture.service', '--system', '--host', 'fixture', '--json')
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data['scope'], 'system'); self.assertEqual(data['properties']['LoadState'], 'loaded')

    def test_process_tree_and_pid_health(self):
        result = self.invoke('process', 'inspect', os.getpid(), '--json')
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data['process']['pid'], os.getpid())
        self.assertGreaterEqual(data['descendants_total'], 1)
        self.assertIn('details', data)

    def test_disk_names_sizes_and_limit(self):
        directory = self.root / 'data'; directory.mkdir()
        (directory / 'a\nname').write_bytes(b'a' * 8192)
        (directory / 'directory').mkdir(); (directory / 'directory/file').write_bytes(b'b' * 32768)
        result = self.invoke('disk', 'inspect', directory, '--limit', 1, '--json')
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data['entries_total'], 2); self.assertEqual(len(data['entries']), 1)
        self.assertTrue(data['complete']); self.assertGreater(data['filesystem']['total_bytes'], 0)
        self.assertEqual(data['entries'][0]['path'], str(directory / 'directory'))

    def test_service_properties_journal_and_partial_failure(self):
        properties = SimpleNamespace(returncode=0, stdout='Id=test.service\nLoadState=loaded\nActiveState=inactive\n', stderr='')
        logs = SimpleNamespace(returncode=0, stdout=json.dumps({'MESSAGE': 'x' * 500, '__REALTIME_TIMESTAMP': '1000000'}), stderr='')
        with patch.object(cops_inspect, 'run', side_effect=[properties, logs]):
            code, out, _ = self.main('service', 'inspect', 'test.service', '--chars', 20, '--json')
        self.assertEqual(code, 0); self.assertTrue(json.loads(out)['journal'][0]['message_truncated'])
        with patch.object(cops_inspect, 'run', side_effect=[properties, SimpleNamespace(returncode=1, stdout='', stderr='permission denied')]):
            code, out, _ = self.main('service', 'inspect', 'test.service', '--json')
        self.assertEqual(code, 2); self.assertFalse(json.loads(out)['complete'])

    def test_pr_check_states_reviews_and_diff_summary(self):
        raw = {'number': 1, 'title': 'fixture', 'url': 'https://example.invalid', 'headRefOid': 'abc', 'changedFiles': 3,
               'additions': 5, 'deletions': 1, 'files': [{'path': 'a.py', 'additions': 5, 'deletions': 1}],
               'reviews': [{'author': None, 'state': 'APPROVED'}], 'statusCheckRollup': [
                   {'name': 'pass', 'status': 'COMPLETED', 'conclusion': 'SUCCESS'},
                   {'name': 'wait', 'status': 'IN_PROGRESS'}, {'context': 'failed', 'state': 'FAILURE'}]}
        with patch.object(cops_inspect, 'run', return_value=SimpleNamespace(stdout=json.dumps(raw))):
            code, out, _ = self.main('pr', 'inspect', 'owner/repo', 1, '--json')
        data = json.loads(out)
        self.assertEqual(code, 0); self.assertEqual(data['check_totals']['passed'], 1)
        self.assertEqual(data['check_totals']['pending'], 1); self.assertEqual(data['check_totals']['failed'], 1)
        self.assertTrue(data['files_incomplete']); self.assertEqual(data['headRefOid'], 'abc')


if __name__ == '__main__':
    unittest.main()
