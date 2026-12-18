"""Portable numeric summaries over JSON arrays and streamed JSON Lines."""
import gzip
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


CLI = Path(__file__).resolve().parents[1] / 'cops.py'


class StatsTests(unittest.TestCase):
    def test_compact_sums_keep_column_order_and_distinguish_group_types(self):
        (self.root / 'a.json').write_text('[{"x":3,"y":4,"k":false},{"x":5,"y":1,"k":0}]')
        self.assertEqual(self.cli('118', '-s', 'a.json', 'x'), '8\n')
        self.assertEqual(self.cli('118', '-sg', 'k', 'a.json', 'y', 'x'),
                         'k\ty\tx\nfalse\t4\t3\n0\t1\t5\n')
        self.assertEqual(self.cli('118', '-sg', 'k', '-n1', 'a.json', 'x'), 'false\t3\n+1 group\n')

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def cli(self, *args, status=0):
        result = subprocess.run([sys.executable, '-S', CLI, *args], cwd=self.root,
                                capture_output=True, timeout=15)
        self.assertEqual(result.returncode, status, result.stderr)
        if status:
            self.assertEqual(result.stdout, b'')
            return result.stderr.decode()
        return result.stdout.decode()

    def test_intersecting_filters_and_exact_integer_totals(self):
        big = 10**40 + 1
        rows = [{'arm': 'a', 'ok': True, 'usage': [big], 'calls': 2.5},
                {'arm': 'b', 'ok': True}, {'arm': 'a', 'ok': False},
                {'arm': 'a', 'ok': True, 'usage': [2], 'calls': -1}]
        (self.root / 'receipts.json').write_text(json.dumps({'jobs': rows}))
        (self.root / 'receipts').write_bytes('\r\n\r\n'.join(map(json.dumps, rows)).encode())
        for source in [('receipts.json', '-p', 'jobs'), ('receipts', '--jsonl')]:
            args = (*source, 'usage.0', 'calls', 'calls', '-w', 'ok=true', '-w', 'arm=a')
            self.assertEqual(self.cli('json', 'stats', *args),
                             'column\tcount\tsum\tmin\tmax\n'
                             f'usage.0\t2\t{big+2}\t2\t{big}\ncalls\t2\t1.5\t-1\t2.5\n')
            result = json.loads(self.cli('618', *args))
            self.assertEqual(result['total'], 2)
            self.assertEqual(result['columns']['usage.0'], dict(count=2, sum=big+2, min=2, max=big))
        zero = json.loads(self.cli('618', 'receipts', 'calls', '--jsonl', '-w', 'arm=none'))
        self.assertEqual(zero['columns']['calls'], dict(count=0, sum=0, min=None, max=None))

    def test_bounded_groups_keep_distinct_scalars_and_save_every_group(self):
        model = 'model 🎹'
        keys = [True, 1, 1.0, '1', None, '<missing>', [], {}, model, model]
        rows = [{'agent': {'name': key}, 'calls': i} for i, key in enumerate(keys)] + [{'calls': 10}]
        log = self.root / 'results file.ndjson'
        log.write_bytes(b'\n'.join(json.dumps(row, ensure_ascii=False).encode() for row in rows))
        args = (log, 'calls', '-g', 'agent.name', '-n1', '--chars', '6')
        self.assertEqual(self.cli('118', *args),
                         'agent.name\tcolumn\tcount\tsum\tmin\tmax\n"model…\tcalls\t2\t17\t8\t9\n+9 groups\n')
        saved = self.root / 'full.json.gz'
        result = json.loads(self.cli('618', *args, '--save-gz', saved))
        self.assertEqual((result['total'], result['field'], result['more']), (11, 'agent.name', 9))
        self.assertEqual(result['groups'][0]['value'], dict(truncated=True, preview='"model', total_chars=9))
        full = json.loads(gzip.decompress(saved.read_bytes()))
        self.assertEqual(full['more'], 0)
        groups = full['groups']
        self.assertEqual([json.dumps(g['value']) for g in groups if 'value' in g],
                         list(map(json.dumps, [model, *keys[:6]])))
        self.assertEqual([g['type'] for g in groups[-3:]], ['array', 'object', 'missing'])
        self.assertEqual(groups[0], dict(value=model, count=2, columns={
            'calls': dict(count=2, sum=17, min=8, max=9)}))

    def test_mixed_inputs_pool_before_group_limit_and_protect_all_files(self):
        first = self.root / 'a.json'
        other = self.root / 'b.jsonl.gz'
        first.write_bytes(b'[{"arm":"a","n":3},{"arm":"b","n":4}]')
        other.write_bytes(gzip.compress(b'{"arm":"b","n":5}\n'))
        (self.root / 'c.ndjson').write_bytes(b'{"arm":"b","n":7}\n')
        args = ('-sg', 'arm', '-n1', '-f', 'b.jsonl.gz', 'a.json', 'n', '--also', 'c.ndjson')
        self.assertEqual(self.cli('118', *args), '"b"\t16\n+1 group\n')
        saved = self.root / 'full'
        result = json.loads(self.cli('618', *args, '--save', saved))
        self.assertEqual(result['total'], 4)
        self.assertEqual(len(result['files']), 3)
        self.assertEqual([g['count'] for g in json.loads(saved.read_bytes())['groups']], [3, 1])
        self.assertIn('overwrite', self.cli('118', *args, '--save', other, status=2))
        other.write_bytes(gzip.compress(b'{"arm":"a","n":false}\n'))
        self.assertIn('b.jsonl.gz', self.cli('118', *args, status=2))

    def test_invalid_late_rows_do_not_publish_partial_totals(self):
        log = self.root / 'events.jsonl'
        saved = self.root / 'summary'
        saved.write_bytes(b'previous')
        for token, reason in [('null', 'null'), ('true', 'boolean'), ('"4"', 'string'),
                              ('NaN', 'non-finite'), ('1e999', 'non-finite'), (None, 'missing')]:
            with self.subTest(token=token):
                row = '{}' if token is None else '{"calls":' + token + '}'
                log.write_bytes(('{"arm":"a","calls":3}\n\n' + row).encode())
                error = self.cli('618', log, 'calls', '--group', 'arm', '-n1', '--save', saved, status=2)
                for part in ('record 2', 'calls', reason):
                    self.assertIn(part, error)
                self.assertEqual(saved.read_bytes(), b'previous')
        log.write_bytes(b'{"calls":1e308}\n{"calls":1e308}')
        self.assertIn('sum overflow', self.cli('118', log, 'calls', status=2))
