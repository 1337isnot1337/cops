"""SSH transport/worker integration and inspection summaries, without network access."""
import contextlib
import io
import json
import os
import select
from pathlib import Path
import shutil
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
        self.assertEqual(json.loads(data['stdout']), [str(directory.resolve()), value])
        options = json.loads((self.root / 'ssh-args.json').read_text())
        self.assertEqual(options[-2:], ['fixture', 'bash -s'])
        self.assertIn('BatchMode=yes', options)
        self.assertIn('ControlMaster=auto' if data['connection_reuse'] else 'ControlMaster=no', options)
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
        log, = (self.root / 'state/cops/ssh').glob('*/stdout.log')
        wire = log.read_bytes()
        self.assertIn('cops_zlib', json.loads(wire))
        self.assertEqual(cops_remote.worker_packet(wire)['raw'], json.loads(saved.read_bytes()))

    def test_worker_keeps_incompressible_response_plain(self):
        import random
        alphabet = ''.join(c for c in map(chr, range(32, 127)) if c not in '"\\')
        text = ''.join(random.Random(71).choices(alphabet, k=4000))
        source = self.root / 'random.json'
        source.write_text(json.dumps({'text': text}))
        result = self.invoke('503', source, 'text', '--host', 'fixture', '--chars', '5000')
        self.assertEqual(result.returncode, 0, result.stderr)
        log, = (self.root / 'state/cops/ssh').glob('*/stdout.log')
        wire = log.read_bytes()
        self.assertNotIn('cops_zlib', json.loads(wire))
        self.assertEqual(cops_remote.worker_packet(wire)['result']['values']['text'], text)

    def test_worker_large_fields_are_not_limited_by_one_exec_argument(self):
        import random
        source = self.root / "data '🌲'.json"
        key = random.Random(17).randbytes(110000).hex() + "\n' café"
        source.write_text(json.dumps({key: 42}))
        args = cops.parser('json').parse_args(['json', 'get', str(source), key, '--host', 'fixture', '--json'])
        script = cops_remote.worker_script(args)
        result = subprocess.run(['bash', '-s'], input=script, capture_output=True, env=self.env, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr[:200])
        packet = cops_remote.worker_packet(result.stdout)
        self.assertEqual(packet['result']['values'], {key: 42})
        self.assertEqual(packet['lines'], [])

    def test_large_worker_save_keeps_values_and_bounds_transport(self):
        source = self.root / 'many.json'
        rows = [{'id': i, 'status': 'complete', 'name': '🌲\nlog'} for i in range(4000)]
        source.write_text(json.dumps({'rows': rows}))
        dest = self.root / 'all.json'
        r = self.invoke('503', source, 'rows', '--host', 'fixture', '--chars', '10', '--save', dest)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(json.loads(r.stdout)['values']['rows']['truncated'])
        self.assertEqual(json.loads(dest.read_text())['values']['rows'], rows)
        log, = (self.root / 'state/cops/ssh').glob('*/stdout.log')
        self.assertLess(log.stat().st_size, source.stat().st_size // 3)
        self.assertEqual(cops_remote.worker_packet(log.read_bytes())['raw']['values']['rows'], rows)

    def test_worker_compresses_the_full_save_locally(self):
        import gzip
        source = self.root / 'input.json'
        source.write_text(json.dumps({'large': 'x' * 12000}))
        dest = self.root / 'local.json.gz'
        r = self.invoke('503', source, 'large', '--host', 'fixture', '--chars', '8', '--save-gz', dest)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(json.loads(r.stdout)['values']['large']['truncated'])
        result = json.loads(gzip.decompress(dest.read_bytes()))
        self.assertEqual(result['values']['large'], 'x' * 12000)
        self.assertIn('remote', result)

    def test_worker_packet_rejects_damaged_and_oversized_records(self):
        import base64
        import zlib
        plain = json.dumps(dict(cops_packet=1, result={'data': 'a' * 512}, lines=[])).encode()
        packed = zlib.compress(plain)
        def wrap(data):
            return json.dumps({'cops_zlib': base64.b64encode(data).decode()})
        self.assertEqual(cops_remote.worker_packet(wrap(packed)), json.loads(plain))
        for line in [wrap(packed[:-1]), wrap(packed + packed), wrap(zlib.compress(b'{}')),
                     '{"cops_zlib":1}', '{"cops_zlib":"!"}', '{"cops_zlib":"","other":1}']:
            with self.subTest(line=line), self.assertRaises(cops.CopsError):
                cops_remote.worker_packet(line)
        with patch.object(cops_remote, 'RECORD_LIMIT', len(plain)):
            with self.assertRaisesRegex(cops.CopsError, 'protocol record limit'):
                cops_remote.worker_packet(wrap(packed))

    def test_remote_journal_sends_text_once_and_preserves_warnings(self):
        journal = self.bin / 'journalctl'
        journal.write_text("#!/bin/sh\nprintf 'first record\\nsecond\\n\\n'\nprintf 'warning\\n' >&2\n")
        journal.chmod(0o755)
        saved = self.root / 'journal.json'
        response = self.invoke('service', 'log', 'fixture', '--host', 'fixture', '--save', saved)
        self.assertEqual(response.returncode, 0, response.stderr)
        self.assertEqual(response.stdout, f'first record\nsecond\n\nwarning\nSaved: {saved}\n')
        log, = (self.root / 'state/cops/ssh').glob('*/stdout.log')
        raw = log.read_bytes()
        self.assertEqual(raw.count(b'first record'), 1)
        packet = cops_remote.worker_packet(raw)
        self.assertEqual(packet['lines'], ['first record\nsecond\n', 'warning'])
        self.assertEqual(json.loads(saved.read_bytes()), packet['result'])
        for result in ({}, {'text': [], 'warning': ''}, {'text': 'ok', 'warning': None}):
            with self.assertRaises(cops.CopsError):
                cops_remote.worker_packet(json.dumps(dict(cops_packet=1, result=result, lines='journal')))

    def test_worker_index_falls_back_as_a_unit_after_edits_or_damage(self):
        source = Path(cops.__file__).resolve().parent
        index = self.root / 'build/worker-index.json'
        index.parent.mkdir()
        index.write_bytes(subprocess.check_output([sys.executable, source / 'native/worker_index.py']))
        modules = {'cops': 'src/cops_core.py', 'cops_inspect': 'src/cops_inspect.py'}
        (self.root / 'src').mkdir()
        for path in modules.values():
            shutil.copyfile(source / path, self.root / path)

        def load():
            return cops_remote.worker_sources(self.root, 'cops_inspect', 'service_state')

        original = {name: (self.root / path).read_text() for name, path in modules.items()}
        for name, subset in load().items():
            self.assertLess(len(subset), len(original[name]) // 2)
            compile(subset, name, 'exec')
        for name in modules:
            path = self.root / modules[name]
            path.write_text('# edited\n' + original[name])
            self.assertEqual(load(), {**original, name: path.read_text()})
            path.write_text(original[name])
        data = json.loads(index.read_bytes())
        data['cops_inspect.service_state']['cops'][1].pop()
        for contents in (json.dumps(data), '{', '[]'):
            index.write_text(contents)
            self.assertEqual(load(), original)
        index.unlink()
        self.assertEqual(load(), original)

    def test_system_worker_routes_without_installed_helpers(self):
        (self.bin / 'python3').symlink_to(sys.executable)
        for name, script in {
            'systemctl': """case "$2" in
is-active) echo active ;;
is-enabled) echo enabled ;;
list-timers) echo '[]' ;;
show) case "$3" in
  --property=MainPID) echo MainPID=12 ;;
  --property=LoadState,*TasksCurrent) echo Id=fixture; echo MainPID=12; echo TasksCurrent=7 ;;
  *) echo Id=fixture ;;
  esac ;;
*) exit 2 ;;
esac""",
            'journalctl': 'echo ready',
            'ps': 'echo 00:01 1.5 22',
        }.items():
            path = self.bin / name
            path.write_text('#!/bin/sh\n' + script + '\n')
            path.chmod(0o700)
        cases = [
            ('service active fixture', 'active', 'active'),
            ('service enabled fixture', 'enabled', 'enabled'),
            ('service props fixture Id', 'lines', ['Id=fixture']),
            ('service pid fixture', 'pid', 12),
            ('service state fixture', 'units', [{'Id': 'fixture'}]),
            ('service state fixture -u', 'units', [{'Id': 'fixture', 'MainPID': '12', 'TasksCurrent': '7'}]),
            ('service timers', 'timers', []),
            ('service log fixture', 'text', 'ready'),
            ('process usage 1', 'rss_kib', 22),
        ]
        if os.path.islink('/proc/self/cwd'):
            cases.append((f'process cwd {os.getpid()}', 'cwd', os.getcwd()))
        if os.path.islink('/proc/self/exe'):
            cases.append((f'process exe {os.getpid()}', 'exe', os.readlink('/proc/self/exe')))
        for query, key, expected in cases:
            with self.subTest(query=query):
                words = query.split()
                args = cops.parser(words[0]).parse_args([*words, '--json', '--host', 'fixture'])
                script = cops_remote.worker_script(args)
                result = subprocess.run(['/bin/bash', '-s'], input=script, capture_output=True,
                                        env={**self.env, 'PATH': str(self.bin)}, timeout=10)
                self.assertEqual(result.returncode, 0, result.stderr[:200])
                self.assertEqual(cops_remote.worker_packet(result.stdout)['result'][key], expected)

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
        filtered = self.invoke('50', project, '--host', 'fixture', '-g', 'elsewhere', '--json')
        self.assertEqual(filtered.returncode, 0, filtered.stderr)
        self.assertEqual(json.loads(filtered.stdout)['pathspecs'], ['elsewhere'])
        self.assertTrue(json.loads(filtered.stdout)['passed'])
        blocked = self.invoke('50', project, '--host', 'fixture', '-g', 'sample', '--save', project / 'sample')
        self.assertEqual(blocked.returncode, 2, blocked.stderr)
        self.assertEqual((project / 'sample').read_text(), 'test  \n')

    def test_remote_process_and_disk_inspection(self):
        for args in [('process', 'inspect', os.getpid()), ('disk', 'inspect', self.root)]:
            with self.subTest(command=args[0]):
                if args[0] == 'disk' and not cops_inspect.du_command():
                    args = (*args, '--filesystem')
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

    def test_macos_disk_tool_selection(self):
        tools = {'du': '/usr/bin/du'}
        with patch.object(sys, 'platform', 'darwin'), patch.object(shutil, 'which', side_effect=tools.get), \
             patch.object(os.path, 'realpath', side_effect=str):
            with self.assertRaisesRegex(cops.CopsError, 'GNU du.*--filesystem'):
                cops_inspect.scan_du(str(self.root), 1, 10)
            tools['gdu'] = '/opt/homebrew/bin/gdu'
            self.assertEqual(cops_inspect.du_command(), tools['gdu'])
            tools['du'] = '/custom/bin/du'
            self.assertEqual(cops_inspect.du_command(), tools['du'])

    @unittest.skipUnless(cops_inspect.du_command(), 'directory allocation requires GNU du')
    def test_disk_names_sizes_and_limit(self):
        directory = self.root / 'data'; directory.mkdir()
        (directory / 'a\nname').write_bytes(b'a' * 8192)
        (directory / 'directory').mkdir(); (directory / 'directory/file').write_bytes(b'b' * 32768)
        result = self.invoke('disk', 'inspect', directory, '--limit', 1, '--json')
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data['entries_total'], 2); self.assertEqual(len(data['entries']), 1)
        self.assertTrue(data['complete']); self.assertGreater(data['filesystem']['total_bytes'], 0)
        self.assertEqual(data['entries'][0]['path'], str((directory / 'directory').resolve()))

    def test_capacity_skips_du_and_bounded_inspections_save_the_full_order(self):
        directory = self.root / 'capacity'
        directory.mkdir()
        with patch.object(cops_inspect, 'scan_du', side_effect=AssertionError('unexpected walk')):
            code, out, _ = self.main('7', '-f', directory, '--json')
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)['filesystem']['total_bytes'], shutil.disk_usage(directory).total)
        tool = self.bin / 'du'
        tool.write_text("#!/bin/sh\nprintf '%s\\0' '9\tfirst' '5\tsmall' '9\tsecond' '17\tlarge' '1\tlate'\n")
        tool.chmod(0o700)
        for flags in ([], ['--host', 'fixture']):
            dest = self.root / 'all.json'
            cmd = ['disk', 'inspect', directory, '-n2', '--json', *flags]
            for save in ([], ['--save', dest]):
                result = self.invoke(*cmd, *save)
                self.assertEqual(result.returncode, 0, result.stderr)
                view = json.loads(result.stdout)
                self.assertEqual(view['entries_total'], 5)
                self.assertEqual([v['path'] for v in view['entries']], ['large', 'first'])
            self.assertEqual([v['path'] for v in json.loads(dest.read_text())['entries']],
                             ['large', 'first', 'second', 'small', 'late'])
            fs = self.invoke(*cmd, '-f')
            self.assertEqual(fs.returncode, 0, fs.stderr)
            self.assertNotIn('entries', json.loads(fs.stdout))

    def test_disk_partial_records_errors_and_timeouts(self):
        tool = self.bin / 'du'
        tool.write_text(f'#!{sys.executable}\n' + r'''
import os, sys
assert os.environ['LC_ALL'] == 'C'
os.write(1, b'bad\0' + b'11\tfirst\0' * 20000 + b'31\tlong\t')
os.write(2, b' ' * 100000 + b'\xc3')
os.write(1, 'µ\nlast\0'.encode() + b'99\t' + os.fsencode(sys.argv[-1]) + b'\0')
os.write(2, b'\xa9' + b'!' * 120000)
sys.exit(1)
''')
        tool.chmod(0o700)
        for extra in ([], ['--host', 'fixture']):
            r = self.invoke('507', self.root, '-n2', *extra)
            self.assertEqual(r.returncode, 2, r.stderr)
            data = json.loads(r.stdout)
            self.assertEqual(data['allocated_bytes'], 99)
            self.assertFalse(data['complete'])
            self.assertFalse(data['timed_out'])
            self.assertEqual(data['error'], 'é' + '!' * 1199)
            self.assertEqual(data['entries_total'], 20001)
            self.assertEqual([e['path'] for e in data['entries']], ['long\tµ\nlast', 'first'])

        tool.write_text("#!/bin/sh\nprintf '8\\tok\\000900\\tunfinished'\nexec 1>&-\nexec /bin/sleep 10\n")
        r = self.invoke('507', self.root, '--timeout', '0.5')
        self.assertEqual(r.returncode, 124, r.stderr)
        data = json.loads(r.stdout)
        self.assertTrue(data['timed_out'])
        self.assertFalse(data['complete'])
        self.assertEqual(data['entries_total'], 1)
        self.assertEqual(data['entries'], [{'path': 'ok', 'allocated_bytes': 8}])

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

        raw.update(state='OPEN', isDraft=True, mergeStateStatus='BLOCKED', reviewDecision='REVIEW_REQUIRED',
                   url='https://example.invalid/owner/repo/pull/1')
        with patch.object(cops_inspect, 'run', return_value=SimpleNamespace(stdout=json.dumps(raw))) as read:
            code, out, err = self.main('100', '-q', 1, '--limit', 1)
        self.assertEqual(code, 0, err)
        self.assertNotIn('--repo', read.call_args.args[0])
        self.assertNotIn('files', read.call_args.args[0][-1])
        self.assertEqual(out.splitlines(), [
            '#1 OPEN DRAFT merge=BLOCKED review=REVIEW_REQUIRED passed=1 failed=1 pending=1 abc',
            'failed\tfailed', '+1'])
        with patch.object(cops_inspect, 'run', return_value=SimpleNamespace(stdout=json.dumps(raw))):
            self.assertEqual(self.main('100', '-qn0', 1)[:2], (0, out.splitlines()[0] + '\n'))
            totals = json.loads(self.main('600', '-n0', 1)[1])
            self.assertEqual([totals[k] for k in ('checks', 'reviews', 'files')], [[], [], []])
            self.assertEqual((totals['reviews_total'], totals['checks_total'], totals['changedFiles']), (1, 3, 3))
        raw['statusCheckRollup'] = []
        with patch.object(cops_inspect, 'run', return_value=SimpleNamespace(stdout=json.dumps(raw))):
            code, out, err = self.main('600', '-q', 1)
        self.assertEqual(code, 0, err)
        data = json.loads(out)
        self.assertEqual((data['repository'], data['checks_total'], data['checks']), ('owner/repo', 0, []))

    def test_brief_pr_batch_checks_every_head_before_reporting(self):
        page = dict(totalCount=1, nodes=[dict(name='test', status='QUEUED', conclusion=None)])
        commit = dict(oid='abc', statusCheckRollup=dict(contexts=page))
        pr = dict(number=4, url='https://example.invalid/o/r/pull/4', state='OPEN', headRefOid='abc',
                  reviewDecision=None, isDraft=False, mergeStateStatus='UNKNOWN',
                  commits=dict(nodes=[dict(commit=commit)]))
        repo = dict(p0=pr, p1=dict(pr, number=5))
        with patch('cops_github.run') as read:
            read.return_value.stdout = json.dumps(dict(data=dict(repository=repo)))
            code, out, err = self.main('600', '-q', 4, 5)
            self.assertEqual(code, 0, err)
            pulls = json.loads(out)['pulls']
            self.assertEqual([p['number'] for p in pulls], [4, 5])
            self.assertEqual(pulls[0]['checks'][0]['conclusion'], '')
            read.assert_called_once()
            repo['p1']['headRefOid'] = 'changed'
            read.return_value.stdout = json.dumps(dict(data=dict(repository=repo)))
            self.assertEqual(self.main('100', '-qn0', 'o/r', 4, 5)[:2], (2, ''))


if __name__ == '__main__':
    unittest.main()
