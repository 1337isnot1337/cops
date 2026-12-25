"""Check that recent-entry pages skip ls when its collation cannot affect them."""
import json
import os
from pathlib import Path
import resource
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / 'build/cops'
GNU_LS = shutil.which('ls') and b'GNU' in subprocess.run(['ls', '--version'], capture_output=True).stdout
BASE = 1_700_000_000_000_000_000


@unittest.skipUnless(BINARY.is_file(), 'build the native CLI with make')
@unittest.skipUnless(GNU_LS and Path('/usr/bin/ls').exists() and os.path.samefile(shutil.which('ls'), '/usr/bin/ls'),
                     'the native page needs GNU /usr/bin/ls')
class RecentPageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.links = base / 'links'
        subprocess.run([ROOT / 'cops.py', 'link', self.links, '--native'], check=True, stdout=subprocess.DEVNULL)
        # Without Python on PATH, an unexpected fallback fails.
        self.deps = base / 'deps'
        self.deps.mkdir()
        (self.deps / 'ls').symlink_to('/usr/bin/ls')
        self.cwd = base / 'files'
        self.cwd.mkdir()
        self.env = {**os.environ, 'PATH': str(self.deps), 'LC_ALL': 'en_US.UTF-8'}

    def touch(self, name, offset):
        path = self.cwd / name
        path.touch()
        os.utime(path, ns=(BASE + offset, BASE + offset))

    def latest(self, *args, **kwargs):
        return subprocess.run([self.links / '621', *args], cwd=self.cwd, env=self.env,
                              capture_output=True, timeout=30, **kwargs)

    def ls(self):
        output = subprocess.run(['/usr/bin/ls', '-1t', '--zero', './'], cwd=self.cwd, env=self.env,
                                capture_output=True, check=True).stdout
        return [os.fsdecode(name) for name in output.split(b'\0')[:-1]]

    def test_distinct_times_do_not_spool_ls(self):
        # The full listing exceeds the file-size limit, so capturing ls fails.
        for i in range(400):
            self.touch(f'{"n" * 40}{i}', i * 7 % 400)
        self.touch('older-tie-a', -1)
        self.touch('older-tie-B', -1)
        expected = self.ls()

        def limit_files():
            resource.setrlimit(resource.RLIMIT_FSIZE, (4096, 4096))

        for limit in (1, 5, 128):
            for flags in ((), ('-l',)):
                with self.subTest(limit=limit, flags=flags):
                    result = self.latest(*flags, '.', str(limit), preexec_fn=limit_files)
                    self.assertEqual((result.returncode, result.stderr), (0, b''))
                    page = json.loads(result.stdout)
                    names = [row['name'] for row in page['entries']] if flags else page['names']
                    self.assertEqual(names, expected[:limit])

    def test_ties_keep_the_locale_order(self):
        # Limits cover ties inside the page, across its end and beyond it.
        for name, offset in (('new', 9), ('B', 5), ('a', 5), ('C', 5), ('b', 5), ('mid', 3), ('Z', 1), ('y', 1)):
            self.touch(name, offset)
        expected = self.ls()
        for limit in range(1, 10):
            with self.subTest(limit=limit):
                result = self.latest('.', str(limit))
                self.assertEqual((result.returncode, result.stderr), (0, b''))
                self.assertEqual(json.loads(result.stdout)['names'], expected[:limit])
        if expected[1:5] == ['B', 'C', 'a', 'b']:
            self.skipTest('en_US.UTF-8 is not installed, so only byte order was checked')


if __name__ == '__main__':
    unittest.main()
