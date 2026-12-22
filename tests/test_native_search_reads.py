"""Differential checks for native match and files and their ripgrep streams."""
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
class SearchReadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ids = set(subprocess.check_output([BINARY, '--native-ids'], text=True).split())
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        base = Path(cls.temp.name)
        cls.deps = base / 'deps'
        cls.deps.mkdir()
        (cls.deps / 'rg').symlink_to(shutil.which('rg'))
        cls.native = base / 'native'
        cls.python = base / 'python'
        for dest, flags in ((cls.native, ['--native']), (cls.python, [])):
            subprocess.run([ROOT / 'cops.py', 'link', dest, *flags], check=True, stdout=subprocess.DEVNULL)
        cls.work = base / 'src'
        cls.work.mkdir()
        (cls.work / 'code').write_bytes(b'foo\nFOO.*\r\nembedded\tFOO\n')
        (cls.work / 'empty').touch()
        (cls.work / '.ignore').write_text('ignored\n')
        (cls.work / 'ignored').write_text('secret')
        (cls.work / 'sub').mkdir()
        (cls.work / 'sub/é\nAPI.py').write_text('one needle\n')
        (cls.work / 'sub/other.txt').touch()
        (cls.work / '-dashed').write_text('-key\n')

    def compare(self, name, *args, standalone=True, env=None):
        extra = {**os.environ, **(env or {})}
        for_native = {**extra, 'PATH': str(self.deps)} if standalone else extra
        expected = subprocess.run([self.python/name, *args], cwd=self.work, capture_output=True, env=extra)
        actual = subprocess.run([self.native/name, *args], cwd=self.work, capture_output=True, env=for_native)
        self.assertEqual((actual.returncode, actual.stdout, actual.stderr),
                         (expected.returncode, expected.stdout, expected.stderr))
        return actual

    def test_match_native_text_json_and_limits(self):
        if '10' not in self.ids:
            self.skipTest('match requires native Jansson')
        for args in [
            ('10', '-Fin1', 'foo.*', 'code'), ('510', 'FoO', '-i', 'code'), ('10', '^embedded', 'code'),
            ('c', 'match', '--fixed-strings', 'needle', 'sub'), ('510', 'unmatched', 'code', 'empty'),
            ('10', '-F', '--', '-key', '-dashed'), ('10', 'secret'), ('10', 'needle', '--limit=1'),
        ]:
            with self.subTest(args=args):
                self.compare(*args)
        # Use a regex to exercise the stream, bypassing single-file literal searches.
        # An unbounded producer must not be drained after the first match.
        with tempfile.TemporaryDirectory() as folder:
            fake = Path(folder) / 'rg'
            fake.write_text('#!/bin/sh\nwhile :; do printf \'%s\\n\' '
                            '\'{"type":"match","data":{"path":{"text":"code"},"lines":{"text":"hit\\n"},'
                            '"line_number":1}}\'; done\n')
            fake.chmod(0o755)
            result = subprocess.run([self.native/'10', '-n1', '^hit', 'code'], cwd=self.work,
                                    capture_output=True, env={**os.environ, 'PATH': folder}, timeout=4)
            self.assertEqual((result.returncode, result.stdout), (0, b'1:hit\n+ -s 1\n'))

    def test_match_traversal_globs_and_hidden_files(self):
        if '10' not in self.ids:
            self.skipTest('match requires native Jansson')
        with tempfile.TemporaryDirectory(dir=self.work) as directory:
            root = Path(directory)
            hidden = root / '.internal'
            hidden.mkdir()
            for path in [root/'visible.py', root/'skip.txt', hidden/'skip.py', hidden/'keep.py']:
                path.write_text('marker\nmarker\n')
            scope = root.name
            visible = self.compare('10', '-g', '*.py', '-g', '!**/.internal/**', 'marker', scope)
            self.assertEqual((visible.returncode, visible.stdout.decode().splitlines()),
                             (0, [f'{scope}/visible.py', '1:marker', '2:marker']))
            flags = ('--hidden', '--glob=*.py', '-g!**/visible.py', '-g!**/skip.py',
                     '-g!**/keep.py', '-g=**/keep.py')
            selected = self.compare('510', *flags, 'marker', scope)
            self.assertEqual(selected.returncode, 0)
            records = json.loads(selected.stdout)['matches']
            self.assertEqual([(row['path'], row['line'], row['text']) for row in records],
                             [(f'{scope}/.internal/keep.py', n, 'marker') for n in (1, 2)])
            self.assertEqual(self.compare('10', *flags, '-g!**/keep.py', 'marker', scope).returncode, 1)
            listed = self.compare('521', *flags, '.', scope)
            self.assertEqual((listed.returncode, json.loads(listed.stdout)['paths']),
                             (0, [f'{scope}/.internal/keep.py']))
            listed = self.compare('21', '--hidden', '-g', f'{scope}/.internal/keep.py')
            self.assertEqual((listed.returncode, listed.stdout), (0, f'{scope}/.internal/keep.py\n'.encode()))
            self.assertEqual(self.compare('21', '-g', '*.py', 'keep', scope).returncode, 1)

    def test_files_native_path_framing_regex_options_and_no_match(self):
        for args in [
            ('21', '-c', 'é|other', 'sub'), ('521', '-c', 'API|txt', 'sub'),
            ('21', '-s1', 'other|API|é', 'sub'), ('521', '-n0', 'other|API', 'sub'),
            ('21', '-c', '-i', 'api|OTHER', 'sub'), ('521', '-c', 'API[.]py$|txt$', 'sub'),
            ('21', r'API\|other', 'sub'), ('521', 'a|b|c|d|e|f|g|h|other', 'sub'),
            ('21', '-c', 'missing|', 'sub'), ('21', 'missing|nothing', 'sub'),
            ('21', '-i', 'api[.]PY$', 'sub'), ('521', '--ignore-case', '--limit=1', 'api[.]PY$'),
            ('c', 'files', '--json', 'other[.]txt$', 'sub'), ('521', 'ignored'), ('21', 'absent'),
            ('21', '--', '-dashed$', '-dashed'), ('21', '-n1', 'code', 'code', 'empty'),
        ]:
            with self.subTest(args=args):
                self.compare(*args)
        # NUL-delimited paths and the global maximum must also work on an endless list.
        with tempfile.TemporaryDirectory() as folder:
            fake = Path(folder) / 'rg'
            fake.write_text('#!/bin/sh\nif [ "$1" = "--files" ]; then '
                            'while :; do printf "file\\000"; done\nelse exec '
                            + shutil.which('rg') + ' "$@"; fi\n')
            fake.chmod(0o755)
            result = subprocess.run([self.native/'521', '-n2', 'file'], capture_output=True,
                                    env={**os.environ, 'PATH': folder}, timeout=4)
            self.assertEqual((result.returncode, result.stdout), (0, b'{"paths":["file","file"],"next":2}\n'))

    def test_files_preserve_a_leading_byte_order_mark(self):
        name = '\ufeffapple.txt'
        path = self.work / name
        path.touch()
        self.addCleanup(path.unlink)
        for args, expected in [
            (('apple',), [name]), (('APPLE',), []),
            (('^apple',), []), (('^\ufeffapple[.]txt$',), [name]),
            (('-in1', 'APPLE'), [name]),
        ]:
            with self.subTest(args=args):
                result = self.compare('21', '--json', *args, name)
                self.assertEqual(result.returncode, 0 if expected else 1)
                self.assertEqual(json.loads(result.stdout), {'paths': expected})

        for raw in (b'\xff\xfeapple.txt', b'\xfe\xffapple.txt'):
            with self.subTest(raw=raw):
                path = self.work / os.fsdecode(raw)
                path.touch()
                self.addCleanup(path.unlink)
                result = self.compare('21', '--json', 'apple', path.name, standalone=False)
                self.assertEqual(result.returncode, 0)
                self.assertEqual([os.fsencode(p) for p in json.loads(result.stdout)['paths']], [raw])

    def test_path_previews_distinguish_quoted_names_from_escaped_names(self):
        names = ['line\nbreak.py', r'"line\nbreak.py"', '"plain.py"', 'plain.py', 'in"side.py']
        with tempfile.TemporaryDirectory() as folder:
            for name in names:
                (Path(folder) / name).write_text('needle\n')
            for runner in (self.native, self.python):
                for command, args in [('21', ['py']), ('10', ['-f', 'needle', *names])]:
                    with self.subTest(runner=runner.name, command=command):
                        output = subprocess.check_output([runner/command, *args], cwd=folder)
                        lines = output.decode().splitlines()
                        self.assertEqual(len(set(lines)), len(names))
                        self.assertIn('plain.py', lines)
                        self.assertIn('in"side.py', lines)
                        decoded = [json.loads(s) if s.startswith('"') else s for s in lines]
                        self.assertCountEqual(decoded, names)

    def test_filename_alternatives_walk_once(self):
        with tempfile.TemporaryDirectory() as folder:
            fake = Path(folder) / 'rg'
            fake.write_text('#!/bin/sh\necho "$1" >> calls\n'
                            'if [ "$1" = "--files" ]; then '
                            'printf "changelog\\000docs/commands-and-groups.rst\\000docs/groups.rst\\000"; '
                            'else exec ' + shutil.which('rg') + ' "$@"; fi\n')
            fake.chmod(0o755)
            result = subprocess.run([self.native/'21', 'command|group', 'docs'], cwd=folder,
                                    capture_output=True, env={**os.environ, 'PATH': folder}, timeout=4)
            self.assertEqual((result.returncode, result.stdout, result.stderr),
                             (0, b'docs/commands-and-groups.rst\ndocs/groups.rst\n', b''))
            self.assertEqual((Path(folder) / 'calls').read_text().splitlines(), ['--files'])

    def test_fallback_diagnostics_save_and_non_utf8(self):
        for args in [('510', 'foo', 'code', 'missing'), ('521', 'code', 'code', 'missing'),
                     ('21', '['), ('10', '[', 'code'), ('10', 'foo', 'code', '-i', 'empty'),
                     ('10', 'foo', 'code', '--save', 'code')]:
            with self.subTest(args=args):
                self.compare(*args, standalone=False)
        invalid = os.fsdecode(b'bad-\xff')
        path = self.work / invalid
        path.write_bytes(b'foo\xfe\n')
        self.addCleanup(path.unlink)
        self.compare('510', 'foo', invalid, standalone=False)
        self.compare('521', 'bad', invalid, standalone=False)

    def test_literal_paths_need_only_the_walker_even_across_pipe_boundaries(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            rg = root / 'rg'
            rg.write_text('#!/bin/sh\necho "$1" >> calls\n'
                          'if [ "$1" = "--files" ]; then exec /bin/cat listing; fi\n'
                          f'exec "{shutil.which("rg")}" "$@"\n')
            rg.chmod(0o700)
            keep = [f'src/{i}/file_🌲\t{n}.py' for i, n in enumerate(range(1200))]
            paths = [p for i, name in enumerate(keep) for p in ('x' * (i % 127 + 1), name, 'no')]
            (root / 'listing').write_bytes(('\0'.join(paths) + '\0').encode())
            for pattern, calls in [('file_🌲', 1), ('file_🌲.*', 2)]:
                with self.subTest(pattern=pattern):
                    (root / 'calls').write_bytes(b'')
                    result = subprocess.run([self.native / '521', '-n1000', pattern], cwd=root,
                                            env={**os.environ, 'PATH': folder}, capture_output=True, timeout=8)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(json.loads(result.stdout)['paths'], keep[:1000])
                    self.assertEqual(len((root / 'calls').read_text().splitlines()), calls)

    def test_counted_search_pages_are_stable_and_preserve_every_name(self):
        with tempfile.TemporaryDirectory(dir=self.work) as tmp:
            root = Path(tmp)
            files = [f'feature_for_agent_{n:03}.py' for n in range(37)] + ['feature_for_agent_🌲\n.py']
            for name in reversed(files):
                (root / name).touch()
            (root / 'excluded.py').touch()
            (root / '.feature_for_agent_hidden.py').touch()
            wanted = [f'{root.name}/{name}' for name in files]
            paths, skip = [], 0
            while skip is not None:
                result = self.compare('521', f'-s{skip}', '-n7', 'feature_for_agent', root.name)
                data = json.loads(result.stdout)
                self.assertEqual(data['total'], len(files))
                self.assertEqual(data['paths'], wanted[skip:skip + 7])
                paths.extend(data['paths'])
                skip = data.get('next')
                if skip is not None:
                    self.assertEqual(skip, len(paths))
            self.assertEqual(paths, wanted)
            result = self.compare('21', '-cn7', 'feature_for_agent', root.name)
            self.assertIn('38 paths\n', result.stdout.decode())
            self.assertIn('…', result.stdout.decode())
            self.assertTrue(result.stdout.endswith(b'+ -s 7\n'))
            self.compare('521', '--hidden', '--skip=37', '-ic', 'FEATURE.*[.]py$', root.name)
            self.compare('21', '-s35', 'feature', root.name)
            self.compare('521', '--count', '-g', '*.py')
            saved = root / 'result.json'
            self.compare('521', '-cn7', 'feature_for_agent', root.name, '--save', str(saved), standalone=False)
            self.assertEqual(json.loads(saved.read_bytes()), {'paths': wanted, 'total': len(wanted)})
            self.assertEqual(self.compare('21', '-c', 'absent', root.name).stdout, b'0 paths\n')
            self.assertEqual(self.compare('521', '-s99', 'feature', root.name).returncode, 1)
            self.assertEqual(self.compare('21', '-s-2', 'feature', root.name, standalone=False).returncode, 2)

    def test_counted_search_saves_all_and_protects_paths_outside_the_page(self):
        with tempfile.TemporaryDirectory(dir=self.work) as tmp:
            root = Path(tmp)
            paths = [root / f'item{i}.py' for i in range(10)]
            for p in paths:
                p.write_text('keep me')
            dest = root / 'save.json'
            args = ('521', '-s2', '-n3', 'item', root.name, '--save')
            result = self.compare(*args, str(dest), standalone=False)
            self.assertEqual(json.loads(result.stdout)['total'], 10)
            self.assertEqual(json.loads(dest.read_text()), {
                'paths': [str(p.relative_to(self.work)) for p in paths], 'total': len(paths)})
            self.assertEqual(self.compare(*args, str(paths[8]), standalone=False).returncode, 2)
            self.assertEqual(paths[8].read_text(), 'keep me')
