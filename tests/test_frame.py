import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from cops_frame import GUIDE

ROOT = Path(__file__).resolve().parents[1]


class ShellFrameGuide(unittest.TestCase):
    def test_portable_name_id_and_save(self):
        cli = ROOT / 'cops.py'
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / 'guide.json'
            subprocess.run([cli, 'frame', '--save', destination], capture_output=True, check=True)
            self.assertEqual(json.loads(destination.read_text())['guide'], GUIDE)
        self.assertEqual(subprocess.check_output([cli, '9'], text=True), GUIDE + '\n')

    @unittest.skipUnless((ROOT / 'build/cops').is_file(), 'build the native CLI first')
    def test_native_numbered_links_and_discovery(self):
        binary = ROOT / 'build/cops'
        with tempfile.TemporaryDirectory() as directory:
            for name, expected in [('9', GUIDE), ('509', json.dumps({'guide': GUIDE}, separators=(',', ':')))]:
                link = Path(directory) / name
                link.symlink_to(binary)
                self.assertEqual(subprocess.check_output([link], env={'PATH': directory}, text=True), expected + '\n')
        self.assertIn('9', subprocess.check_output([binary, '--native-ids'], text=True).splitlines())
        self.assertIn('9 # frame', subprocess.check_output([binary, '8', 'shell', 'frame'], text=True))
