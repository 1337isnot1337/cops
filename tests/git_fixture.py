"""Give each test a private copy of a small, pre-indexed Git checkout."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


@unittest.skipUnless(shutil.which('git'), 'needs Git')
class GitFixture(unittest.TestCase):
    commit = None

    @classmethod
    def setUpClass(cls):
        cls.template = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        cls.git_env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
        cls.git_env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1')

        def git(*args):
            subprocess.run(['git', *args], cwd=cls.template, env=cls.git_env,
                           capture_output=True, check=True, timeout=30)

        git('init', '-q', '--template=')
        git('config', 'core.autocrlf', 'false')
        for name, data in cls.files.items():
            path = cls.template / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        git('add', '.')
        if cls.commit:
            # Detached maintenance can remove its lock while copytree is reading .git.
            git('-c', 'maintenance.auto=false', '-c', 'user.name=Tester', '-c', 'user.email=tests@example.org',
                'commit', '-qm', cls.commit)

    def setUp(self):
        self.env = self.git_env.copy()
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        shutil.copytree(self.template, self.root, dirs_exist_ok=True)
