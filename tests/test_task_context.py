"""Task context comes from regular files in the index and obeys the caller's budget."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which('git'), 'needs Git')
class BriefTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
        self.env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1')
        self.cmd('git', 'init', '-q')
        self.cmd('git', 'config', 'core.autocrlf', 'false')
        for name, data in {
            'src/project/foo.py': 'café = 2\n', 'docs/foo.md': '# foo\n',
            'tests/test_foo.py': 'pass\n', 'tests/test_other.py': 'other\n',
            'vendor/project/foo.py': 'vendor\n', 'foo.pem': 'key\n',
            'project/foo.c': 'a\x00b',
        }.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data.encode())
        self.cmd('git', 'add', '.')
        (self.root / 'src/project/foo.py').write_bytes(b'private local edit')
        (self.root / 'foo.py').write_bytes(b'private untracked')

    def cmd(self, *args, stdin='', status=0):
        proc = subprocess.run(args, input=stdin.encode(), capture_output=True, cwd=self.root,
                              env=self.env, timeout=15)
        self.assertEqual(proc.returncode, status, (args, proc.stderr))
        return proc.stdout.decode()

    def cli(self, *args, **kwargs):
        return json.loads(self.cmd(sys.executable, ROOT / 'cops.py', '552', *args, **kwargs))

    def test_names_only_and_no_match(self):
        result = self.cli('project.foo', '-n3')
        self.assertTrue(result['more'])
        self.assertEqual(result['searched'], ['project/foo.c', 'src/project/foo.py', 'docs/foo.md'])
        self.assertEqual(result['files'], [])
        self.assertEqual(self.cli('missing', status=1)['searched'], [])

    def test_task_and_index(self):
        task = 'Add project.foo.run with tests.'
        result = self.cli('-c9', '-', stdin=task)
        self.assertEqual(result['files'], [{'path': 'src/project/foo.py', 'text': 'café = 2\n'}])
        self.assertIn('tests/test_foo.py', result['searched'])
        self.assertNotIn('tests/test_other.py', result['searched'])
        prompt = self.cmd(sys.executable, ROOT / 'tools/task_prompt.py', stdin=task)
        self.assertIn('café = 2', prompt)
        self.assertIn('docs/foo.md', prompt)
        self.assertNotIn('private', prompt)
        self.assertNotIn('foo.pem', prompt)
        self.assertNotIn('\x00', prompt)

    @unittest.skipIf(os.name == 'nt', 'creating symlinks may need privileges')
    def test_symlinks_and_unmerged_working_copy(self):
        (self.root / 'foo.rs').symlink_to('foo.pem')
        self.cmd('git', 'add', 'foo.rs')
        data = self.cli('foo', '-c200')
        self.assertNotIn('foo.rs', data['searched'])
        self.assertNotIn('private', str(data))

    def test_bounds(self):
        for args in [('-c100001', 'foo'), ('-n101', 'foo'), ('-',)]:
            self.assertEqual(self.cmd(sys.executable, ROOT / 'cops.py', '552', *args,
                                      stdin='x' * 65537, status=2), '')
