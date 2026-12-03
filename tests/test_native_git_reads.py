"""Compare native Git projections byte-for-byte with the Python CLI."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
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
