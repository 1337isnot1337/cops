"""Actions summaries, watch updates and deadlines against local gh responses."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import cops
import cops_github


BINARY = Path(__file__).resolve().parents[1] / 'build/cops'


def snapshot(step='build', done=False):
    state, end = ('completed', 'failure') if done else ('in_progress', '')
    return dict(databaseId=42, attempt=2, status=state, conclusion=end, workflowName='CI',
                displayTitle='fixture', headBranch='main', headSha='abc', url='test', jobs=[
                    dict(databaseId=1, name='lint', status='completed', conclusion='success'),
                    dict(databaseId=2, name='docs', status='queued', conclusion=''),
                    dict(databaseId=3, name='check\ttests', status=state, conclusion=end, steps=[
                        dict(name='install', status='completed', conclusion='success'),
                        dict(name=step, status=state, conclusion=end)]),
                    dict(databaseId=4, name='test', status='completed', conclusion='failure',
                         steps=[dict(name='🧪\nverify', status='completed', conclusion='failure')])])


def invoke(*args):
    out = io.StringIO()
    with redirect_stdout(out):
        rc = cops.main(list(args))
    return rc, out.getvalue()


class RunBriefTests(unittest.TestCase):
    def test_watch_pins_latest_and_omits_repeated_job_lines(self):
        raw = [[dict(databaseId=42)], snapshot(), snapshot(), snapshot('link'), snapshot('test', True)]
        with (patch.object(cops_github, 'run', side_effect=[subprocess.CompletedProcess(
                [], 0, stdout=json.dumps(data)) for data in raw]) as gh, patch.object(cops_github.time, 'sleep')):
            code, out = invoke('86', '-q', '-w', 'ci.yml', '-bmain', '-c', 'abc')
        self.assertEqual(code, 3)
        self.assertEqual(gh.call_count, len(raw))
        self.assertTrue(all('--repo' not in call.args[0] for call in gh.call_args_list))
        self.assertEqual(gh.call_args_list[0].args[0][-6:], ['--workflow', 'ci.yml', '--branch', 'main', '--commit', 'abc'])
        self.assertTrue(all(c.args[0][1:4] == ['run', 'view', '42'] for c in gh.call_args_list[1:]))
        self.assertEqual(out.count('42.2\t'), 3)
        self.assertEqual(out.count('🧪\\nverify'), 1)
        self.assertIn('in_progress\t3\tcheck\\ttests\tlink (in_progress)', out)
        self.assertIn('failure\t3\tcheck\\ttests\ttest (failure)', out)
        self.assertNotIn('lint', out)
        self.assertNotIn('install', out)

    def test_brief_json_includes_all_counts_and_save_keeps_original(self):
        raw = dict(snapshot(), url='https://github.com/o/r/actions/runs/42')
        with tempfile.TemporaryDirectory() as tmp:
            saved = Path(tmp) / 'run'
            with patch.object(cops_github, 'run', return_value=subprocess.CompletedProcess(
                    [], 0, stdout=json.dumps(raw))):
                rc, out = invoke('585', '42', '--brief', '-n1', '--save', str(saved))
            self.assertEqual(rc, 0)
            data = json.loads(out)
            self.assertEqual(data['repository'], 'o/r')
            self.assertEqual(data['jobs_more'], 1)
            self.assertEqual(data['job_totals'], dict(success=1, queued=1, in_progress=1, failure=1))
            self.assertEqual(data['jobs'], [dict(id=4, name='test', state='failure',
                                                  steps=[dict(name='🧪\nverify', state='failure')])])
            self.assertNotIn('headSha', data)
            self.assertEqual(json.loads(saved.read_bytes()), raw)

    def test_selection_and_first_poll_share_one_deadline(self):
        now = [10.]
        budgets = []

        def read(command, timeout, **kwargs):
            budgets.append(timeout)
            now[0] += .75
            if command[2] == 'list':
                return subprocess.CompletedProcess(command, 0, b'[{"databaseId":42}]', b'')
            raise subprocess.TimeoutExpired(command, timeout)

        with (patch('cops.time.monotonic', side_effect=lambda: now[0]), patch('cops.subprocess.run', side_effect=read)):
            code, out = invoke('586', 'o/r', '--timeout', '1')
        self.assertEqual(code, 124)
        self.assertEqual(json.loads(out)['read_event'], 'timeout')
        self.assertEqual(budgets, [1, .25])

    @unittest.skipUnless(BINARY.is_file(), 'build COPS first')
    def test_explicit_watch_streams_changes_once_and_returns_completion_status(self):
        if b'70' not in subprocess.check_output([BINARY, '--native-ids']).splitlines():
            self.skipTest('Jansson required')
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            tool = base / 'gh'
            tool.write_text('#!/bin/sh\nread n < count\nprintf "%d\\n" "$((n+1))" >count\n/bin/cat "$n"\n')
            tool.chmod(0o700)
            env = dict(os.environ, PATH=tmp)
            count = base / 'count'
            for flags in [('86', '-q'), ('586',), ('86',), ('586', '-q')]:
                args = (flags[0], 'o/r', '42', *flags[1:], '--interval', '0.002', '--timeout', '6')
                terminal = dict(snapshot('link', True), conclusion='success' if flags[0] == '586' else 'failure')
                raw = [snapshot(), snapshot(), snapshot('link'), dict(snapshot('link'), attempt=3), terminal]
                for i, data in enumerate(raw):
                    (base / str(i)).write_text(json.dumps(data))
                count.write_text('0\n')
                with (patch.object(cops_github, 'run', side_effect=[subprocess.CompletedProcess(
                        [], 0, stdout=json.dumps(data)) for data in raw]), patch.object(cops_github.time, 'sleep')):
                    code, text = invoke(*args)
                with self.subTest(args=args):
                    p = subprocess.run([BINARY, *args], cwd=tmp, env=env, capture_output=True, timeout=10)
                    self.assertEqual((p.returncode, p.stdout, p.stderr), (code, text.encode(), b''))
                    self.assertEqual(int(count.read_text()), len(raw))

    @unittest.skipUnless(BINARY.is_file(), 'build COPS first')
    def test_filtered_watch_pins_the_run_and_single_lookup_handles_no_match(self):
        if b'70' not in subprocess.check_output([BINARY, '--native-ids']).splitlines():
            self.skipTest('Jansson required')
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            tool = base / 'gh'
            tool.write_text('''#!/bin/sh
echo "$@" >> trace
if [ "$2" = list ]; then exec /bin/cat selection; fi
[ "$3" = 42 ] || exit 2
echo '[{"databaseId":99}]' > selection
if [ -f seen ]; then exec /bin/cat final; fi
echo y > seen
exec /bin/cat pending
''')
            tool.chmod(0o700)
            (base / 'pending').write_text(json.dumps(snapshot()))
            (base / 'final').write_text(json.dumps(snapshot(done=True)))
            (base / 'selection').write_text('[{"databaseId":42}]')

            def run(*args):
                return subprocess.run([BINARY, *args], env=dict(os.environ, PATH=tmp), cwd=tmp,
                                      capture_output=True, timeout=8)

            result = run('586', 'o/r', '-bmain', '--workflow=checks', '-c', 'abc', '--interval=.005')
            self.assertEqual((result.returncode, result.stderr), (3, b''))
            self.assertEqual([json.loads(line)['read_event'] for line in result.stdout.splitlines()],
                             ['snapshot', 'change'])
            select, first, second = (base / 'trace').read_text().splitlines()
            self.assertEqual(select, 'run list --repo o/r --all --limit 1 --json databaseId '
                                     '--workflow checks --branch main --commit abc')
            self.assertEqual(first, second)
            self.assertIn('run view 42 ', first)
            (base / 'selection').write_text('[]')
            for args, repo in [(('585', 'o/r'), 'o/r'), (('585',), None)]:
                result = run(*args)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(json.loads(result.stdout), dict(repository=repo, read_event='no_match'))

    @unittest.skipUnless(BINARY.is_file(), 'build COPS first')
    def test_watch_fallback_keeps_previous_event_and_selected_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            tool = base / 'gh'
            tool.write_text('''#!/bin/sh
echo "$2:$3" >> trace
if [ "$2" = list ]; then echo '[{"databaseId":42}]'; exit; fi
if [ -f seen ]; then exec /bin/cat final; fi
echo y > seen
exec /bin/cat pending
''')
            tool.chmod(0o700)
            (base / 'pending').write_text(json.dumps(snapshot()))
            terminal = snapshot(done=True)
            # The native string reader defers embedded NULs.
            terminal['jobs'][0]['name'] = 'lint\0check'
            (base / 'final').write_text(json.dumps(terminal))
            p = subprocess.run([BINARY, '586', '--branch', 'main', '--interval=.001'], cwd=tmp,
                               env=dict(os.environ, PATH=tmp + os.pathsep + os.environ['PATH']),
                               capture_output=True, timeout=12)
            self.assertEqual((p.returncode, p.stderr), (3, b''))
            first, last = map(json.loads, p.stdout.splitlines())
            self.assertEqual((first['read_event'], last['read_event']), ('snapshot', 'change'))
            self.assertIn('lint\0check', [j['name'] for j in last['jobs']])
            self.assertEqual((base / 'trace').read_text().splitlines(), ['list:--all', 'view:42', 'view:42'])

    @unittest.skipUnless(BINARY.is_file(), 'build COPS first')
    def test_explicit_watch_timeout_includes_last_snapshot(self):
        if b'70' not in subprocess.check_output([BINARY, '--native-ids']).splitlines():
            self.skipTest('Jansson required')
        with tempfile.TemporaryDirectory() as tmp:
            tool = Path(tmp) / 'gh'
            tool.write_text('#!/bin/sh\n/bin/cat run\n')
            tool.chmod(0o700)
            (Path(tmp) / 'run').write_text(json.dumps(snapshot()))
            p = subprocess.run([BINARY, '586', 'o/r', '42', '--interval=10', '--timeout=0.5'],
                               cwd=tmp, env=dict(os.environ, PATH=tmp), capture_output=True, timeout=5)
            self.assertEqual((p.returncode, p.stderr), (124, b''))
            first, last = map(json.loads, p.stdout.splitlines())
            self.assertEqual(first['read_event'], 'snapshot')
            self.assertEqual(last, dict(first, read_event='timeout'))

    @unittest.skipUnless(BINARY.is_file(), 'build COPS first')
    def test_explicit_run_matches_reference_without_python_or_second_fetch(self):
        if b'70' not in subprocess.check_output([BINARY, '--native-ids']).splitlines():
            self.skipTest('Jansson required')
        with tempfile.TemporaryDirectory() as tmp:
            tool = Path(tmp) / 'gh'
            tool.write_text('#!/bin/sh\nprintf "%s\\0" "$@" >> calls\n/bin/cat payload\n')
            tool.chmod(0o700)
            # A failure at the end must displace earlier successful jobs,
            # even when the response spans several input buffers.
            large = snapshot()
            ok = dict(large['jobs'][0], steps=[dict(status='completed', conclusion='success',
                                                    name='install ' + 'x' * 150)] * 16)
            large['jobs'][:0] = [dict(ok, databaseId=100 + i) for i in range(100)]
            for data in [snapshot(), snapshot('test', True), dict(snapshot(), jobs=[]), large]:
                data['url'] = 'https://github.com/o/r/actions/runs/42'
                (Path(tmp) / 'payload').write_text(json.dumps(data))
                for args in [('85', 'o/r', '42'), ('585', 'o/r', '42', '-n2'),
                             ('85', 'o/r', '42', '-q', '-n1'), ('585', '42', '--brief')]:
                    with self.subTest(args=args):
                        with patch.object(cops_github, 'run', return_value=subprocess.CompletedProcess(
                                [], 0, stdout=json.dumps(data))) as gh:
                            expected, body = invoke(*args)
                        log = Path(tmp) / 'calls'
                        log.write_bytes(b'')
                        p = subprocess.run([BINARY, *args], cwd=tmp, env=dict(os.environ, PATH=tmp),
                                           capture_output=True, timeout=15)
                        self.assertEqual((p.returncode, p.stdout, p.stderr), (expected, body.encode(), b''))
                        self.assertEqual(log.read_bytes().split(b'\0')[:-1], list(map(os.fsencode, gh.call_args.args[0][1:])))
