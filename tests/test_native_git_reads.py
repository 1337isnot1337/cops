"""Compare native Git projections byte-for-byte with the Python CLI."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
NATIVE = ROOT / 'build' / 'cops'
REFERENCE = ROOT / 'cops.py'


@unittest.skipUnless(NATIVE.is_file(), 'build the native CLI with make')
class NativeGitReads(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.base = Path(tmp.name)
        cls.links = [cls.base / 'python-links', cls.base / 'native-links']
        for folder, flags in zip(cls.links, ([], ['--native'])):
            subprocess.run([REFERENCE, 'link', folder, *flags], check=True, capture_output=True)
        cls.repo = cls.base / 'repo'
        cls.repo.mkdir()
        cls.git_only = cls.base / 'git-only'
        cls.git_only.mkdir()
        (cls.git_only / 'git').symlink_to(shutil.which('git'))
        cls.env = {**os.environ, 'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': os.devnull,
                   'GIT_AUTHOR_NAME': 'Author', 'GIT_AUTHOR_EMAIL': 'author@example.invalid',
                   'GIT_COMMITTER_NAME': 'Author', 'GIT_COMMITTER_EMAIL': 'author@example.invalid'}
        def git(*args):
            subprocess.run(['git', *args], cwd=cls.repo, env=cls.env, check=True, capture_output=True)
        git('init', '-b', 'main')
        cls.sub = cls.repo / 'some files'
        cls.sub.mkdir()
        for name in ('a', 'b', 'c', 'with\ttab\nand newline'):
            (cls.sub / name).write_bytes(b'first\n\r\nthird\xff\nlast')
        (cls.repo / 'blob').write_bytes('first\n\r\ncafé'.encode())
        (cls.repo / 'big').write_bytes(b'normal\n' + b'a' * 90000)
        (cls.repo / 'nul').write_bytes(b'a\x00b\n')
        git('add', '.')
        git('commit', '-m', 'initial "commit"')
        git('branch', 'base')
        (cls.repo / 'blob').write_bytes('updated\n\r\ncafé'.encode())
        git('commit', '-am', 'subject with café')
        git('worktree', 'add', '--detach', str(cls.base / 'extra tree'))
        for name in ('a', 'b', 'c', 'with\ttab\nand newline'):
            (cls.sub / name).write_text('changed')
        (cls.repo / 'added tab\t').touch()
        git('add', 'added tab\t')
        (cls.sub / 'new\npath').touch()

    def compare(self, *args, cwd=None, python_free=True, symlink=False):
        args = [str(a) for a in args]
        name = args.pop(0) if symlink else 'c'
        cmds = [folder / name for folder in self.links]
        results = []
        for k, binary in enumerate(cmds):
            env = self.env.copy()
            if k == 1 and python_free:
                env['PATH'] = str(self.git_only)
            proc = subprocess.run([binary, *args], env=env, cwd=cwd or self.repo, capture_output=True)
            results.append((proc.returncode, proc.stdout, proc.stderr))
        self.assertEqual(*results, msg=f'{cmds[1].name} {args}')
        return results[1]

    def test_whole_blob_and_single_line(self):
        self.assertEqual(self.compare(30, 'HEAD:blob', 1), (0, b'updated\n', b''))
        self.assertEqual(self.compare(30, 'HEAD:blob', 2, '-r'), (0, b'\r\n', b''))
        self.assertEqual(self.compare(30, 'HEAD:nul', '-r'), (0, b'a\x00b\n', b''))
        self.assertEqual(self.compare(30, 'HEAD:blob', 3, '-r'), (0, 'café'.encode(), b''))
        self.compare(530, 'HEAD:blob')
        self.compare(530, 'HEAD:blob', 100)

    def test_several_object_ids_in_one_request(self):
        refs = ['HEAD', 'base', 'HEAD:some files/a', 'HEAD~1', 'HEAD^{tree}', 'HEAD']
        for args in [('repo', 'sha', *refs), (37, *refs)]:
            result = self.compare(*args)
            self.assertEqual(result[0], 0)
            self.assertEqual(len(result[1].splitlines()), len(refs))
        status, out, err = self.compare(537, *refs * 32, symlink=True)
        self.assertEqual((status, err), (0, b''))
        self.assertEqual(len(json.loads(out)['shas']), len(refs) * 32)
        for invalid in ['HEAD..base', 'HEAD^@', 'missing']:
            self.assertEqual(self.compare(37, 'HEAD', invalid)[:2], (2, b''))

    def test_named_numeric_and_json_commands_without_python(self):
        cases = [
            ('lines', 30, ('HEAD:blob', 2, 5, '-n')),
            ('last', 31, ('base', '--full')),
            ('changed', 32, ('--filter', 'M')),
            ('tree-files', 39, ('HEAD~1',)),
            ('commit-files', 40, ('HEAD',)),
            ('divergence', 41, ('base', 'HEAD')),
            ('history', 42, ('2', '--ref', 'main')),
            ('untracked', 43, ()),
            ('refs', 44, ()),
            ('tracked-count', 45, ()),
            ('trees', 46, ()),
            ('contains', 48, ('HEAD', 'base')),
        ]
        for name, code, args in cases:
            with self.subTest(name=name):
                self.compare('repo', name, *args)
                self.compare(code + 500, *args, symlink=True)
                self.compare('--json', 'repo', name, *args)

    def test_empty_results_grouped_paths_and_worktree_scope(self):
        for wd, args in [
                (self.repo, (32, '--staged', '--filter', 'M')),
                (self.repo, (532, '--staged', '--filter', 'A')),
                (self.repo, (32, 'base', 'HEAD')),
                (self.repo, (42, '--ref', 'main..main')),
                (self.repo, (542, '--ref', 'main..main')),
                (self.repo, (30, 'HEAD:blob', 100, 200)),
                (self.repo, (530, 'HEAD:blob', 100, 200)),
                (self.repo, (48, 'base')),
                (self.sub, (39,)),
                (self.sub, (43,)),
                (self.sub, (545,)),
                (self.base / 'extra tree', (46,))]:
            with self.subTest(args=args, cwd=wd):
                self.compare(*args, cwd=wd)
        self.assertIn(b'some files/\n\ta\n\tb\n\tc\n', self.compare(32)[1])
        self.assertEqual(self.compare(48, 'HEAD', 'base'), (1, b'', b''))

    def test_fallback_preserves_diagnostics_and_non_utf8(self):
        for args in [(30, 'HEAD:nothing', 1, 2), (30, 'HEAD:blob', 2, 1),
                     (530, 'HEAD:some files/a', 3, 3), (32, '--staged', 'base', 'HEAD'),
                     (32, 'base', '--filter', 'M', 'HEAD'), (39, '--', '--help'),
                     (40, 'base..HEAD'), (41, 'missing', 'HEAD'), (42, '--ref=base'),
                     (44, '--help'), (48, 'missing')]:
            with self.subTest(args=args):
                self.compare(*args, python_free=False)
        for blob in ('HEAD:big', 'HEAD:nul'):
            self.compare(530, blob, 1, 1, python_free=False)
        with tempfile.TemporaryDirectory(dir=self.repo) as folder:
            odd = Path(folder, 'café')
            odd.touch()
            self.compare(543, cwd=folder)
            self.compare(43, cwd=folder)
            odd = odd.rename(Path(folder, 'nonbreaking\u00a0space'))
            self.compare(43, cwd=folder)
            os.rename(odd, os.fsencode(folder) + b'/bad-\xff')
            self.compare(543, cwd=folder, python_free=False)
        args = (539, 'HEAD', '--save', str(self.base / 'saved.json'))
        result = self.compare(*args, python_free=False)
        self.assertEqual(result[0], 0)
        self.assertTrue((self.base / 'saved.json').is_file())

    def test_large_tree_paths_keep_order_and_delimiters_without_a_second_git(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            names = [f'folder/task {i:05d}\t"yes"\n文.py' for i in range(3000)]
            env = dict(self.env, PATH=tmp, XDG_STATE_HOME=tmp)
            (root / 'names').write_bytes(b''.join(s.encode() + b'\0' for s in names))
            git = root / 'git'
            git.write_text('#!/bin/sh\necho call >> calls\nexec /bin/cat names\n')
            git.chmod(0o700)
            for command in ('539', '39'):
                p = subprocess.run([NATIVE, command], cwd=root, env=env, capture_output=True, timeout=15)
                self.assertEqual((p.returncode, p.stderr), (0, b''))
                if command == '539':
                    self.assertEqual(json.loads(p.stdout), {'paths': names})
                else:
                    full = Path(p.stdout.decode().rsplit('Full text: ', 1)[1].strip())
                    self.assertEqual(full.read_text(), '\n'.join(json.dumps(s, ensure_ascii=False) for s in names))
            self.assertEqual((root / 'calls').read_text().splitlines(), ['call', 'call'])

    def test_compact_tree_uses_the_same_templates_for_unicode_and_quotes(self):
        from cops_brief import path_lines
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            names = ['"quote', 'ambiguous…', 'folder/file\n🗂', 'folder/café\t"alpha"']
            names += [f'folder/shared_suffix_names_{k}{i:02d}.png' for k in '文😄😃' for i in range(8)]
            names += [f'module/path/long-file-{i}.py' for i in ('', '1', '2', '3', '4', '5')]
            (root / 'names').write_bytes(b''.join(s.encode() + b'\0' for s in names))
            git = root / 'git'
            git.write_text('#!/bin/sh\necho call >> calls\nexec /bin/cat names\n')
            git.chmod(0o700)
            for query in ('', '文', '😄', 'module/', 'nothing', '.png', 'folder/'):
                selected = [s for s in names if query in s]
                for command in ('13', '513'):
                    p = subprocess.run([NATIVE, command, 'HEAD', query], cwd=root, capture_output=True,
                                       env=dict(self.env, PATH=tmp), timeout=10)
                    self.assertEqual((p.returncode, p.stderr), (0, b''))
                    if command == '513':
                        self.assertEqual(json.loads(p.stdout), {'paths': selected})
                    else:
                        self.assertEqual(p.stdout.decode().splitlines(), list(path_lines(selected)))
            self.assertEqual((root / 'calls').read_text().splitlines(), ['call'] * 14)
