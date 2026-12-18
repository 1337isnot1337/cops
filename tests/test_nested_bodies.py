"""A nested declaration can refer only to a complete body shown on this page."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
import cops_source


NATIVE = ROOT / 'build/cops'
BOX = ('class Box:\n'
       '    def run(self):\n'
       '        def parse():\n'
       '            return "hit"\n'
       '        return parse()\n'
       '    def stop(self):\n'
       '        return "hit"\n')
CALL = 'def use(x):\n    return x.run()\n'
PATTERN = 'Box|run|parse|stop|hit'


class NestedBodies(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        (self.base / 'app.py').write_text(BOX + CALL)
        self.env = dict(os.environ, XDG_RUNTIME_DIR=tmp.name, XDG_STATE_HOME=tmp.name,
                        COPS_SOURCE_CACHE='1', NO_COLOR='1')

    def cli(self, *args):
        def output(*cmd):
            return subprocess.check_output([*cmd, *args], cwd=self.base, env=self.env, text=True)

        expected = output(sys.executable, ROOT / 'cops.py')
        if NATIVE.is_file():
            self.assertEqual(output(NATIVE), expected)
        return expected

    @unittest.skipUnless(shutil.which('rg'), 'ripgrep required')
    def test_search_preserves_hits_and_page_boundaries(self):
        self.assertEqual(self.cli('10', '-S', PATTERN, 'app.py'),
                         '@@1-7:1 Box\n' + BOX + '@@2-5:2,5 Box.run [above]\n'
                         '@@3-4:3,4 Box.run.parse [above]\n@@6-7:6,7 Box.stop [above]\n'
                         '@@8-9:9 use\n' + CALL)
        self.assertEqual(self.cli('10', '-Sl', PATTERN, 'app.py'),
                         '1-7:1 Box\n2-5:2,5 Box.run\n3-4:3,4 Box.run.parse\n'
                         '6-7:6,7 Box.stop\n8-9:9 use\n')
        page = self.cli('10', '-S', '-s1', '-n3', PATTERN, 'app.py')
        self.assertEqual(page, '8 matches\n@@2-5:2 Box.run\n' + ''.join(BOX.splitlines(True)[1:5])
                         + '@@3-4:3,4 Box.run.parse [above]\n+ -s 4\n')
        blocks = json.loads(self.cli('510', '-S', PATTERN, 'app.py'))['blocks']
        self.assertEqual(blocks[2]['lines'], BOX.splitlines()[2:4])
        self.assertEqual(blocks[2]['matches'], [3, 4])
        self.cli('10', '-Sc', '-n1', PATTERN, 'app.py', '--save', 'all.json')
        self.assertEqual(json.loads((self.base / 'all.json').read_text())['blocks'], blocks)

    def test_windows_and_focus_preserve_full_saved_sources(self):
        self.assertEqual(self.cli('114', '-s', 'app.py:4,2,7,1'),
                         '@@1-7 Box\n' + BOX + '@@2-5 Box.run [above]\n'
                         '@@3-4 Box.run.parse [above]\n@@6-7 Box.stop [above]\n')
        names = 'Box,run,parse,stop'
        self.assertEqual(self.cli('29', names, 'app.py'),
                         '1-7\n' + BOX + '2-5 Box.run [above]\n3-4 Box.run.parse [above]\n'
                         '6-7 Box.stop [above]\nrefs\n9 use: return x.run()\n')
        self.assertEqual(self.cli('27', 'Box', 'app.py'), '1-7\n' + BOX)
        self.cli('29', names, 'app.py', '--save', 'saved.json')
        saved = json.loads((self.base / 'saved.json').read_text())
        self.assertEqual(saved, json.loads(self.cli('529', names, 'app.py')))
        self.assertEqual(saved['definitions'][1]['source'], '\n'.join(BOX.splitlines()[1:5]))

    def test_different_paths_text_and_overlaps_keep_the_body(self):
        outer = dict(path='app.py', first=1, last=3, name='Box', lines=['a', 'b', 'c'])
        for path, first, lines in [('HEAD:app.py', 2, ['b']), ('app.py', 2, ['changed']),
                                   ('app.py', 1, ['a', 'b', 'c']), ('app.py', 3, ['c', 'd'])]:
            with self.subTest(path=path, lines=lines):
                inner = dict(path=path, first=first, last=first + len(lines) - 1,
                             name='Box.run', lines=lines)
                output = list(cops_source.render_scopes([outer, inner], False))
                self.assertEqual(output[-len(lines):], lines)


if __name__ == '__main__':
    unittest.main()
