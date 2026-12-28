"""Compare the native text shortcuts to the Python CLI, including exit status and both streams."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / 'build/cops'


@unittest.skipUnless(BINARY.is_file() and shutil.which('rg'), 'requires a native build and ripgrep')
class NativeTextTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ids = set(subprocess.check_output([BINARY, '--native-ids'], text=True).split())
        if '110' not in ids:
            raise unittest.SkipTest('native text search requires Jansson')
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        base = Path(cls.temp.name)
        cls.deps = base / 'deps'
        cls.deps.mkdir()
        (cls.deps / 'rg').symlink_to(shutil.which('rg'))
        cls.native = base / 'native'
        cls.python = base / 'python'
        for destination, options in ((cls.python, []), (cls.native, ['--native'])):
            subprocess.run([ROOT / 'cops.py', 'link', destination, *options], check=True,
                           stdout=subprocess.DEVNULL)
        cls.work = base / 'src'
        cls.work.mkdir()
        (cls.work / 'notes').write_bytes(b'# Title\r\n###### Six\n####### Seven\n##\tTab\n## Last')
        (cls.work / 'api.py').write_text(' async def ignored():\nasync def café():\nclass A:\ndef main():\n')
        (cls.work / 'empty').touch()
        (cls.work / 'sub').mkdir()
        (cls.work / 'sub/odd\tname').write_text(' theorem indented\n' + ''.join(
            f'{word} x\n' for word in ('theorem', 'lemma', 'def', 'abbrev', 'structure', 'inductive')))
        (cls.work / '.ignore').write_text('ignored\n')
        (cls.work / 'ignored').write_text('# Ignored')

    def compare(self, name, *args, standalone=True, in_process=False):
        args = list(map(str, args))
        expected = subprocess.run([self.python / name, *args], cwd=self.work, capture_output=True)
        env = {**os.environ, 'PATH': str(self.deps)} if standalone else None
        if in_process:
            env['PATH'] = ''
        actual = subprocess.run([self.native / name, *args], cwd=self.work, env=env, capture_output=True)
        self.assertEqual((actual.returncode, actual.stdout, actual.stderr),
                         (expected.returncode, expected.stdout, expected.stderr))
        return actual

    def test_single_file_presets_run_without_external_programs(self):
        for name, path in [('110', 'notes'), ('111', 'api.py'), ('112', './sub/odd\tname')]:
            for code in (name, str(int(name) + 500)):
                self.compare(code, path, in_process=True)
                self.compare(code, '-n1', path, in_process=True)
                self.compare(code, 'empty', in_process=True)
        source = self.work / 'spaced'
        source.write_text('prefix\n' * 10000 + 'def hit():\nclass Match:\n  pass\nasync def end():')
        self.addCleanup(source.unlink)
        self.compare('611', 'spaced', '--limit=3', in_process=True)

    def test_byte_order_mark_is_handled_by_ripgrep(self):
        source = self.work / 'bom'
        self.addCleanup(source.unlink)
        for codec in ('utf-8-sig', 'utf-16'):
            source.write_bytes('# Héading\nother\n## Last'.encode(codec))
            self.compare('610', 'bom')

    def test_repeated_headings_and_declarations_keep_every_hit(self):
        source = self.work / 'presets'
        self.addCleanup(source.unlink)
        for name, line in [('110', '# Intro'), ('111', 'def read():'), ('112', 'def x := 1')]:
            with self.subTest(name=name):
                source.write_text((line + '\n') * 3 + '\n' + line)
                page = self.compare(name, source.name, in_process=True)
                self.assertEqual(page.stdout, f'1-3,5:{line}\n'.encode())
                self.compare(name, '-n2', source.name, in_process=True)
                self.compare(name, source.name, 'empty')
                self.compare(str(int(name) + 500), source.name, in_process=True)

    def test_reference_parity_with_only_ripgrep_on_path(self):
        for args in [
            ('110', 'notes'), ('c', '--json', 'text', 'headings', 'notes'), ('610', 'notes', '-n', 1),
            ('c', 'text', 'defs', '-n', 1, 'api.py'), ('611', 'api.py'), ('111', 'api.py', 'empty'),
            ('112', 'sub'), ('612', 'sub', '--limit', 4), ('110', '-n', 1), ('110', '.'),
            ('111', 'empty'), ('611', 'empty'), ('112', './sub/odd\tname', '--json'),
        ]:
            with self.subTest(args=args):
                self.compare(*args)

    def test_limits_binary_paths_and_save_fall_back(self):
        for name, data in [('invalid', b'# \xff\n'), ('large', b'# ' + b'x' * 24000)]:
            (self.work / name).write_bytes(data)
            self.addCleanup((self.work / name).unlink)
        for args in [
            ('610', 'invalid'), ('610', 'large'), ('111', 'missing'), ('110', '-n', 0),
            ('610', 'notes', 'missing'),
            ('110', 'notes', '-n', 1, 'empty'), ('110', 'notes', '--save', 'notes'),
            ('611', 'api.py', '--save', 'snapshot.json'),
        ]:
            with self.subTest(args=args):
                self.compare(*args, standalone=False)
        snapshot = self.work / 'snapshot.json'
        self.addCleanup(snapshot.unlink)
        self.assertEqual(len(json.loads(snapshot.read_bytes())['matches']), 3)

    def test_lean_declarations_and_lexical_state(self):
        keywords = ('theorem', 'lemma', 'def', 'abbrev', 'structure', 'inductive',
                    'class', 'instance', 'axiom', 'opaque', 'example')
        declarations = [f'{word} item : True' for word in keywords]
        declarations += [
            '@[outer [inner]] @[simp] private protected noncomputable partial unsafe scoped local def x',
            'instance : True', 'example : True', 'instance{a : Type}', 'example[True]', 'def(x : Nat)',
            'theorem after_string : True',
            "def quote : Char := '\"'", 'lemma after_char : True',
            '@[deprecated "use ] instead"] theorem after_attr : True',
        ]
        contents = ('/-\ntheorem fake : True\n/- nested\n-/ theorem fake -/\n'
                    '/-- docstring\ntheorem fake : True\n-/\n'
                    '-- theorem fake\n-- /-\n'
                    'definition x\ntheorem_helper x\nexample1 x\nclass_name x\ndefeq x\n'
                    'def string := "escaped \\\" /- still string"\n'
                    + '\n'.join(declarations) + '\n')
        with tempfile.TemporaryDirectory(dir=self.work) as directory:
            source = Path(directory) / 'sample.lean'
            source.write_text(contents)
            for path in (source, Path(directory)):
                with self.subTest(path=path):
                    result = self.compare('612', '-n', '100', path, standalone=False)
                    rows = json.loads(result.stdout)['matches']
                    self.assertEqual([row['text'] for row in rows],
                                     ['def string := "escaped \\\" /- still string"', *declarations])
            self.compare('612', '-n', '100', source, in_process=True)
            (Path(directory) / 'a.lean').write_text('private lemma first : True\n/-\n')
            page = self.compare('612', '-n2', directory)
            self.assertEqual([row['text'].split()[0] for row in json.loads(page.stdout)['matches']], ['private', 'def'])

    def test_global_limit_across_multiple_matching_files(self):
        with tempfile.TemporaryDirectory(dir=self.work) as directory:
            for name in ['a', 'b']:
                (Path(directory) / name).write_text('# one\n## two\n')
            env = {**os.environ, 'PATH': str(self.deps)}
            result = subprocess.run([self.native / '610', directory, '-n', '3'], capture_output=True,
                                    check=True, env=env)
            rows = json.loads(result.stdout)['matches']
            self.assertEqual(len(rows), 3)
            self.assertEqual({Path(row['path']).name for row in rows}, {'a', 'b'})
            for row in rows:
                self.assertEqual(row['text'], ('# one', '## two')[row['line'] - 1])
