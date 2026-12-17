"""Local disk scans retain a stable, bounded page and run du once."""
import json
import os
from pathlib import Path
import resource
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / 'build/cops'


@unittest.skipUnless(BINARY.exists() and Path('/proc/version').is_file(), 'build the native Linux CLI first')
class DiskScanTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.env = dict(os.environ, PATH=tmp.name, XDG_STATE_HOME=tmp.name, LC_ALL='C.UTF-8')
        self.tool = self.base / 'du'
        self.tool.write_text(
            '#!/bin/sh\n'
            'printf "%s\\0" "$LC_ALL" "$@" >> calls\n'
            '/bin/cat records\n/bin/cat diagnostic >&2\nexit "$STATUS"\n')
        self.tool.chmod(0o700)

    def compare(self, *args, records=b'', diagnostic=b'', status=0, root='/proc'):
        (self.base / 'records').write_bytes(records)
        (self.base / 'diagnostic').write_bytes(diagnostic)
        calls = self.base / 'calls'
        command = ['C', '-a', '-x', '-B1', '--max-depth=1', '--null', '--', root]

        def run(prefix):
            calls.unlink(missing_ok=True)
            result = subprocess.run([*prefix, *args], cwd=self.base, capture_output=True, timeout=10,
                                    env=dict(self.env, STATUS=str(status)))
            self.assertEqual(calls.read_bytes().split(b'\0')[:-1], list(map(os.fsencode, command)))
            return result.returncode, result.stdout, result.stderr

        reference = run([sys.executable, ROOT / 'cops.py'])
        actual = run([BINARY])
        self.assertEqual(actual, reference)
        return actual

    def test_entry_order_invalid_bytes_and_split_records(self):
        rows = (b'malformed\0x\tignored\0' + b'1\tsmall\0' * 17003 + b'10\tfirst\0'
                b'12\temoji\xf0\x9f\x92\x9a\xfe"bad\n\0' + '10\tΔ\tsecond\x00'.encode() +
                b'10\texcluded\0' + b'99\t/proc\0' + b'23\t/proc\0' + b'010\tlate')
        for args in [('7', '/proc', '-n3'), ('disk', 'inspect', '--limit=3', '/proc', '--json'),
                     ('507', '/proc', '--limit', '3', '--timeout=10')]:
            code, data, err = self.compare(*args, records=rows)
            self.assertEqual((code, err), (0, b''))
        doc = json.loads(data)
        self.assertEqual(doc['entries_total'], 17008)
        self.assertEqual(doc['allocated_bytes'], 99)
        self.assertEqual([row['path'] for row in doc['entries']][1:], ['first', 'Δ\tsecond'])

    def test_diagnostic_trim_replacement_and_root_file(self):
        for error in (b'', ' \u3000 ü\r\nanswer\u205f '.encode(), b'bad \xff\xe0\xa0'
                      b'\x7f\xed\xa0\x80\x80 \xf0\x9f', b' ' * 100000 + 'é'.encode() +
                      b' a' * 70000, b'line\n\0second', b'a' * 1199 + b' ' * 1000 + b'!'):
            with self.subTest(size=len(error)):
                code, data, _ = self.compare('507', '/proc/version', records=b'1\t/proc/version\0',
                                             diagnostic=error, status=1, root='/proc/version')
                doc = json.loads(data)
                self.assertEqual(code, 2)
                self.assertFalse(doc['complete'])
                self.assertFalse(doc['timed_out'])
                self.assertEqual(doc['file'], '/proc/version')
        self.compare('7', '/proc', records=b'5\tpartial', diagnostic=b'notice \n')
        self.compare('7', '/proc', records=b'1\tfirst\0', diagnostic=b'denied\n', status=7)

    def test_closed_stdout_timeout_does_not_count_incomplete_record(self):
        self.tool.write_text("#!/bin/sh\nprintf '8\\tok\\000900\\tunfinished'\nexec 1>&-\nexec /bin/sleep 10\n")
        result = subprocess.run([BINARY, '507', '/proc', '--timeout', '0.5'], env=self.env, capture_output=True,
                                timeout=5)
        self.assertEqual(result.returncode, 124, result.stderr)
        obj = json.loads(result.stdout)
        self.assertTrue(obj['timed_out'])
        self.assertEqual(obj['entries_total'], 1)
        self.assertEqual(obj['entries'], [{'path': 'ok', 'allocated_bytes': 8}])

    def test_large_listing_and_errors_need_no_spool(self):
        self.tool.write_text('#!/bin/sh\n/bin/cat diagnostic >&2\nexec /bin/cat records\n')
        (self.base / 'records').write_bytes(b'2\tfile\0' * 100000 + b'3\tother\0')
        (self.base / 'diagnostic').write_bytes(b' ' * 140000 + b'tail')
        result = subprocess.run([BINARY, '507', '/proc', '-n1'], cwd=self.base, env=self.env, capture_output=True,
                                preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0)), timeout=8)
        self.assertEqual(result.returncode, 0, result.stderr)
        obj = json.loads(result.stdout)
        self.assertEqual(obj['entries_total'], 100001)
        self.assertEqual(obj['entries'], [{'path': 'other', 'allocated_bytes': 3}])
        self.assertEqual(obj['error'], 'tail')
