"""Large reads must remain usable without Python or a second search."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

BINARY = Path(__file__).resolve().parents[1] / 'build/cops'


@unittest.skipUnless(BINARY.is_file(), 'build the native CLI with make')
class LargeReadTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.deps = self.base / 'bin'
        self.deps.mkdir()
        self.state = self.base / 'state-α'
        self.state.mkdir()
        self.path = self.base / 'source'
        self.cli = self.deps / 'cops'
        shutil.copy2(BINARY, self.cli)

    def read(self, *args, status=0):
        env = dict(os.environ, PATH=str(self.deps), XDG_STATE_HOME=str(self.state))
        p = subprocess.run([self.cli, *args], capture_output=True, env=env, cwd=self.base, timeout=10)
        self.assertEqual(p.returncode, status, p.stderr)
        self.assertEqual(p.stderr, b'')
        return p.stdout.decode()

    def preview(self, text, *args):
        out = self.read(*args)
        if len(text) < 6000:
            self.assertEqual(out, text + '\n')
            return
        self.assertEqual(len(out), 6000)
        path = Path(out.rstrip('\n').rsplit('Full text: ', 1)[1])
        self.assertEqual(path.parent, self.state / 'cops/output')
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)
        self.assertEqual(path.read_bytes(), text.encode())
        prefix, footer = out.rsplit('\n[Rendered output: ', 1)
        self.assertIn(f'{len(text)} characters', footer)
        offset = re.search(r'tail -c\+(\d+)', footer)[1]
        remaining = subprocess.check_output(['tail', '-c+' + offset, path])
        self.assertEqual(prefix.encode() + remaining, text.encode())

    def test_multibyte_preview_boundary_and_complete_json(self):
        for size in (5999, 6000, 30000):
            line = ('Ā🎨a' * size)[:size]
            self.path.write_text(line)
            self.preview(line, 'lines', 'source', '1', '1')
            self.assertEqual(json.loads(self.read('511', 'source', '1', '1')),
                             dict(file=str(self.path), first=1, lines=[line]))

    def test_numbered_ranges_and_fold_keep_blank_lines(self):
        lines = ['test "line"\t' + str(i) + '\r' if i % 5 else '' for i in range(1, 1101)]
        self.path.write_bytes(('ignore\n' + '\n'.join(lines) + '\n').encode())
        text = '\n'.join(f'{i}\t{s}' for i, s in enumerate(lines, 2))
        self.preview(text, '11', 'source', '2', '1101', '-n')
        self.preview(text.rsplit('\n', 1)[0] + '\n+1101', 'fold', 'source', '2-', '-n', '1099')
        self.assertEqual(json.loads(self.read('524', 'source', '2-', '-n', '1100'))['runs'][-1],
                         [1101, 1101, ''])

    @unittest.skipUnless(shutil.which('rg'), 'ripgrep required')
    def test_search_runs_once_with_no_backend(self):
        if '10' not in self.read('--native-ids').split():
            self.skipTest('native search requires Jansson')
        rg = self.deps / 'rg'
        rg.write_text(f'#!/bin/sh\necho hit >> calls\nexec "{shutil.which("rg")}" "$@"\n')
        rg.chmod(0o700)
        lines = [f'def example_{i}(): pass' for i in range(700)]
        self.path.write_text('\n'.join(lines))
        text = '\n'.join(f'{i}:{s}' for i, s in enumerate(lines, 1))
        self.preview(text, '10', 'def', 'source', '-n', '700')
        data = json.loads(self.read('510', 'def', 'source', '-n', '700'))
        self.assertEqual([m['text'] for m in data['matches']], lines)
        self.preview(text, '111', 'source', '-n', '700')
        self.assertEqual(json.loads(self.read('611', 'source', '-n', '700')), data)
        self.assertFalse((self.base / 'calls').exists())
        self.preview(text, '10', '^def', 'source', '-n', '700')
        self.assertEqual(json.loads(self.read('510', '^def', 'source', '-n', '700')), data)
        self.assertEqual((self.base / 'calls').read_text().splitlines(), ['hit'] * 2)
