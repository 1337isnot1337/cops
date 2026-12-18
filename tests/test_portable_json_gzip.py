"""Gzip JSON inputs keep the same query, pagination and save semantics."""
import gzip
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


CLI = Path(__file__).resolve().parents[1] / 'cops.py'


class GzipJsonTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def cli(self, *args, status=0):
        p = subprocess.run([sys.executable, '-S', CLI, *args], cwd=self.root, capture_output=True, timeout=15)
        self.assertEqual(p.returncode, status, p.stderr)
        if status:
            self.assertEqual(p.stdout, b'')
            self.assertNotIn(b'Traceback', p.stderr)
            return p.stderr.decode()
        return p.stdout.decode()

    def test_compressed_document_keeps_array_selection_and_source_metadata(self):
        path = self.root / 'jobs ☃.JSON.GZ'
        path.write_bytes(gzip.compress(b'{"jobs":[{"x":2},{"x":3}]}'))
        result = json.loads(self.cli('503', path, 'jobs.1.x'))
        self.assertEqual(Path(result['file']), path)
        self.assertEqual(result['values'], {'jobs.1.x': 3})
        self.assertEqual(self.cli('116', path, 'x', '-p', 'jobs', '-tn1'), 'x\n...\n3\n')
        self.assertEqual(self.cli('117', path, '-p', 'jobs', '-w', 'x=2'), '1\n')
        self.assertEqual(json.loads(self.cli('618', path, 'x', '-p', 'jobs'))['columns']['x']['sum'], 5)

    def test_tail_filters_across_members_and_saves_only_the_full_selected_page(self):
        path = self.root / 'events.ndjson.gz'
        body = '🎹' + 'x' * 65536
        rows = [dict(id=i, keep=i % 2 == 0, body=body) for i in range(8)]
        raw = b'\r\n\n'.join(json.dumps(row, ensure_ascii=False).encode() for row in rows)
        split = raw.index('🎹'.encode()) + 1
        path.write_bytes(gzip.compress(raw[:split]) + gzip.compress(raw[split:]))
        args = (path, 'id', 'body', '-w', 'keep=true', '--chars', '4', '-ctn2')
        self.assertEqual(self.cli('116', *args), '4 rows\nid\tbody\n...\n4\t🎹xxx…\n6\t🎹xxx…\n')
        saved = self.root / 'page.gz'
        preview = json.loads(self.cli('616', *args, '--save-gz', saved))
        self.assertTrue(preview['more'])
        self.assertEqual(preview['total'], 4)
        self.assertEqual([row['id'] for row in preview['rows']], [4, 6])
        self.assertEqual(preview['rows'][0]['body']['total_chars'], len(body) + 2)
        full = json.loads(gzip.decompress(saved.read_bytes()))
        self.assertEqual(full['rows'], [dict(id=i, body=body) for i in (4, 6)])
        self.assertEqual(json.loads(self.cli('617', path, 'keep'))['groups'][0], dict(value=True, count=4))
        self.assertEqual(json.loads(self.cli('618', path, 'id'))['columns']['id']['sum'], 28)

    def test_forced_json_lines_first_last_and_bounded_head(self):
        path = self.root / 'other.gz'
        prefix = '{"first":"é"}\n\n{"id":2}\n'.encode()
        path.write_bytes(gzip.compress(prefix + b'{"last":3}\n\n'))
        result = json.loads(self.cli('615', path, '--jsonl', '-t'))
        self.assertEqual(result['record'], 'last')
        self.assertEqual(result['fields'], {'last': {'type': 'number'}})
        path.write_bytes(gzip.compress(prefix + b'broken'))
        self.assertEqual(self.cli('115', path, '--jsonl'), 'first object[1]\nfirst string[1]\n')
        self.assertEqual(self.cli('116', path, '--jsonl', 'id', '-n1'), 'id\n?\n...\n')
        for flags in ('-tn1', '-cn1'):
            error = self.cli('116', path, '--jsonl', 'id', flags, status=2)
            self.assertIn(f'byte {len(prefix)}:', error)

    def test_corrupt_or_incomplete_streams_do_not_publish_results(self):
        log = self.root / 'broken.jsonl.gz'
        saved = self.root / 'existing'
        saved.write_bytes(b'unchanged')
        valid = gzip.compress(b'{"id":1}\n{"id":2}\n')
        for data in (b'', b'invalid', valid[:-2], valid[:-8] + b'bad!' + valid[-4:]):
            log.write_bytes(data)
            error = self.cli('616', log, 'id', '-tn1', '--save', saved, status=2)
            self.assertIn('gzip', error)
            self.assertEqual(saved.read_bytes(), b'unchanged')
        log.write_bytes(gzip.compress(b'{"id":1}')[:-1])
        self.assertIn('gzip', self.cli('503', log, 'id', status=2))

    def test_limits_apply_to_inflated_document_and_record(self):
        import cops
        import cops_tables
        path = self.root / 'wide.gz'
        limit = 65536
        row = b'"' + b'x' * (limit - 2) + b'"'
        with patch.object(cops, 'MAX_JSON_BYTES', limit), patch.object(cops_tables, 'MAX_JSON_BYTES', limit):
            path.write_bytes(gzip.compress(row))
            self.assertEqual(len(cops.read_json(path)), limit - 2)
            path.write_bytes(gzip.compress(row + b'\n' + row + b'\r\n'))
            with self.assertRaisesRegex(cops.CopsError, '32 MiB JSON input limit'):
                cops.read_json(path)
            source = cops_tables.records(path, False)
            self.assertEqual(len(next(source)), limit - 2)
            with self.assertRaisesRegex(cops.CopsError, f'byte {limit + 1}: JSON Lines record exceeds'):
                next(source)
