"""Each literal gets an independent count and sample, even when ranges overlap."""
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


class HitsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.payload = b'red red\r\nred green\nredder\nblue green'
        (self.root / 'a').write_bytes(self.payload)
        (self.root / 'b').write_bytes(b'green\nblue\nred\n')

    def invoke(self, *args, status=0, data=b'', batch=False, env=None):
        if batch or env is not None:
            script = ROOT / ('tools/read_batch.py' if batch else 'cops.py')
            run = subprocess.run([sys.executable, '-S', script, *args], cwd=self.root, input=data,
                                 capture_output=True, timeout=20, env=env)
        else:
            run = run_cli(self.root, *args, data=data)
        self.assertEqual(run.returncode, status, (run.stdout, run.stderr))
        self.assertNotIn(b'Traceback', run.stderr)
        if status != 2:
            self.assertEqual(run.stderr, b'')
        return run.stdout.decode().replace('\r\n', '\n')

    def test_late_terms_overlap_and_missing(self):
        self.assertEqual(self.invoke('54', 'red,blue,green,none,red', 'a'),
                         'red=3 blue=1 green=2 none=0\n1:red red\n2:red green\n4:blue green\n')
        self.assertEqual(self.invoke('54', '-bL', 'red,blue,green', 'a'), '3 1 2\na:1-2,4\n')
        self.assertEqual(self.invoke('54', 'red,redder,re,green,blue', 'a', '-n2'),
                         'red=3 redder=1 re=4 green=2 blue=1\n1:red red\n2:red green\n3:redder\n4:blue green\n')
        self.assertEqual(self.invoke('54', 'none,missing', 'a', status=1), 'none=0 missing=0\n')
        self.assertEqual(self.invoke('54', '-n0', 'red,none', 'a', 'b'), 'red=4 none=0\n')

    def test_same_file_under_different_spellings(self):
        result = json.loads(self.invoke('554', 'red', './a', 'a', str(self.root / 'a'),
                                        str(self.root.resolve() / 'a')))
        self.assertEqual(result['counts'], {'red': 3})
        self.assertEqual(result['matches'], [{'path': './a', 'line': 1, 'text': 'red red'}])

    @unittest.skipIf(os.name == 'nt', 'directory symlink privileges vary')
    def test_absolute_alias_of_working_directory(self):
        (self.root / 'alias').symlink_to('.', target_is_directory=True)
        self.assertEqual(self.invoke('54', '-n0', 'red', 'a', str(self.root / 'alias/a')), 'red=3\n')

    def test_bare_counts_follow_input_order_without_repeating_examples(self):
        self.assertEqual(self.invoke('54', '-b', 'red,none,red,green', 'a'), '3 0 3 2\n1:red red\n2:red green\n')
        self.assertEqual(self.invoke('54', '-bn0', 'red,blue', 'a', 'b'), '4 2\n')
        self.assertEqual(self.invoke('54', '--bare', 'missing', 'a', status=1), '0\n')
        self.assertEqual(self.invoke('554', '-b', 'red,red,green', 'a'), self.invoke('554', 'red,green', 'a'))

    def test_last_across_files_and_grouped_locations(self):
        self.assertEqual(self.invoke('hits', '-t', 'red,blue,green', 'a', 'b'),
                         'red=4 blue=2 green=3\nb\n1:green\n2:blue\n3:red\n')
        self.assertEqual(self.invoke('54', '-tln2', 'red,green', 'a', 'b'),
                         'red=4 green=3\na:3,4\nb:1,3\n')

    def test_gzip_stdin_unicode_and_literals(self):
        lines = 'Straße\nSTRASSE\nx.y\n[ok]\nxyz\n'.encode()
        (self.root / 'z.gz').write_bytes(gzip.compress(lines))
        env = dict(os.environ, PATH='')
        expected = 'strasse=2 x.y=1 [ok]=1\n1:Straße\n3:x.y\n4:[ok]\n'
        for name in ('z.gz', '-'):
            self.assertEqual(self.invoke('54', '-i', 'strasse,x.y,[ok]', name, data=lines, env=env), expected)
        self.assertEqual(self.invoke('54', '--', '-x', '-', data=b'--x'), '-x=1\n1:--x\n')

    def test_only_examples_in_json_and_full_save(self):
        sample = json.loads(self.invoke('554', 'red,green', 'a', '--save-gz', 'r.gz'))
        self.assertEqual(sample['counts'], {'red': 3, 'green': 2})
        self.assertEqual(sample['matches'], [{'path': 'a', 'line': 1, 'text': 'red red'},
                                              {'path': 'a', 'line': 2, 'text': 'red green'}])
        saved = json.loads(gzip.decompress((self.root / 'r.gz').read_bytes()))
        self.assertEqual([m['line'] for m in saved['matches']], [1, 2, 3, 4])
        self.assertEqual(saved['counts'], sample['counts'])
        self.assertEqual(json.loads(self.invoke('554', '-n0', 'green', 'a'))['matches'], [])

    def test_validation_and_failure_never_overwrite_sources(self):
        for args in (('red,,green', 'a'), ('red,', 'a'), ('red', 'a', '-'), ('red', 'a', 'missing'),
                     ('red', 'a', '--save', 'a'), ('red', 'a', '--save-gz', 'a'), ('-n-1', 'red', 'a')):
            self.invoke('54', *args, status=2)
        self.assertEqual((self.root / 'a').read_bytes(), self.payload)
        (self.root / 'bad.gz').write_bytes(b'broken')
        self.invoke('54', 'red', 'bad.gz', status=2)

    def test_redirected_input_survives_save(self):
        for flag in ('--save', '--save-gz'):
            with (self.root / 'a').open('rb') as stream:
                run = subprocess.run([sys.executable, '-S', ROOT / 'cops.py', '54', 'none', '-', flag, 'a'],
                                     cwd=self.root, stdin=stream, capture_output=True, timeout=20)
            self.assertEqual((run.returncode, run.stdout), (2, b''))
            self.assertIn(b'overwrite', run.stderr)
            self.assertEqual((self.root / 'a').read_bytes(), self.payload)

    def test_long_location_lines_split_in_escaped_or_folded_text(self):
        data = (b'x' * (131072 - 1) + 'ßred'.encode() + b'x' * 65531 + b'red' * 80000
                + b'\nblue\n' + b'X' * (3 * 65536) + b'red')
        (self.root / 'one.gz').write_bytes(gzip.compress(data))
        out = json.loads(self.invoke('554', '-ilt', 'xssred,red,blue,XX', 'one.gz', '--save', 'locs'))
        self.assertEqual(out['counts'], {'xssred': 1, 'red': 2, 'blue': 1, 'XX': 2})
        self.assertEqual(out['locations'], [{'path': 'one.gz', 'lines': [1, 2, 3]}])
        self.assertEqual(json.loads((self.root / 'locs').read_bytes())['locations'], out['locations'])
        self.assertEqual(self.invoke('54', '-n0', 'red,blue', '-', data=data), 'red=2 blue=1\n')

    def test_large_stream_and_saved_locations(self):
        # Finish a term split across the first block. The final line has no LF.
        first = b'x\n' * 32767
        body = first + b'alpha\r\nbeta alpha\n' + b'beta\n' * 21000 + b'omega alpha'
        (self.root / 'log').write_bytes(body)
        (self.root / 'other').write_bytes(b'alpha\n')
        result = json.loads(self.invoke('554', '-lt', 'alpha,beta,omega', 'log', 'other', '--save', 'saved'))
        self.assertEqual(result['counts'], {'alpha': 4, 'beta': 21001, 'omega': 1})
        self.assertEqual(result['locations'], [{'path': 'log', 'lines': [53769, 53770]},
                                               {'path': 'other', 'lines': [1]}])
        complete = json.loads((self.root / 'saved').read_bytes())
        self.assertEqual(complete['locations'], [{'path': 'log', 'lines': list(range(32768, 53771))},
                                                 {'path': 'other', 'lines': [1]}])
        result = json.loads(self.invoke('554', '-Lt', 'alpha,beta,omega', 'log', 'other', '--save', 'saved'))
        self.assertEqual(result['locations'], [{'path': 'log', 'ranges': [[53769, 53770]]},
                                               {'path': 'other', 'ranges': [[1, 1]]}])
        self.assertEqual(json.loads((self.root / 'saved').read_bytes())['locations'],
                         [{'path': 'log', 'ranges': [[32768, 53770]]}, {'path': 'other', 'ranges': [[1, 1]]}])
        self.invoke('54', '-l', 'absent', 'log', '--save', 'saved', status=1)
        self.assertEqual(json.loads((self.root / 'saved').read_bytes()),
                         {'counts': {'absent': 0}, 'locations': []})

    def test_window_keeps_each_literal_merges_overlap_and_saves_full_rows(self):
        data = '0123red456789blue-x-green---red\nStraße plus square\nmissing'
        (self.root / 'wide').write_bytes(data.encode())
        out = self.invoke('54', '-bW2', 'red,blue,x,green', 'wide', '--save', 'all')
        self.assertEqual(out.splitlines()[:2], ['1 1 1 1', '1:…23red45…89blue-x-green--…'])
        self.assertEqual(json.loads((self.root / 'all').read_bytes())['matches'][0]['text'],
                         data.splitlines()[0])
        out = json.loads(self.invoke('554', '-iW1', 'strasse,square', 'wide'))
        self.assertEqual(out['matches'][0]['text'], 'Straße … square')
        self.invoke('54', '-lW2', 'red', 'wide', status=2)
        self.invoke('54', '-W0', 'red', 'wide', status=2)

    def test_window_spans_block_boundaries_and_final_unterminated_line(self):
        text = 'x' * (131072 - 1) + 'ßRED' + 'y' * 220000 + 'blue' + 'z' * 400000 + 'green'
        (self.root / 'wide.gz').write_bytes(gzip.compress(text.encode()))
        out = self.invoke('54', '-iW2', 'ssred,blue,green', 'wide.gz')
        self.assertEqual(out, 'ssred=1 blue=1 green=1\n1:…xxßREDyy…yybluezz…zzgreen\n')
        saved = self.invoke('54', '-iW2', 'ssred,blue,green', 'wide.gz', '--save', 'all')
        self.assertTrue(saved.startswith(out))
        self.assertEqual(json.loads((self.root / 'all').read_bytes())['matches'][0]['text'], text)

    def test_late_error_preserves_save_target(self):
        (self.root / 'dest').write_bytes(b'existing')
        (self.root / 'bad.gz').write_bytes(gzip.compress(b'red\n' * 20000)[:-4])
        self.invoke('54', '-n0', 'red', 'a', 'bad.gz', '--save', 'dest', status=2)
        self.assertEqual((self.root / 'dest').read_bytes(), b'existing')
        self.assertFalse(list(self.root.glob('.dest.*')))

    def test_batch_does_not_consume_stdin(self):
        self.assertEqual(self.invoke('54', '-n0', 'red', 'a', '::', '54', '-n0', 'green', 'b', batch=True),
                         'red=3\ngreen=1\n')
        self.invoke('54', 'x', '-', data=b'x', status=2, batch=True)

    @unittest.skipUnless(shutil.which('rg'), 'directory search needs ripgrep')
    def test_explicit_and_discovered_inputs_overlap(self):
        (self.root / 'z.gz').write_bytes(gzip.compress(b'red\n'))
        for args in (('a', '.'), ('.', './a'), ('.', str(self.root.resolve() / 'a'))):
            self.assertEqual(self.invoke('54', '-n0', 'red', *args), 'red=4\n')
        self.assertEqual(self.invoke('54', '-n0', 'red', '.', 'z.gz'), 'red=5\n')

    @unittest.skipUnless(shutil.which('rg'), 'directory search needs ripgrep')
    def test_directory_ignores_binary_and_orders_files(self):
        (self.root / '.ignored').write_bytes(b'red')
        (self.root / 'binary').write_bytes(b'x' * 40960 + b'red\x00\n')
        (self.root / '.ignore').write_text('b\n')
        found = json.loads(self.invoke('554', 'red,green'))
        self.assertEqual(found['counts'], {'red': 3, 'green': 2})
        self.assertEqual([Path(row['path']).name for row in found['matches']], ['a', 'a'])
        self.assertEqual(self.invoke('54', '-n0', '--hidden', 'red', '.'), 'red=4\n')
        self.assertEqual(self.invoke('54', '-n0', '-g', 'b', 'green', '.'), 'green=1\n')
        self.invoke('54', 'red', '.', '--save', 'a', status=2)
        self.assertEqual((self.root / 'a').read_bytes(), self.payload)
