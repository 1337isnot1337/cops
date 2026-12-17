"""Exact saved bytes, output previews and safe publication for local reads."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / 'build/cops'


@unittest.skipUnless(CLI.is_file(), 'make the native CLI')
class NativeSave(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.env = dict(os.environ, XDG_STATE_HOME=tmp.name, NO_COLOR='1', PYTHON_COLORS='0', COLUMNS='80')
        self.source = self.root / 'src'
        self.saved = self.root / 'full ü.json'

    def invoke(self, *args, native=False):
        env = dict(self.env, PATH='') if native else self.env
        return subprocess.run([CLI, *args], cwd=self.root, env=env, capture_output=True, timeout=15)

    def complete(self, data):
        if b'\nFull text: ' not in data:
            return data
        preview, trailer = data.rsplit(b'\n[Rendered output: ', 1)
        m = re.fullmatch(rb'(\d+) characters\. Rest: tail -c\+(\d+) FILE\]\nFull text: (.+)\n', trailer)
        self.assertIsNotNone(m)
        length, offset, name = m.groups()
        path = Path(os.fsdecode(name))
        self.assertEqual(path.parent, self.root / 'cops/output')
        full = path.read_bytes()
        path.unlink()
        self.assertEqual(len(data.decode()), 6000)
        self.assertEqual(int(length), len(full.decode()))
        self.assertEqual(int(offset), len(preview) + 1)
        self.assertTrue(full.startswith(preview))
        return full + b'\n'

    def require_anonymous_files(self):
        if not hasattr(os, 'O_TMPFILE'):
            self.skipTest('requires anonymous files')
        try:
            fd = os.open(self.root, os.O_WRONLY | os.O_TMPFILE, 0o600)
            os.close(fd)
        except OSError:
            self.skipTest('temporary filesystem lacks anonymous files')

    def test_exact_output_and_atomic_replacement(self):
        self.require_anonymous_files()
        text = ('λ\n\n' + 'x' * 65530 + '🐝\n' + '\t\\\r"\b\x1c\n' * 18000 + 'tail')
        self.source.write_text(text)
        self.saved.write_text('old')
        self.saved.chmod(0o644)
        for args, first, last in [(('11', 'src'), 1, None), (('511', 'src'), 1, None),
                                  (('11', '-n', 'src', '3', '7'), 3, 7),
                                  (('11', '-n', '-t3', 'src'), 18002, None),
                                  (('511', 'src', '--tail=2'), 18003, None),
                                  (('511', 'src', '2'), 2, 2), (('11', 'src', '30000'), 30000, 30000)]:
            with self.subTest(args=args):
                before = self.saved.stat().st_ino
                p = self.invoke(*args, '--save', self.saved.name, native=True)
                self.assertEqual((p.returncode, p.stderr), (0, b''))
                self.assertNotEqual(before, self.saved.stat().st_ino)
                self.assertEqual(self.saved.stat().st_mode & 0o777, 0o600)
                lines = text.split('\n')[first - 1:last]
                result = dict(file=str(self.source), first=first, lines=lines)
                self.assertEqual(self.saved.read_bytes(), (json.dumps(result, ensure_ascii=False, indent=2) + '\n').encode())
                if args[0] == '511':
                    result['saved_to'] = str(self.saved)
                    self.assertEqual(json.loads(p.stdout), result)
                else:
                    if '-n' in args:
                        lines = [f'{i}\t{line}' for i, line in enumerate(lines, first)]
                    want = '\n'.join(lines) + f'\nSaved: {self.saved}\n'
                    self.assertEqual(self.complete(p.stdout), want.encode())

    def test_projections_save_values_beyond_the_display(self):
        self.require_anonymous_files()
        if '117' not in subprocess.check_output([CLI, '--native-ids'], text=True).split():
            self.skipTest('native projections require Jansson')
        items = [dict(id=i, label='🦉' * 24 + '\t\n"', group=i % 7,
                      data={'a': [None, 'ζ', True, {}, [], '\x1f']}) for i in range(3200)]
        self.source.write_text(json.dumps(dict(items=items), ensure_ascii=False))
        (self.root / 'log.jsonl').write_text('\n'.join(map(json.dumps, items)))
        for args in [('3', 'src', 'items.2199.label', 'missing', 'items.1.data', '--chars', '4'),
                     ('503', 'src', 'items.0.label', 'items.0.label', '--chars', '3'),
                     ('115', 'src', 'items', '-t', '-n1'),
                     ('615', 'src', 'items', '-n2'),
                     ('116', 'src', '-p', 'items', 'id', 'label', 'missing', '--chars', '5', '-n2'),
                     ('616', 'log.jsonl', 'data', 'label', '-ct', '-n3', '--chars', '4'),
                     ('116', 'log.jsonl', 'id', '-w', 'id=absent'),
                     ('117', 'src', '-p', 'items', 'group', '-n2'),
                     ('617', 'log.jsonl', 'label', '-n1', '--chars', '3'),
                     ('617', 'log.jsonl')]:
            with self.subTest(args=args):
                command = [*args, '--save', self.saved.name]
                ref = subprocess.run([sys.executable, ROOT / 'cops.py', *command],
                                     cwd=self.root, env=self.env, capture_output=True, timeout=30)
                self.assertIn(ref.returncode, (0, 1), ref.stderr)
                expected = self.saved.read_bytes()
                self.saved.unlink()
                p = self.invoke(*command, native=True)
                self.assertEqual((p.returncode, p.stdout, p.stderr), (ref.returncode, ref.stdout, ref.stderr))
                self.assertEqual(self.saved.read_bytes(), expected)
                self.assertEqual(self.saved.stat().st_mode & 0o777, 0o600)

    def test_saved_array_matches_python_and_validates_trailing_data(self):
        self.require_anonymous_files()
        row = dict(name='une clé 🦉', passed=False,
                   entries=[1e-8, -0.0, 2**63, {}, [], None, {'\0🌿': 'a\t"\\\n'}])
        raw = json.dumps(row, ensure_ascii=False)
        values = ','.join(raw[:-1] + ',"id":0,"id":' + str(i) + '}' for i in range(7300))
        prefix = '{"ignored":123,"rows":[' + values + ']'
        self.source.write_text(prefix + ',"last":0}')
        expected = {'file': str(self.source), 'values': {'rows': json.loads(self.source.read_text())['rows']},
                    'missing': []}
        args = ['src', 'rows', '--chars', '79', '--save', self.saved.name]
        wanted = (json.dumps(expected, ensure_ascii=False, indent=2) + '\n').encode()
        self.assertGreater(len(wanted), 1024 * 1024)
        for command in ('3', '503'):
            ref = subprocess.run([sys.executable, ROOT / 'cops.py', command, *args],
                                 cwd=self.root, env=self.env, capture_output=True, timeout=30)
            self.assertEqual(ref.returncode, 0, ref.stderr)
            self.saved.write_bytes(b'old')
            p = self.invoke(command, *args)
            self.assertEqual((p.returncode, p.stdout, p.stderr), (0, ref.stdout, ref.stderr))
            self.assertEqual(self.saved.read_bytes(), wanted)
            self.assertEqual(self.saved.stat().st_mode & 0o777, 0o600)
        self.source.write_text(prefix + ',"rows":[{"last":1}]}')
        self.assertEqual(self.invoke('503', *args).returncode, 0)
        self.assertEqual(json.loads(self.saved.read_text())['values'], {'rows': [{'last': 1}]})
        self.source.write_text(prefix + ',"incomplete":')
        self.saved.write_bytes(b'preserve')
        p = self.invoke('503', *args)
        self.assertEqual((p.returncode, p.stdout), (2, b''))
        self.assertEqual(self.saved.read_bytes(), b'preserve')

    def test_rejected_input_is_not_replaced_or_partly_published(self):
        self.source.write_bytes(b'w' * 120000 + b'\xff\n')
        link = self.root / 'alias'
        link.symlink_to(self.source)
        self.saved.write_text('preserve')
        for args in [('11', 'src', '--save', 'src'), ('511', 'src', '--save', 'alias'),
                     ('11', '-t1', 'src', '--save', 'alias'), ('11', '-t0', 'src', '--save', self.saved.name),
                     ('511', '-t2', 'src', '1', '--save', self.saved.name),
                     ('11', 'src', '2', '1', '--save', self.saved.name)]:
            p = self.invoke(*args)
            self.assertEqual((p.returncode, p.stdout), (2, b''))
        self.assertTrue(link.is_symlink())
        self.assertTrue(self.source.read_bytes().endswith(b'\xff\n'))
        p = self.invoke('11', 'src', '--save', self.saved.name, native=True)
        self.assertNotEqual(p.returncode, 0)
        self.assertEqual(self.saved.read_text(), 'preserve')
        self.assertFalse(list((self.root / 'cops/output').glob('*')))
        p = self.invoke('511', 'src', '--save', self.saved.name)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue(json.loads(self.saved.read_bytes())['lines'][0].endswith('\udcff'))
