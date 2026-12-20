"""Read working files, staged files and revisions in one compiler-free command."""
import json
import ntpath
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

CLI = Path(__file__).resolve().parents[1] / 'cops.py'


class PortableGitTests(unittest.TestCase):
    def test_drive_letters_are_local_on_windows(self):
        with patch.object(sys, 'path', [str(CLI.parent), str(CLI.parent / 'src'), *sys.path]):
            from cops_symbol import is_git_path
        with patch.object(os.path, 'splitdrive', ntpath.splitdrive):
            for path in (r'C:\work\a.py', 'D:/work/a.py', r'\\?\C:\work\a.py', 'a.py'):
                self.assertFalse(is_git_path(path), path)
            for path in ('HEAD:pkg/a.py', ':pkg/a.py', ':2:pkg/a.py'):
                self.assertTrue(is_git_path(path), path)
        if os.name == 'posix':
            self.assertTrue(is_git_path('A:pkg/a.py'))

    def repository(self):
        temp = tempfile.TemporaryDirectory(prefix='cops git ')
        self.addCleanup(temp.cleanup)
        root = Path(temp.name) / 'work tree'
        root.mkdir()
        env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
        env.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull,
                   XDG_RUNTIME_DIR=temp.name, XDG_STATE_HOME=temp.name, LC_ALL='C')

        def run(*args, status=0):
            p = subprocess.run(args, cwd=root, env=env, capture_output=True, timeout=20)
            self.assertEqual(p.returncode, status, (args, p.stdout, p.stderr))
            return p.stdout

        run('git', 'init', '-q')
        run('git', 'config', 'core.autocrlf', 'false')
        return root, run

    @unittest.skipUnless(shutil.which('git'), 'Git is optional')
    def test_first_line_of_large_staged_blob_preserves_bytes_and_git_errors(self):
        root, run = self.repository()
        (root / 'log.txt').write_bytes(b'first\r\n' + b'other\n' * 150000)
        run('git', 'add', 'log.txt')
        (root / 'log.txt').write_bytes(b'working tree\n')
        self.assertEqual(json.loads(run(sys.executable, '-S', CLI, '530', ':log.txt', '1'))['lines'], ['first\r'])
        self.assertEqual(run(sys.executable, '-S', CLI, '30', '-r', ':log.txt', '1'), b'first\r\n')
        self.assertEqual(run(sys.executable, '-S', CLI, '530', ':missing.log', '1', status=2), b'')

    @unittest.skipUnless(shutil.which('git'), 'Git is optional')
    def test_untracked_review_and_python_symbols_preserve_index(self):
        root, run = self.repository()
        run('git', 'read-tree', '--empty')
        index = root / '.git/index'

        def review(*args, status=0):
            before = index.stat().st_mtime_ns, index.read_bytes()
            output = run(sys.executable, '-S', CLI, '51', *args, status=status)
            self.assertEqual((index.stat().st_mtime_ns, index.read_bytes()), before)
            return output

        self.assertTrue(json.loads(review('-u', '--json'))['clean'])
        self.assertEqual(review('-uq', '-l2').splitlines(), [b'clean'])
        tracked = 'pkg/λ source.py'
        source = root / tracked
        source.parent.mkdir()
        source.write_bytes(b'def answer():\n    return 0\n')
        run('git', 'add', '--', tracked)
        source.write_bytes(b'def answer():\n    return 42\n')
        note = 'pkg/日本 語.txt'
        (root / note).write_bytes(b'first\nprivate content   \n')
        (root / 'second file.txt').write_bytes(b'ok\n')
        diagnostic = f'{note}:2: trailing whitespace.'
        text = review('-u', status=1).decode()
        self.assertEqual(review('-uq', status=1).decode(), text)
        self.assertEqual(review('-su', '-n1', status=1), review('-u', '-n1', status=1))
        self.assertIn(diagnostic, text)
        self.assertNotIn('private content', text)
        self.assertIn(diagnostic, review('-u', '-g', note, status=1).decode())
        result = json.loads(review('-uS', '--json', status=1))
        self.assertFalse(result['passed'])
        groups = {g['scope']: g for g in result['diffs']}
        self.assertEqual(groups['untracked']['files_total'], 2)
        self.assertEqual(groups['untracked']['diagnostics'], diagnostic)
        changed, = groups['unstaged']['files']
        self.assertEqual(changed['path'], tracked)
        self.assertEqual(changed['symbols'], [dict(name='answer', old=[[2, 2]], new=[[2, 2]])])
        (root / note).write_bytes(b'first\nsecond\n')
        self.assertEqual(review('-su').decode().splitlines(),
                         [f'AM {tracked}', f'?? {note}', '?? second file.txt'])
        fixed = json.loads(review('-uS', '--json'))
        self.assertTrue(fixed['passed'])
        self.assertFalse(fixed['clean'])

    @unittest.skipUnless(shutil.which('git'), 'Git is optional')
    def test_long_definition_hint_reads_the_original_git_version(self):
        root, run = self.repository()
        name = "large file's contents.py"
        body = b'def read():\n' + b'    x = 42\n' * 500
        for version in ('revision', 'staged', 'working'):
            (root / name).write_bytes(body + f"    return '{version}'\n".encode())
            if version != 'working':
                run('git', 'add', '--', name)
            if version == 'revision':
                tree = run('git', 'write-tree').decode().strip()
        for path, version in ((tree + ':' + name, 'revision'), (':' + name, 'staged'), (name, 'working')):
            with self.subTest(path=path):
                preview = run(sys.executable, '-S', CLI, '27', '-G', 'read', path)
                hint = shlex.split(preview.decode().splitlines()[-1].removeprefix('... '))
                if version == 'working':
                    self.assertEqual(hint, ['sed', '-n', '1,502p', '--', name])
                    continue
                self.assertEqual(hint, ['114', '-Gb', path + ':1-502'])
                restored = run(sys.executable, '-S', CLI, *hint)
                self.assertEqual(restored.splitlines(), (body + f"    return '{version}'\n".encode()).splitlines())

    @unittest.skipUnless(shutil.which('git'), 'Git is optional')
    def test_long_definition_hint_with_a_bare_carriage_return(self):
        root, run = self.repository()
        body = b'def read():\n' + b'    x = 42\n' * 500 + b'    return x'
        (root / 'x.py').write_bytes(b'# comment\r' + body + b'\nOTHER = 9\n')
        run('git', 'add', 'x.py')
        for name in ('x.py', ':x.py'):
            with self.subTest(name=name):
                preview = run(sys.executable, '-S', CLI, '27', '-G', 'read', name)
                hint = shlex.split(preview.decode().splitlines()[-1].removeprefix('... '))
                self.assertEqual(hint[0], '527')
                restored = json.loads(run(sys.executable, '-S', CLI, *hint))
                self.assertEqual(restored['definitions'][0]['source'], body.decode())

    @unittest.skipUnless(shutil.which('git'), 'Git is optional')
    def test_mixed_absolute_worktree_index_and_tree(self):
        root, run = self.repository()
        relative = 'pkg/sample file.py'
        source = root / relative
        source.parent.mkdir()
        names = ['working', 'staged', 'revision']
        for name in reversed(names):
            source.write_bytes(f'def {name}():\n    return 1\n'.encode() + b'# padding\n' * 20000)
            if name != 'working':
                run('git', 'add', '--', relative)
            if name == 'revision':
                tree = run('git', 'write-tree').decode().strip()
        paths = [str(source), ':' + relative, tree + ':' + relative]
        locations = [p + ':1' for p in paths]
        for command, field, args in [
            ('527', 'definitions', [','.join(names), *paths]),
            ('528', 'symbols', paths),
            ('529', 'definitions', [','.join(names), *paths]),
            ('614', 'blocks', ['-s', *locations]),
            ('614', 'blocks', ['-C0', *locations]),
        ]:
            with self.subTest(command=command, option=args[0]):
                rows = json.loads(run(sys.executable, '-S', CLI, command, '-G', *args))[field]
                self.assertEqual([r['path'] for r in rows], paths)
                if '-C0' in args:
                    self.assertEqual([r['lines'] for r in rows], [[f'def {name}():'] for name in names])
                else:
                    self.assertEqual([r['name'] for r in rows], names)


if __name__ == '__main__':
    unittest.main()
