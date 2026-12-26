"""Match source lines inside named declarations without executing the source."""
import gzip
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from tests.portable_cli import run_cli

ROOT = Path(__file__).resolve().parents[1]


class FocusGrepTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / 'app.py').write_bytes(
            b"raise RuntimeError('never import')\nclass A:\n    @staticmethod\n"
            b"    def read(n):\n        return n + n\n"
            b"def other(): pass\ndef caller(): return A.read(1)\n")

    def invoke(self, *args, status=0, isolated=False):
        env = dict(os.environ, COPS_SOURCE_CACHE='0')
        if isolated:
            result = subprocess.run([sys.executable, '-S', ROOT / 'cops.py', *args], cwd=self.root,
                                    capture_output=True, text=True, timeout=30, env=env)
        else:
            result = run_cli(self.root, *args, env=env)
            result.stdout = result.stdout.decode().replace('\r\n', '\n')
            result.stderr = result.stderr.decode().replace('\r\n', '\n')
        self.assertEqual(result.returncode, status, result.stderr)
        self.assertNotIn('Traceback', result.stderr)
        if status != 2:
            self.assertEqual(result.stderr, '')
        return result

    def test_names_absolute_lines_and_no_hits(self):
        result = self.invoke('29', '-e', r'(?i)@static|\bRETURN\b', 'A.read,other', 'app.py', isolated=True)
        self.assertEqual(result.stdout, '3-5 A.read\n3:    @staticmethod\n5:        return n + n\n6 other\n')
        self.assertEqual(self.invoke('29', '--grep', 'absent', 'read', 'app.py').stdout, '3-5 A.read\n')
        result = self.invoke('29', '-e', 'n', 'read,unknown', 'app.py', status=1)
        self.assertEqual(result.stdout, '3-5 A.read\n4:    def read(n):\n5:        return n + n\nmissing: unknown\n')

    @unittest.skipUnless((ROOT / 'build/grammars/tree_sitter_c').is_dir(), 'needs C grammar')
    def test_crlf_matches_at_end_of_line_and_keeps_clean_context(self):
        (self.root / 'test.c').write_bytes(b'int pick(void) {\r\n    return 42;\r\n}\r\n')
        args = ['-e', '42;$', 'pick', 'test.c']
        result = json.loads(self.invoke('529', *args).stdout)
        self.assertEqual(result['definitions'][0]['matches'], [dict(line=2, text='    return 42;')])
        self.assertEqual(self.invoke('29', '-l', *args).stdout, '1-3 pick:2\n')
        page = json.loads(self.invoke('529', '-C1', *args).stdout)
        self.assertNotIn('\\r', json.dumps(page))

    def test_locations_keep_each_definition_even_without_hits(self):
        args = ['-le', 'return|static', 'A.read,other', 'app.py']
        self.assertEqual(self.invoke('29', *args).stdout, '3-5 A.read:3,5\n6 other:\n')
        page = json.loads(self.invoke('529', *args).stdout)
        self.assertEqual([d['lines'] for d in page['definitions']], [[3, 5], []])
        self.assertNotIn('matches', page['definitions'][0])
        self.assertEqual(page['references'], [])

    def test_context_stays_in_definition_and_merges_overlapping_windows(self):
        args = ['-C1', '-e', 'static|return', 'read,other', 'app.py']
        self.assertEqual(self.invoke('29', *args).stdout,
                         '3-5 A.read\n@@3-5:3,5\n    @staticmethod\n    def read(n):\n'
                         '        return n + n\n6 other\n')
        result = json.loads(self.invoke('529', *args).stdout)
        block, = result['definitions'][0]['blocks']
        self.assertEqual((block['first'], block['last'], block['matches']), (3, 5, [3, 5]))
        self.assertEqual(result['definitions'][1]['blocks'], [])
        self.assertEqual(result['references'], [])
        for flags in (['-lC1'], ['-lC1', '-e', 'return'], ['-C-1', '-e', 'return']):
            self.invoke('29', *flags, 'read', 'app.py', status=2)

    def test_separated_context_blocks(self):
        (self.root / 'long.py').write_text('def run():\n    first()\n' + '    step()\n' * 4 + '    last()\n')
        self.assertEqual(self.invoke('29', '-C1', '-e', 'first|last', 'run', 'long.py').stdout,
                         '1-7 run\n@@1-3:2\ndef run():\n    first()\n    step()\n'
                         '@@6-7:7\n    step()\n    last()\n')

    def test_page_and_save_keep_matching_lines_only(self):
        result = self.invoke('529', '-n1', '-e', 'return', 'read,other', 'app.py', '--save-gz', 'all.gz')
        page = json.loads(result.stdout)
        self.assertEqual(page['more_definitions'], 1)
        self.assertEqual(page['definitions'], [dict(path='app.py', name='A.read', start=3, end=5,
                                                   matches=[dict(line=5, text='        return n + n')])])
        saved = json.loads(gzip.decompress((self.root / 'all.gz').read_bytes()))
        self.assertEqual(saved['definitions'][1]['matches'], [])
        self.assertEqual(saved['references'], [])
        self.assertEqual(saved, json.loads(self.invoke('29', '--json', '-e', 'return', 'read,other', 'app.py').stdout))
        self.assertIn('overwrite', self.invoke('29', '-e', 'n', 'read', 'app.py', '--save', 'app.py', status=2).stderr)

    def test_partial_parse_and_invalid_patterns(self):
        (self.root / 'broken.py').write_bytes(b'def (')
        result = self.invoke('529', '-e', 'return', 'read', 'app.py', 'broken.py', status=2)
        data = json.loads(result.stdout)
        self.assertTrue(data['partial'])
        self.assertIn('broken.py', data['errors'][0])
        self.assertEqual(data['definitions'][0]['matches'][0]['line'], 5)
        for pattern in ('[', 'x{50000000000}'):
            error = self.invoke('29', '-e', pattern, 'read', 'app.py', '--save', 'unused', status=2)
            self.assertIn('--grep', error.stderr)
            self.assertFalse((self.root / 'unused').exists())
        for option in ('-a', '-r0', '-s', '-c', '-d'):
            self.invoke('29', '-e', 'return', option, 'read', 'app.py', status=2)

    @unittest.skipUnless(shutil.which('git'), 'needs Git')
    def test_index_and_working_copy(self):
        subprocess.run(['git', 'init', '-q'], cwd=self.root, check=True)
        subprocess.run(['git', 'add', 'app.py'], cwd=self.root, check=True)
        (self.root / 'app.py').write_bytes(b'class A:\n    def read(): return 3\n')
        result = self.invoke('29', '-Ge', 'return', 'A.read', ':app.py', 'app.py')
        self.assertEqual(result.stdout, ':app.py\n3-5 A.read\n5:        return n + n\n'
                         'app.py\n2 A.read\n2:    def read(): return 3\n')
