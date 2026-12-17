"""Differential checks for the compiled Linux CLI. Build it with make before running."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / 'build/cops'


@unittest.skipUnless(BINARY.is_file(), 'build the native CLI with make')
class NativeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.base = Path(cls.tmp.name)
        cls.python = cls.base / 'python'
        cls.native = cls.base / 'native'
        cls.path = cls.base / 'fixture'
        cls.path.mkdir()
        for dest, flags in ((cls.python, []), (cls.native, ['--native'])):
            subprocess.run([ROOT / 'cops.py', 'link', dest, *flags], check=True, stdout=subprocess.DEVNULL)
        (cls.path / 'log').write_bytes(b'x\r\nx\r\ny\ny\nz\nz')
        (cls.path / 'unicode').write_text('café\ncafé\n')
        (cls.path / 'invalid').write_bytes(b'\xff\x00\n')
        (cls.path / 'large').write_bytes(b'x' * 8000)
        (cls.path / 'data.json').write_text('{"s":"café","items":[{"n":42},false],"r":1.21}')
        (cls.path / 'crash').write_text('Traceback (most recent call last):\n  File "gone.py", line 3, in test\n    f(x)\n    ~~^~\nValueError: stale\n')
        (cls.path / 'link').symlink_to('large')
        subprocess.run(['git','init','-q','-b','main',cls.path], check=True)
        cls.standalone = cls.base / 'deps'
        cls.standalone.mkdir()
        (cls.standalone / 'git').symlink_to(shutil.which('git'))
        cls.ids = set(subprocess.check_output([BINARY, '--native-ids'], text=True).split())

    def compare(self, *words, native_only=False):
        env = {**os.environ, 'NO_COLOR':'1', 'COLUMNS':'80'}
        args = list(map(str,words))
        left = subprocess.run([self.python / args[0], *args[1:]], cwd=self.path, env=env, capture_output=True)
        if native_only:
            env['PATH'] = str(self.standalone)
        right = subprocess.run([self.native / args[0], *args[1:]], cwd=self.path, env=env, capture_output=True)
        self.assertEqual((right.returncode,right.stdout,right.stderr),
                         (left.returncode,left.stdout,left.stderr),args)

    def test_compiled_commands_without_python_on_path(self):
        examples = [('c',),('c','repo'),('c','id','repo'),('c','id','job','watch'),
                    (8,'traceback'),(8,'file size'),(508,502),(508,'repo','-n',2),
                    (8,'nothingfound'),(508,),('c','q','25'),(11,'unicode',1,2),
                    (511,'log',2,4,'-n'),(24,'log','1-3','2-5','5-'),(524,'log','-n',2),
                    (24,'log','3','1'),(20,'crash'),(525,'crash'),(525,'log'),
                    (33,),(534,),(535,),(36,),(37,'main'),(538,),(123,'link'),(624,'link'),
                    (130,os.getpid()),(631,os.getpid())]
        if '3' in self.ids:
            examples += [(503,'data.json','items.0.n','s','items','s'),(3,'data.json','absent','absent','s')]
        if '122' in self.ids:
            examples += [(122,'large'),(622,'log')]
        for args in examples:
            with self.subTest(args=args):
                self.compare(*args,native_only=True)

    def test_fallback_preserves_invocation_and_bytes(self):
        examples = [(11,'invalid',1,1),(24,'log','2-1'),(124,'absent'),
                    (503,'data.json','r'),(503,'data.json','s','--chars','1'),
                    ('c','--json','3','data.json','s'),('c','q','--help'),
                    (502,'--help'),(11,'--help'),(502,'absent'),(124,'--','-name')]
        for args in examples:
            with self.subTest(args=args):
                self.compare(*args)
        # The output-cap artifact path varies by call; verify its actual payload.
        result = subprocess.run([self.native/'11','large','1','1'],cwd=self.path,capture_output=True,text=True,check=True)
        artifact = Path(result.stdout.rstrip().split('Full text: ')[-1])
        self.addCleanup(artifact.unlink)
        self.assertEqual(artifact.read_text(),'x'*8000)

    def test_upgrading_links_only_replaces_our_own_entries(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d) / 'bin'
            for flags in ([], ['--native'], ['--native']):
                subprocess.run([ROOT/'cops.py','link',folder,*flags],check=True,stdout=subprocess.DEVNULL)
            self.assertTrue((folder/'c').samefile(BINARY))
            self.assertTrue((folder/'cops').samefile(BINARY))
            (folder/'cops').unlink()
            (folder/'cops').write_text('independent launcher')
            subprocess.run([ROOT/'cops.py','link',folder,'--native'],check=True,stdout=subprocess.DEVNULL)
            self.assertEqual((folder/'cops').read_text(),'independent launcher')
            self.assertTrue((folder/'24').samefile(BINARY))
            self.assertTrue((folder/'502').samefile(BINARY))
            self.assertTrue((folder/'85').samefile(BINARY))
            self.assertTrue((folder/'585').samefile(BINARY))
            occupied = folder/'8'
            occupied.unlink()
            occupied.write_text('existing')
            result = subprocess.run([ROOT/'cops.py','link',folder,'--native'],capture_output=True)
            self.assertEqual(result.returncode,2)
            self.assertEqual(occupied.read_text(),'existing')
