"""Counts and frequency tables over filtered JSON arrays and streams."""
from contextlib import chdir, redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import cops

BINARY = Path(__file__).resolve().parents[1] / 'build/cops'


class TallyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.native = BINARY.is_file() and '117' in subprocess.check_output([BINARY, '--native-ids'], text=True).split()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(chdir(tmp.name))
        self.rows = [{'id': i, 'team': {'name': 'A' if i % 3 else 'B'}, 'status': 'ok' if i % 4 else 'fail'}
                     for i in range(2400)]
        Path('jobs').write_text(json.dumps(dict(items=self.rows)))
        Path('events.ndjson').write_text('\n\n'.join(map(json.dumps, self.rows)))

    def call(self, *args, direct=True, status=0):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = cops.main(list(args))
        self.assertEqual(rc, status, err.getvalue())
        if BINARY.is_file():
            p = subprocess.run([BINARY, *args], capture_output=True, timeout=15,
                               env=dict(os.environ, PATH='') if self.native and direct else None)
            self.assertEqual((p.returncode, p.stdout, p.stderr),
                             (rc, out.getvalue().encode(), err.getvalue().encode()), args)
        return json.loads(out.getvalue()) if args[0] == '617' and out.getvalue() else out.getvalue()

    def test_both_sources_scan_all_rows_and_respect_intersecting_filters(self):
        for files in [('jobs', '-p', 'items'), ('events.ndjson',)]:
            self.assertEqual(self.call('117', *files), '2400\n')
            self.assertEqual(self.call('117', *files, '-w', 'status=fail', '-w', 'team.name=B'), '200\n')
            self.assertEqual(self.call('117', *files, 'team.name', '-w', 'status=fail', '-n1'),
                             '600 rows\n400\t"A"\n+1 group\n')
            data = self.call('617', *files, 'status', '-w', 'team.name=A')
            self.assertEqual(data['total'], 1600)
            self.assertEqual(data['groups'], [{'count': 1200, 'value': 'ok'}, {'count': 400, 'value': 'fail'}])
            self.assertEqual(data['more'], 0)
            self.assertEqual(self.call('617', *files, '-w', 'unseen=0')['total'], 0)
            self.assertEqual(self.call('117', *files, 'id', '-w', 'id=5'), '1 row\n1\t5\n')

    def test_distinct_types_missing_and_ties_in_first_seen_order(self):
        rows = [{'v': v} for v in [True, 1, '1', 'true', None, {}, [], '<missing>', True, 'x\n🎵']] + [{}, {}]
        for size in (0, 65000):
            Path('types').write_text(' ' * size + json.dumps(rows))
            data = self.call('617', 'types', 'v')
            self.assertEqual(data['total'], 12)
            self.assertEqual(data['groups'][:2], [{'count': 2, 'value': True}, {'count': 2, 'type': 'missing'}])
            self.assertEqual([r.get('type') or type(r['value']) for r in data['groups']],
                             [bool, 'missing', int, str, str, type(None), 'object', 'array', str, str])
            self.assertIn('1\t"<missing>"\n', self.call('117', 'types', 'v'))
        Path('types').write_text(json.dumps([{'v': 1.0}, {'v': 1}, {'v': 'a\0b'}]))
        self.assertEqual(len(self.call('617', 'types', 'v', direct=False)['groups']), 3)

    def test_save_retains_all_groups_and_long_values(self):
        value = '🍵' * 210
        Path('long').write_text(json.dumps([{'v': value}, {'v': 'b'}, {'v': 'c'}]))
        result = self.call('617', 'long', 'v', '-n1', '--chars', '8', '--save', 'all', direct=False)
        self.assertEqual(result['more'], 2)
        self.assertTrue(result['groups'][0]['value']['truncated'])
        saved = json.loads(Path('all').read_bytes())
        self.assertEqual(saved['more'], 0)
        self.assertEqual([item['value'] for item in saved['groups']], [value, 'b', 'c'])
        if os.name == 'posix':
            self.assertEqual(Path('all').stat().st_mode & 0o777, 0o600)
        self.call('117', 'long', 'v', '--save', 'long', status=2, direct=False)

    def test_zero_results_and_no_partial_counts_on_error(self):
        Path('empty.jsonl').touch()
        self.assertEqual(self.call('117', 'empty.jsonl'), '0\n')
        self.assertEqual(self.call('617', 'empty.jsonl', 'x')['groups'], [])
        with open('events.ndjson', 'a') as stream:
            stream.write('\ninvalid')
        for args in [('events.ndjson', 'status', '-n1'), ('empty.jsonl', '-p', 'records'),
                     ('jobs',), ('jobs', '-p', 'missing'), ('jobs', '-w', 'invalid')]:
            self.assertEqual(self.call('117', *args, status=2, direct=False), '')
