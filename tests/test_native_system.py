"""Local capacity and service shortcuts with no real service-manager access."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
NATIVE = ROOT / 'build/cops'


@unittest.skipUnless(NATIVE.exists(), 'build the native CLI with make')
class SystemReadTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        ctl = self.base / 'systemctl'
        ctl.write_text("#!/bin/sh\n"
                       "printf '%s\\0' \"$LC_ALL\" \"$@\" >> calls\n"
                       "printf '%s' \"$RESULT\"\nprintf '%s' \"$DIAGNOSTIC\" >&2\nexit \"$STATUS\"\n")
        ctl.chmod(0o700)
        (self.base / 'journalctl').symlink_to(ctl)
        self.env = {**os.environ, 'PATH': tmp.name, 'XDG_STATE_HOME': tmp.name, 'LC_ALL': 'C.UTF-8'}

    def compare(self, *words, output='', error='', status=0, expected=None, backend=False):
        def run(cmd):
            path = self.base / 'calls'
            path.unlink(missing_ok=True)
            env = dict(self.env, RESULT=output, DIAGNOSTIC=error, STATUS=str(status))
            if backend:
                env['PATH'] += os.pathsep + str(Path(sys.executable).parent)
            result = subprocess.run([*cmd, *words], cwd=self.base, capture_output=True, env=env, timeout=10)
            calls = path.read_bytes().decode().split('\0')[:-1] if path.exists() else []
            return result.returncode, result.stdout, result.stderr, calls
        ref = run([sys.executable, ROOT / 'cops.py'])
        got = run([NATIVE])
        self.assertEqual(got, ref, words)
        if expected is not None:
            self.assertEqual(got[3], ['C', *expected])
        return got[:3]

    def test_usage_in_one_state_query(self):
        if b'68' not in subprocess.check_output([NATIVE, '--native-ids']).split():
            self.skipTest('native JSON unavailable')
        fields = 'LoadState,Id,ActiveState,SubState,ExecMainStatus,MainPID,MemoryCurrent,CPUUsageNSec,TasksCurrent'
        props = ('Id=a.service\nLoadState=loaded\nExecMainStatus=0\nSubState=running\n'
                 'MainPID=42\nTasksCurrent=6\nCPUUsageNSec=9999999900\nActiveState=active\nMemoryCurrent=456\n\n'
                 'LoadState=not-found\nId=b.service\nActiveState=inactive\nSubState=dead\nMainPID=0\n')
        result = self.compare('144', '-u', 'a', 'b', output=props, status=4,
                              expected=['--user', 'show', '--property=' + fields, '--', 'a', 'b'])
        self.assertEqual(result, (1, b'a.service\tactive\trunning\t0\t42\t456\t9999999900\t6\n'
                                     b'b.service\tinactive\tdead\t\t0\t\t\t\tnot-found\n', b''))
        code, out, _ = self.compare('644', 'a', 'b', '--usage', '--system', output=props,
                                    expected=['--system', 'show', '--property=' + fields, '--', 'a', 'b'])
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out)['units'][0]['MemoryCurrent'], '456')
        self.compare('144', 'a', output='Something=x\n\nId=three\nId=a=x\n')
        self.compare('144', 'a', status=4)
        self.compare('644', 'a', status=7, error='é' * 1300)

    def test_journal_and_timer_reads(self):
        if b'68' not in subprocess.check_output([NATIVE, '--native-ids']).split():
            self.skipTest('native JSON unavailable')
        self.compare('145', 'api', '-n3', '--since', '1 hour ago', '--system',
                     output='🎶\n\nlast\n\n', error=' limited\n',
                     expected=['--system', '--no-pager', '--output=cat', '--unit', 'api',
                               '--lines', '3', '--since', '1 hour ago'])
        self.compare('645', 'api', output='🌙\r\n\nlast\n', error='warning\n')
        self.compare('145', 'api', output='\n')
        self.compare('645', 'api', status=2, error='access denied\n')
        self.compare('146', 'f*', 'g*', '--all', output='  Fri    16:00   foo\t log\n\n  Sat  10:00\n',
                     expected=['--user', 'list-timers', '--no-pager', '--all', '--no-legend', '--', 'f*', 'g*'])
        self.compare('646', '--system', output='[{"unit":"foo.timer","last":null,"next":123456}]',
                     expected=['--system', 'list-timers', '--no-pager', '--output=json', '--'])
        self.compare('146', '--all', status=3)

    def test_unusual_service_responses_are_consumed_once(self):
        self.compare('144', 'a', output='Id=α\r\nLoadState=loaded\r\n', backend=True,
                     expected=['--user', 'show', '--property=LoadState,Id,ActiveState,SubState,ExecMainStatus', '--', 'a'])
        self.compare('646', output='not JSON', backend=True,
                     expected=['--user', 'list-timers', '--no-pager', '--output=json', '--'])
        self.compare('145', 'a', error='\u00a0limited\u00a0', output='hello\n', backend=True,
                     expected=['--user', '--no-pager', '--output=cat', '--unit', 'a', '--lines', '20'])

    def test_local_scopes_status_and_literal_unit(self):
        unit = 'a b.service'
        self.compare('140', unit, output='MainPID=01234\n',
                     expected=['--user', 'show', '--property=MainPID', '--', unit])
        self.compare('640', '--system', unit, output='MainPID=0\n',
                     expected=['show', '--property=MainPID', '--', unit])
        for name in ('141', '641', '142', '642'):
            word = 'active' if name.endswith('1') else 'enabled'
            self.compare(name, unit, status=3, output='in' + word + '\n',
                         expected=['--user', 'is-' + word, '--', unit])
        self.compare('service', 'props', unit, 'Id', 'ActiveState', '--system',
                     output='Id=sample\nActiveState=active\n',
                     expected=['show', '--property=Id', '--property=ActiveState', '--', unit])

    def test_property_lines_and_diagnostics(self):
        for raw in ('', '\n', 'Key=🌙\r\nSecond=\n\n', 'Key=abc\u2028two\x85next\fEnd=last'):
            self.compare('143', 'x', 'Key', 'Second', output=raw)
            self.compare('643', 'x', 'Key', 'Second', output=raw)
        self.compare('643', 'x', 'Id', output='Id=abc\n' * 1500)
        self.compare('140', 'x', output='MainPID=unknown')
        self.compare('140', 'x', status=1, error='unable to load\n')
        self.compare('141', 'x', status=4)
        self.compare('642', 'x', status=1, error='missing unit\n', output='disabled\n')
        self.compare('143', 'x', '--system', 'Id', status=7, error='é' * 1300)
        self.compare('143', 'x', 'Name=bad', backend=True)
        self.compare('643', 'x', 'Name', '--save', 'saved', output='Name=test\n', backend=True)

    def test_capacity_is_query_only_for_directory_file_and_symlink(self):
        p = self.base / 'ü file'
        p.touch()
        (self.base / 'alias').symlink_to(p)
        for item in ('.', 'alias', p.name):
            result = subprocess.run([NATIVE, '507', item, '-f'], cwd=self.base, env=self.env,
                                    capture_output=True, check=True)
            data = json.loads(result.stdout)
            resolved = str((self.base / item).resolve())
            self.assertEqual(data['path'], resolved)
            self.assertEqual(data.get('file'), None if item == '.' else resolved)
            usage = data['filesystem']
            self.assertEqual(usage['total_bytes'], shutil.disk_usage(resolved).total)
            self.assertLessEqual(usage['used_bytes'] + usage['free_bytes'], usage['total_bytes'])
            self.assertNotIn('entries', data)
        text = subprocess.check_output([NATIVE, '7', '--filesystem'], cwd=self.base, env=self.env)
        self.assertRegex(text, rb'^\d+ free \d+ used \d+ total bytes\n$')
