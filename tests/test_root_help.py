import argparse
from contextlib import redirect_stdout
import io
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import cops

ROOT = Path(__file__).resolve().parents[1]
NATIVE = ROOT / 'build/cops'


class RootHelpTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.env = dict(os.environ, COLUMNS='80', NO_COLOR='1', PYTHON_COLORS='0', LC_ALL='C')
        self.python = self.base / 'cops'
        self.python.symlink_to(ROOT / 'cops.py')

    def invoke(self, exe, *args, env=None):
        proc = subprocess.run([exe, *args], capture_output=True, env=env or self.env)
        return proc.returncode, proc.stdout, proc.stderr

    def test_live_parser_and_recovery(self):
        parser = cops.parser()
        groups = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
        groups.add_parser('test-extension')
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertTrue(cops.command_index(parser, ['--help']))
        self.assertEqual(buf.getvalue().splitlines()[0], ' '.join(groups.choices))

        full = self.invoke(self.python, '--help', '--help')
        short = self.invoke(self.python, '--help')
        self.assertEqual(short, self.invoke(self.python, '-h'))
        self.assertEqual(short[1].splitlines()[0], self.invoke(self.python)[1].rstrip(b'\n'))
        # The live command list can grow. Keep the examples readable at 80 columns.
        examples = short[1].splitlines()[1:]
        self.assertLessEqual(max(map(len, examples)), 80)
        for hint in (b'10 -C2 search', b'28 outline', b'29 NAME definitions + refs', b'51 -p Git review',
                     b'53 quiet check', b'113 Markdown', b'114 FILE:LINES', b'115-118 JSON',
                     b'119 head + tail', b'125 line counts', b'126 file info', b'watch JSONL',
                     b'--save FILE', b'--save-gz FILE', b'SSH log', b'cops GROUP',
                     b'8 KEY', b'cops q KEY', b'-o', b'8 -f 29 refs',
                     b'8 -q 10 29 operands', b'cops q ID', b'+500', b'--json', b'cops -hh'):
            self.assertIn(hint, short[1])
        self.assertEqual(full, self.invoke(self.python, '-hh'))
        self.assertIn(b'usage:', full[1])
        self.assertGreater(len(full[1]), len(short[1]))

    @unittest.skipUnless(NATIVE.is_file(), 'build the native CLI with make')
    def test_native_help_without_backend(self):
        binary = self.base / 'standalone' / 'cops'
        binary.parent.mkdir()
        shutil.copy2(NATIVE, binary)
        env = dict(self.env, PATH='')
        for flag in ('-h', '--help'):
            self.assertEqual(self.invoke(binary, flag, env=env), self.invoke(self.python, flag))

    @unittest.skipUnless(NATIVE.is_file(), 'build the native CLI with make')
    def test_nested_numeric_global_and_error_routing(self):
        save = self.base / 'result'
        cases = [(['-h'], 0), (['--help'], 0), (['-hh'], 0),
                 (['--help', '--help'], 0), (['--json', '--help'], 0), (['--help', 'ignored'], 0),
                 (['--save', str(save), '-h'], 0), (['job', '--help'], 0),
                 (['job', 'watch', '--help'], 0), (['2', '-h'], 0), (['502', '--help'], 0),
                 (['q', '--help'], 0), (['job'], 0), (['--save'], 2), (['--unknown'], 2)]
        for args, status in cases:
            with self.subTest(args=args):
                py = self.invoke(self.python, *args)
                self.assertEqual(py[0], status)
                self.assertEqual(self.invoke(NATIVE, *args), py)
                if args in (['--help', '--help'], ['--json', '--help'], ['--help', 'ignored'], ['--save', str(save), '-h']):
                    self.assertEqual(py, self.invoke(self.python, '-hh'))
        self.assertFalse(save.exists())
        numeric = self.base / '502'
        numeric.symlink_to(NATIVE)
        output = self.invoke(numeric, '--help')
        self.assertEqual(output[0], 0)
        self.assertIn(b'--until', output[1])
        self.assertNotIn(b'cops GROUP', output[1])
