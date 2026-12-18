"""Size a compact request without printing task or source text."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
BRIEF = (sys.executable, ROOT / 'cops.py', '52')
CHECKED = (sys.executable, ROOT / 'tools/checked_task.py')


@unittest.skipUnless(shutil.which('git'), 'needs Git')
class BriefSummaryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
        self.env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1', PYTHONIOENCODING='ascii')
        self.cmd('git', 'init', '-q')
        self.cmd('git', 'config', 'core.autocrlf', 'false')
        (self.root / 'engine.py').write_bytes('def run():\n    return "π"\n'.encode())
        (self.root / 'café.md').write_bytes(b'guide\n')
        self.cmd('git', 'add', '.')
        self.cmd('git', '-c', 'user.name=Tester', '-c', 'user.email=test@example.org', 'commit', '-qm', 'base')

    def cmd(self, *argv, status=0):
        p = subprocess.run(argv, cwd=self.root, env=self.env, input='Update engine π'.encode(),
                           capture_output=True, timeout=15)
        self.assertEqual(p.returncode, status, (p.stdout, p.stderr))
        return p.stdout

    def test_exact_prompt_size_and_shared_selection_summary(self):
        pins = ('--include', 'café.md', '--excerpt', 'engine.py', 'run')
        full = self.cmd(*BRIEF, '--prompt', '-r', *pins, '-')
        preview = self.cmd(*BRIEF, '--summary', '-r', *pins, '-')
        source_chars = len('run L1-2\ndef run():\n    return "π"')
        rows = f'6 full café.md\n{source_chars} Python definitions engine.py\n'
        tail = f' bytes  {6 + source_chars} source chars  clean\n' + rows
        self.assertEqual(preview, (str(len(full)) + tail).encode())
        checked = self.cmd(*CHECKED, '--proposal', '--related', *pins)
        self.assertEqual(self.cmd(*CHECKED, '--proposal', '--related', '--summary', *pins),
                         (str(len(checked)) + tail).encode())

    def test_compact_preview_keeps_name_only_matches_and_reports_dirty_state(self):
        (self.root / 'engine.py').write_bytes(b'uncommitted')
        full = self.cmd(*BRIEF, '--prompt', '--compact', '-c1', 'engine')
        preview = self.cmd(*BRIEF, '--summary', '-c1', 'engine')
        self.assertEqual(preview, f'{len(full)} bytes  0 source chars  working changes\n0 name engine.py\n'.encode())
        excerpt = self.cmd(*BRIEF, '--summary', '--excerpt', 'engine.py', '1')
        self.assertTrue(excerpt.endswith(b'working changes\n15 selected lines engine.py\n'), excerpt)

    def test_summary_cannot_replace_a_prompt_or_write_a_file(self):
        for args in (('--prompt',), ('-x',), ('--json',), ('--save', 'out'), ('--save-gz', 'out')):
            with self.subTest(args=args):
                self.assertEqual(self.cmd(*BRIEF, '--summary', *args, 'engine', status=2), b'')
        self.assertFalse((self.root / 'out').exists())
