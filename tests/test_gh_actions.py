"""A local gh stand-in checks both the request and the rendered response."""
from contextlib import chdir, redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import cops


BINARY = Path(__file__).resolve().parents[1] / 'build/cops'


@unittest.skipUnless(BINARY.is_file(), 'build COPS first')
class ActionsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(chdir(tmp.name))
        self.bin = tmp.name
        self.enterContext(patch.dict(os.environ, PATH=tmp.name + ':' + os.environ['PATH'],
                                     XDG_STATE_HOME=tmp.name, STATUS='0', NO_COLOR='1'))
        if b'70' not in subprocess.check_output([BINARY, '--native-ids']).splitlines():
            self.skipTest('Jansson required')
        Path('gh').write_text('#!/bin/sh\nprintf "%s\\0" "$@" >> calls\n'
                              '/bin/cat payload\n/bin/cat diagnostic >&2\nexit "$STATUS"\n')
        Path('gh').chmod(0o700)

    def compare(self, doc, *args, status=0, diagnostic='', fallback=False):
        os.environ['STATUS'] = str(status)
        Path('payload').write_bytes(doc if isinstance(doc, bytes) else json.dumps(doc).encode())
        Path('diagnostic').write_text(diagnostic)
        Path('calls').write_bytes(b'')
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cops.main(args)
        calls = Path('calls').read_bytes()
        self.assertTrue(calls)
        Path('calls').write_bytes(b'')
        env = os.environ if fallback else dict(os.environ, PATH=self.bin)
        p = subprocess.run([BINARY, *args], capture_output=True, env=env, timeout=20)
        self.assertEqual(Path('calls').read_bytes(), calls, args)
        self.assertEqual((p.returncode, p.stdout, p.stderr), (code, out.getvalue().encode(), err.getvalue().encode()), args)
        return code, out.getvalue()

    def test_steps_group_after_filtering_and_keep_matching_jobs(self):
        steps = [dict(number=i, name='check\t' + str(i), status='completed', conclusion=result)
                 for i, result in enumerate(['success', 'failure', 'success', 'failure', 'failure'], 1)]
        steps.append(dict(number=6, name='done', status='queued', conclusion=None))
        doc = dict(jobs=[dict(name='build 🚀', steps=steps), dict(name='wait', steps=None)])
        for code in ('15', '515'):
            self.compare(doc, code, '51')
            self.compare(doc, code, '-R', 'org/r', '51', 'completed')
            self.compare(doc, code, '51', 'nothing')
        _, text = self.compare(doc, 'steps', '0051', 'failure', '--repo=org/r')
        self.assertEqual(text, 'build 🚀\n\t[completed\tfailure]\n\t2\tcheck\\t2\n\t4\tcheck\\t4\n\t5\tcheck\\t5\n')

    def test_checks_preserve_status_order_and_filtered_groups(self):
        checks = [dict(bucket='pass', name='check\t1', state='SUCCESS', extra=7)] * 2
        checks += [dict(name='go', bucket='pending', state='IN_PROGRESS'),
                   dict(name='check\t1', bucket='pass', state='SUCCESS'),
                   dict(name='lint', bucket='fail', state='FAILURE')]
        for status in (0, 1, 8):
            for args in [('14', '9'), ('514', '9', 'pending'), ('14', '9', 'cancel'),
                         ('95', '-Rorg/r', '9'), ('595', '9', '-R', 'org/r')]:
                self.assertEqual(self.compare(checks, *args, status=status)[0], status)
        self.assertEqual(self.compare(checks, '14', '9', 'pass')[1], '[pass\tSUCCESS]\n3\tcheck\\t1\n')

    def test_run_lists_and_missing_latest(self):
        rows = [dict(status='queued', conclusion=None, databaseId=1234),
                dict(status='completed', conclusion='failure', databaseId=1240)]
        for code in ('84', '584'):
            self.compare(rows, code, '-n2', '-w', 'Check', '-bmain', '--commit=abc', '-R', 'org/r')
            self.compare([], code)
        for code in ('82', '582'):
            self.compare(rows, code, 'Check', '-b', 'feature/one')
            self.assertEqual(self.compare([], code, '-Rorg/r', 'Check')[0], 1)

    def test_error_and_compatibility_paths_use_one_request(self):
        for status in (0, 1, 8, 2):
            self.compare(b'  \n', '95', '51', status=status, diagnostic='none\n', fallback=True)
        self.compare('\u2003\n'.encode(), '514', '043', 'pending', status=8, diagnostic='still running', fallback=True)
        self.compare(b'!', '14', '52', status=8, fallback=True)
        self.compare([dict(name='odd\x00name', bucket='fail', state='FAILURE')],
                     '14', '51', status=1, fallback=True)
        self.compare(b'', '15', '51', status=2, diagnostic='wrong\n')
        self.compare(b'bad', '84', status=2, diagnostic='Δ\n', fallback=True)
