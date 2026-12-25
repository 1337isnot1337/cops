"""Array batches split between records, whatever their nested lists contain."""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import cops

BINARY = Path(__file__).resolve().parents[1] / 'build/cops'


def nested(count, first='id', inner='name'):
    """Records whose last comma before a buffer boundary is usually in steps."""
    return [{first: i, 'group': i % 7, 'text': '},{"id":"\\ 🧾' + 'x' * (i * 37 % 300),
             'steps': [{inner: f'step {j}', 'ok': j % 3 == 0} for j in range(24)]} for i in range(count)]


@unittest.skipUnless(BINARY.exists(), 'make the native reader first')
class ArrayPerfTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(contextlib.chdir(tmp.name))
        self.native = '117' in subprocess.check_output([BINARY, '--native-ids'], text=True).split()

    def compare(self, *args, direct=True, status=0):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            expected = cops.main(list(args))
        self.assertEqual(expected, status, err.getvalue())
        run = subprocess.run([BINARY, *args], capture_output=True, timeout=15,
                             env=dict(os.environ, PATH='') if direct and self.native else None)
        self.assertEqual((run.returncode, run.stdout, run.stderr),
                         (expected, out.getvalue().encode(), err.getvalue().encode()), args)
        return out.getvalue()

    def queries(self, name, *path, key='id'):
        self.assertIn('"total":300', self.compare('617', name, *path, 'group'))
        self.compare('617', name, *path, 'steps.23.ok', '-w', 'group=3')
        self.compare('616', name, *path, '-c', '-n3', key, 'steps.1')
        self.compare('616', name, *path, '-ct', '-n3', '-w', 'group=2', key, 'text')
        self.compare('503', name, *(f'{path[1]}.{i}.{key}' if path else f'{i}.{key}' for i in (0, 150, 299)))

    def test_nested_objects_in_every_layout(self):
        for inner in ('name', 'id'):
            rows = nested(300, inner=inner)
            for style in (dict(separators=(',', ':')), {}, dict(indent=2), dict(indent='\t')):
                with self.subTest(inner=inner, style=style):
                    Path('rows').write_text(json.dumps(rows, ensure_ascii=False, **style))
                    self.queries('rows')
                    Path('report').write_text(json.dumps({'v': 1, 'rows': rows, 'end': [{}]}, **style))
                    self.queries('report', '-p', 'rows')

    def test_leading_keys_that_vary_repeat_or_are_absent(self):
        plain = nested(300)
        escaped = nested(300, first='i"d\\')
        varied = [{f'k{i}': i, **row} for i, row in enumerate(plain)]
        # The first key of each window recurs only within nested lists.
        misleading = [{('name' if i % 2 else 'id'): i, **row} for i, row in enumerate(plain)]
        sparse = [{} if i % 5 == 0 else row for i, row in enumerate(plain)]
        for rows, key in [(escaped, 'i"d\\'), (varied, 'id'), (misleading, 'id'), (sparse, 'id')]:
            with self.subTest(first=list(rows[1])[0]):
                Path('rows').write_text(json.dumps(rows))
                self.assertIn('"total":300', self.compare('617', 'rows', 'group'))
                self.compare('616', 'rows', '-ct', '-n4', key, 'group')

    def test_large_records_and_precise_scalars(self):
        rows = nested(12)
        for i, row in enumerate(rows):
            row['pad'] = 'y' * (9000 + 4600 * i)
            row['n'] = [2**63 - 1, -2**63, 0.1, 1e-7, 1.0, 1, '1', None][i % 8]
        Path('rows').write_text(json.dumps(rows))
        self.compare('617', 'rows', 'group')
        # Jansson-only builds use Python to match its float formatting.
        direct = b'libyyjson' in BINARY.read_bytes()
        self.compare('617', 'rows', 'n', direct=direct)
        self.compare('616', 'rows', '-ct', '-n3', 'id', 'n', direct=direct)
        # An oversized integer restarts in the reference reader, without partial counts.
        rows = nested(300)
        rows[-1]['n'] = 2**80
        Path('rows').write_text(json.dumps(rows))
        self.assertIn('"total":300', self.compare('617', 'rows', 'group', direct=False))

    def test_errors_after_valid_batches_are_rejected(self):
        data = json.dumps(nested(300))
        for bad in (data[:-1], data[:-1] + ',]', data + ']', data[:-2] + ']', data[:-1] + ' {"id":1}]',
                    data.replace('"id": 150,', '"id": 150,,', 1), data.replace('}]}, {"id": 200', '}}, {"id": 200', 1),
                    data.replace('}, {"id": 200', '}, , {"id": 200', 1)):
            self.assertNotEqual(bad, data)
            Path('bad').write_text(bad)
            self.compare('617', 'bad', 'group', status=2, direct=False)
            self.compare('116', 'bad', '-n1', 'id', status=2, direct=False)


if __name__ == '__main__':
    unittest.main()
