import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from cops_frame import GUIDE, POSITIONAL_GUIDE

POSITIONAL = (POSITIONAL_GUIDE + '\n').encode()
PORTABLE = ROOT / 'cops.py'
NATIVE = ROOT / 'build/cops'


class ShellFrameGuide(unittest.TestCase):
    def test_guide_bytes_match_the_measured_compact_recipes(self):
        named = hashlib.sha256((GUIDE + '\n').encode()).hexdigest()
        positional = hashlib.sha256(POSITIONAL).hexdigest()
        self.assertEqual(named, 'e97819e2a1238e7ba8bb2013f7695c58097b0c5336d409eaf00967ac12da300a')
        self.assertEqual(positional, '86d560a4d6a24768e75f14f1b852a33aae97ac6a941873abbe026a0919d298b2')

    def check_commands(self, cli):
        for args, expected in [([], GUIDE.encode() + b'\n'), (['p'], POSITIONAL)]:
            with self.subTest(cli=cli, args=args), tempfile.TemporaryDirectory() as directory:
                for name in ('frame', '9'):
                    self.assertEqual(subprocess.check_output([cli, name, *args]), expected)
                for command in (['509', *args], ['frame', *args, '--json']):
                    result = json.loads(subprocess.check_output([cli, *command]))
                    self.assertEqual(result, {'guide': expected.decode().rstrip('\n')})
                destination = Path(directory) / 'guide.json'
                subprocess.run([cli, 'frame', *args, '--save', destination], capture_output=True, check=True)
                self.assertEqual(json.loads(destination.read_bytes()), result)
        for args in (['q'], ['p', 'p'], ['--unknown']):
            bad = subprocess.run([cli, '9', *args], capture_output=True)
            self.assertEqual((bad.returncode, bad.stdout), (2, b''))
            self.assertTrue(bad.stderr)
        self.assertIn(b'positional', subprocess.check_output([cli, 'frame', '--help']))
        self.assertEqual(subprocess.check_output([cli, '8', 'positional']), b'9 [p] # frame\n')

    def test_portable(self):
        self.check_commands(PORTABLE)

    @unittest.skipUnless(NATIVE.is_file(), 'build the native CLI first')
    def test_native_and_numbered_links(self):
        self.check_commands(NATIVE)
        with tempfile.TemporaryDirectory() as directory:
            for name in ('9', '509', 'c'):
                (Path(directory) / name).symlink_to(NATIVE)
            for cmd in (['9', 'p'], ['c', 'frame', 'p']):
                self.assertEqual(subprocess.check_output(cmd, env={'PATH': directory}), POSITIONAL)
            data = subprocess.check_output(['509', 'p'], env={'PATH': directory})
            self.assertEqual(json.loads(data)['guide'].encode() + b'\n', POSITIONAL)
            named = subprocess.check_output(['509'], env={'PATH': directory})
            self.assertEqual(json.loads(named)['guide'], GUIDE)
        self.assertIn('9', subprocess.check_output([NATIVE, '--native-ids'], text=True).splitlines())
