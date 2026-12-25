"""Portable table scans reuse one JSON encoder without changing keys, totals or errors."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import cops
import cops_tables
from tests.portable_cli import run_cli

STATUSES = (200, '200', True, None, 1.0)


class TablePerfTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.log = self.root / 'events.jsonl'

    def write(self, count, tail=b'', newline=b'\n'):
        rows = (json.dumps(dict(status=STATUSES[i % 5], keep=i % 2)) for i in range(count))
        prefix = b''.join(row.encode() + newline for row in rows)
        self.log.write_bytes(prefix + tail)
        return len(prefix)

    def cli(self, *args, status=0):
        p = run_cli(self.root, *args)
        self.assertEqual(p.returncode, status, p.stderr)
        return (p.stderr if status else p.stdout).decode()

    def test_encoders_do_not_grow_with_records(self):
        for args in (('117', self.log, 'status'),
                     ('117', self.log, '-w', 'keep=1'),
                     ('118', self.log, 'keep', '-g', 'status')):
            with self.subTest(args=args):
                built = []
                for count in (20, 200):
                    self.write(count)
                    encoder = Mock(wraps=json.JSONEncoder)
                    with patch.object(json, 'JSONEncoder', encoder):
                        self.cli(*args)
                    built.append(encoder.call_count)
                self.assertEqual(built[0], built[1])

    def test_compact_matches_json_dumps(self):
        options = dict(ensure_ascii=False, separators=(',', ':'), allow_nan=False)
        for value in (0, -1, 1 << 80, True, False, None, 0.0, -0.0, 1.0, 1e100, 5e-324, '', '1', 'null',
                      '"\\\t\x00\x7f\u2028🎹\udfff', [], {}, [1, True, None], {'a': [1.5, {'é': '\n'}], '': {}}):
            with self.subTest(value=value):
                self.assertEqual(cops_tables.compact(value), json.dumps(value, **options))
        for value in (float('nan'), float('inf'), [float('-inf')]):
            with self.subTest(value=value):
                with self.assertRaises(ValueError) as expected:
                    json.dumps(value, **options)
                with self.assertRaises(ValueError) as actual:
                    cops_tables.compact(value)
                self.assertEqual(str(actual.exception), str(expected.exception))

    def test_groups_totals_saves_and_late_errors(self):
        saved = self.root / 'groups.json'
        args = ('117', self.log, 'status', '-w', 'keep=1', '-n', '2', '--save', saved)
        self.write(100)
        self.assertTrue(self.cli(*args).startswith('50 rows\n10\t"200"\n10\tnull\n+3 groups\n'))
        before = saved.read_bytes()
        result = json.loads(before)
        self.assertEqual(result['total'], 50)
        # Compare as JSON because Python treats 1, 1.0 and true as equal.
        self.assertEqual(json.dumps([group['value'] for group in result['groups']]), '["200", null, 200, true, 1.0]')

        for newline in (b'\n', b'\r\n'):
            with self.subTest(newline=newline):
                offset = self.write(100, b'broken' + newline, newline)
                self.assertIn(f'byte {offset}:', self.cli(*args, status=2))
                self.assertEqual(saved.read_bytes(), before)


if __name__ == '__main__':
    unittest.main()
