import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

import cops


def call(*args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            status = cops.main([str(arg) for arg in args])
        except SystemExit as exc:
            status = exc.code
    return status, out.getvalue(), err.getvalue()


class InteractionTests(unittest.TestCase):
    def test_discovery_uses_live_parsers_and_never_executes_operation(self):
        self.assertIn('20 LOG # tb', call(8, 'traceback')[1].splitlines())
        self.assertIn('124 file # fs size', call(8, 'file', 'size')[1])
        self.assertEqual(call(8, 'nothingsuch')[:2], (1, ''))
        exact = call(8, 502)[1]
        self.assertTrue(exact.startswith('502 '))
        self.assertTrue(exact.rstrip().endswith('# job watch'))
        self.assertIn('--until {terminal,change}', exact)
        self.assertNotIn('--until', call(8, 'job', 'watch')[1].splitlines()[0])
        self.assertIn('-- COMMAND', call(8, 522)[1])
        self.assertTrue(call(8, 650)[1].rstrip().endswith('# issue comments --url'))
        self.assertNotIn('--count', call(8, 650)[1])
        data = json.loads(call(508, 'repo', '-n', 2)[1])
        self.assertEqual(len(data['signatures']), 2)
        self.assertGreater(data['more'], 0)

    def test_adjacent_runs_ranges_and_continuation(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'log'
            source.write_bytes(b'x\nx\nx\nx\ny\ny\r\ny\n\xff\n\n')
            status, out, _ = call(24, source, '4-6', '1-2', '6-7', '-n', 2)
            self.assertEqual((status, out), (0, '1-2\tx\n4\tx\n+5\n'))
            page = json.loads(call(524, source, '5-')[1])
            self.assertEqual(page['runs'], [[5, 5, 'y'], [6, 6, 'y\r'], [7, 7, 'y'],
                                            [8, 8, '\udcff'], [9, 9, '']])
            self.assertIsNone(page['next'])
            self.assertEqual(call(24, source, '2-5', '1-4')[1], '1-4\tx\n5\ty\n')
            self.assertEqual(call(24, source, '99-')[:2], (0, ''))
            self.assertEqual(call(24, source, '--save', source)[0], 2)
            self.assertEqual(call(24, source, '0-2')[0], 2)
            self.assertEqual(call(24, source, '4-3')[0], 2)
            self.assertEqual(call(24, source.with_name('absent'))[0], 2)

    def test_traceback_statement_is_recorded_text_from_the_last_frame(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / 'crash.log'
            header = 'Traceback (most recent call last):\n'
            outer = '  File "outer.py", line 2, in main\n    caller()\n'
            inner = '  File "absent.py", line 9, in work\n'
            log.write_text(header + outer + inner + '    compute(x)\n    ~~~~~~~^^^\nValueError: stale\n')
            status, out, _ = call(525, log)
            self.assertEqual(status, 0)
            self.assertEqual(json.loads(out)['statement'], 'compute(x)')
            self.assertNotIn('statement', json.loads(call(520, log)[1]))
            log.write_text(log.read_text() + header + outer + inner + 'IndexError: end\n')
            status, out, _ = call(525, log)
            self.assertEqual(status, 1)
            self.assertIsNone(json.loads(out)['statement'])
            self.assertEqual(json.loads(out)['frame']['line'], 9)
