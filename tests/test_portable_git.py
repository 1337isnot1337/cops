"""Read working files, staged files and revisions in one compiler-free command."""
import json
import ntpath
import os
from pathlib import Path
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

    @unittest.skipUnless(shutil.which('git'), 'Git is optional')
    def test_mixed_absolute_worktree_index_and_tree(self):
        temp = tempfile.TemporaryDirectory(prefix='cops git ')
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
        env.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull, GIT_OPTIONAL_LOCKS='0',
                   XDG_RUNTIME_DIR=str(root), XDG_STATE_HOME=str(root))

        def run(*args):
            p = subprocess.run(args, cwd=root, env=env, capture_output=True, timeout=20)
            self.assertEqual(p.returncode, 0, (args, p.stdout, p.stderr))
            return p.stdout

        run('git', 'init', '-q')
        run('git', 'config', 'core.autocrlf', 'false')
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
