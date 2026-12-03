"""Exercise native process command parity without a Python executable on PATH."""
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / 'build/cops'
PID = '2147483600'


@unittest.skipUnless(BINARY.is_file(), 'build the native CLI with make')
class NativeProcessReadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        base = Path(tmp.name)
        cls.native_bin = base / 'native'
        cls.native_bin.mkdir()
        for name in ('c', '132', '133', '632', '633'):
            (cls.native_bin / name).symlink_to(BINARY)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.bin = Path(tmp.name)

    def fake_ps(self, *, usage='', health='', tree='', failure=None):
        def branch(row):
            return f"printf '%s' {shlex.quote(row)}" if row else 'exit 1'

        script = "#!/bin/sh\n[ \"$LC_ALL\" = C ] || exit 98\n"
        script += "case \"$*\" in\n"
        for args, row, name in [
            (f'-p {PID} -o etime=,pcpu=,rss=', usage, 'usage'),
            (f'-p {PID} -o pid=,stat=,etime=,pcpu=,rss=', health, 'health'),
            ('-e -o pid=,ppid=,stat=,etime=,pcpu=,rss=,args=', tree, 'tree'),
        ]:
            action = (
                "printf '  permission denied  \\n' >&2; exit 3" if failure == name
                else branch(row)
            )
            script += f'{shlex.quote(args)}) {action};;\n'
        script += "*) printf 'unexpected arguments\\n' >&2; exit 99;;\nesac\n"
        path = self.bin / 'ps'
        path.write_text(script)
        path.chmod(0o755)

    def compare(self, *args):
        env = {**os.environ, 'LC_ALL': 'C.UTF-8', 'PYTHONUTF8': '1'}
        path = str(self.bin) + os.pathsep + os.environ['PATH']
        command = args[1:] if args[0] == 'c' else args
        reference = subprocess.run([ROOT / 'cops.py', *command], capture_output=True,
                                   env={**env, 'PATH': path})
        native = subprocess.run([self.native_bin / args[0], *args[1:]], capture_output=True,
                                env={**env, 'PATH': str(self.bin)})
        self.assertEqual((native.returncode, native.stdout, native.stderr),
                         (reference.returncode, reference.stdout, reference.stderr), args)
        return native

    def test_usage_live_missing_and_ps_failure(self):
        self.fake_ps(usage='  01:45 006.7 0004096 \n')
        self.assertEqual(self.compare('132', PID).stdout, b'01:45\t006.7\t0004096\n')
        self.assertEqual(self.compare('632', PID).stdout,
                         b'{"pid":2147483600,"alive":true,"elapsed":"01:45","cpu_percent":6.7,"rss_kib":4096}\n')
        self.compare('c', 'process', 'usage', '--json', PID)
        self.fake_ps()
        missing = self.compare('132', PID)
        self.assertEqual((missing.returncode, missing.stdout), (1, b'\n'))
        self.compare('632', PID)
        self.fake_ps(failure='usage')
        self.assertEqual(self.compare('632', PID).stderr, b'cops: permission denied\n')

    def test_inspect_breadth_first_order_ancestors_and_command_bounds(self):
        self.fake_ps(health=f'{PID} Ss 01:45 6.7 4096\n', tree=(
            '39 41 R 00:00 1.5 22 child-of-first\n'
            f'41 {PID} Sl 00:40 0.0 12 first\twith whitespace  \n'
            f'{PID} 7 Ss 01:45 6.7 4096 "🚀" \x7f\n'
            '7 3 S 11:14 1.1 7 parent\n'
            f'42 {PID} Z 00:06 0.0 0 dead\n'
            '3 0 S 11:15 0.0 8 grandparent\n'
            f'40 41 X 00:07 0.0 5 {"é" * 401}\n'
        ))
        result = self.compare('633', '--limit=4', PID)
        payload = json.loads(result.stdout)
        self.assertEqual([r['pid'] for r in payload['ancestors']], [7, 3])
        self.assertEqual([r['pid'] for r in payload['descendants']], [41, 42, 39, 40])
        self.assertEqual(payload['descendants'][-1]['command'], 'é' * 400)
        self.assertFalse(payload['descendants'][-1]['alive'])
        self.assertEqual(payload['descendants'][0]['command'], 'first\twith whitespace  ')
        result = self.compare('133', PID, '--limit', '2')
        self.assertIn(b'\\ud83d\\ude80', result.stdout)
        self.assertIn(b'\\u007f', result.stdout)
        self.assertIn(b'Descendants: 4\n', result.stdout)
        self.compare('c', '--json', 'process', 'inspect', PID, '--limit', '1')

    def test_inspect_missing_zombie_and_disappearing_root(self):
        self.fake_ps()
        self.compare('133', PID)
        self.compare('633', PID)
        self.fake_ps(health=f'{PID} Z+ 00:10 0.0 0\n')
        result = self.compare('633', PID)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)['process']['state'], 'Z+')
        self.fake_ps(health=f'{PID} S 00:20 2.0 17\n', tree=f'63 {PID} S 00:05 1.0 11 child\n')
        result = self.compare('633', PID)
        payload = json.loads(result.stdout)
        self.assertEqual(payload['process']['command'], '')
        self.assertEqual(payload['descendants_total'], 1)
        self.assertEqual(set(payload['details']['unavailable']), {'io', 'cgroup'})

    def test_inspect_ps_errors_and_subsecond_timeout_fallback(self):
        self.fake_ps(failure='health')
        self.assertEqual(self.compare('133', PID).stderr, b'cops: ps: permission denied\n')
        self.fake_ps(health=f'{PID} S 00:20 2.0 17\n', failure='tree')
        self.assertEqual(self.compare('633', PID).stderr, b'cops: ps -e -o: permission denied\n')
        path = self.bin / 'ps'
        path.write_text('#!/bin/sh\nexec /bin/sleep 1\n')
        result = subprocess.run([self.native_bin / '632', PID, '--timeout', '0.03'], capture_output=True,
                                env={**os.environ, 'PATH': str(self.bin) + os.pathsep + os.environ['PATH']})
        self.assertEqual(result.returncode, 124)
        self.assertIn(b"'etime=,pcpu=,rss=']' timed out after", result.stderr)

    def test_real_local_process_usage_and_details_without_python(self):
        (self.bin / 'ps').symlink_to(shutil.which('ps'))
        pid = str(os.getpid())
        for cmd in ('632', '633'):
            args = [pid, '--limit', '1'] if cmd == '633' else [pid]
            result = subprocess.run([self.native_bin / cmd, *args], capture_output=True,
                                    env={**os.environ, 'PATH': str(self.bin)})
            self.assertEqual(result.returncode, 0, result.stderr)
            payload = json.loads(result.stdout)
            root = payload if cmd == '632' else payload['process']
            self.assertEqual(root['pid'], int(pid))
            self.assertTrue(root['alive'])
            if cmd == '633':
                self.assertIn('cgroup', payload['details'])
