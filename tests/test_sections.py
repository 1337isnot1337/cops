import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import cops

ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / 'build/cops'


@unittest.skipUnless((ROOT / 'build/grammars/markdown_it').is_dir() or importlib.util.find_spec('markdown_it'),
                     'make parsers for Markdown')
class SectionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(contextlib.chdir(tmp.name))
        self.source = ('Project\n=======\n## Build\nA\n### Local\nB\n'
                       '~~~sh\n# not a heading\n~~~\n> ## quote\n'
                       '## Build more\nC\n## Notes\nD')
        Path('guide.md').write_bytes(self.source.replace('\n', '\r\n').encode())

    def invoke(self, *args, status=0):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(cops.main(list(args)), status, err.getvalue())
        return out.getvalue()

    def test_outline_ignores_code_and_quotes_and_reads_setext(self):
        self.assertEqual(self.invoke('113', 'guide.md'),
                         '1-14 # Project\n3-10 ## Build\n5-10 ### Local\n11-12 ## Build more\n13-14 ## Notes\n')
        self.assertEqual(self.invoke('113', '-t', 'guide.md'),
                         'Project\n  Build\n    Local\n  Build more\n  Notes\n')
        self.assertEqual(self.invoke('text', 'section', 'guide.md', 'NOTES'), '@@13-14\n## Notes\nD\n')

    def test_exact_wins_over_substrings_and_nested_body_is_not_repeated(self):
        result = json.loads(self.invoke('613', 'guide.md', 'notes', 'local', 'BUILD', 'build'))
        self.assertEqual([s['first'] for s in result['sections']], [3, 13])
        self.assertEqual(result['sections'][0]['source'], '\n'.join(self.source.splitlines()[2:10]))
        positions = self.invoke('113', '-l', 'guide.md', 'local', 'BUILD', 'missing', status=1)
        self.assertEqual(positions, '3-10 ## Build\n5-10 ### Local\nmissing: missing\n')
        result = json.loads(self.invoke('613', 'guide.md', 'uild', 'missing', status=1))
        self.assertEqual(result['missing'], ['missing'])
        self.assertEqual([s['first'] for s in result['sections']], [3, 11])

    def test_duplicate_titles_save_and_reject_input_overwrite(self):
        Path('file').write_text('# One\n# One\n')
        self.invoke('113', 'file', 'One', '--save', 'report')
        self.assertEqual(len(json.loads(Path('report').read_text())['sections']), 2)
        self.invoke('113', 'file', '--save', 'file', status=2)
        self.assertEqual(Path('file').read_text(), '# One\n# One\n')
        self.invoke('113', 'file', ' ', status=2)

    @unittest.skipUnless(shutil.which('git'), 'requires Git')
    def test_staged_section_stays_distinct_from_working_copy(self):
        subprocess.run(['git', 'init', '-q'], check=True)
        Path('tree.md').write_bytes(b'Guide\r\n=====\r\nLocal\r\n---\r\nbody\r\n')
        Path('nul.md').write_bytes(b'# Snapshot\nbefore\0after\n')
        subprocess.run(['git', 'add', 'guide.md', 'tree.md', 'nul.md'], check=True)
        Path('guide.md').write_text('# Local\nWork in progress\n')
        saved = Path('result.json')
        saved.write_text('previous')
        self.assertEqual(self.invoke('113', '-G', ':absent.md', '--save', str(saved), status=2), '')
        self.assertEqual(saved.read_text(), 'previous')
        data = json.loads(self.invoke('613', '-G', ':guide.md', 'Local'))
        self.assertEqual(data['file'], ':guide.md')
        self.assertEqual(data['sections'][0]['source'], '\n'.join(self.source.splitlines()[4:10]))
        self.assertEqual(self.invoke('113', '-Gt', 'guide.md'), 'Local\n')
        if BINARY.is_file() and os.name == 'posix':
            ids = subprocess.check_output([BINARY, '--native-ids']).split()
            if b'113' in ids and b'114' in ids:
                Path('git').symlink_to(shutil.which('git'))
                env = dict(os.environ, PATH=str(Path.cwd()))
                args = ['613', '-Gt', ':tree.md']
                self.assertEqual(subprocess.check_output([BINARY, *args], env=env), self.invoke(*args).encode())
                trace = Path.cwd() / 'trace'
                env = dict(os.environ, GIT_TRACE=str(trace))
                for args in [['113', '-Gt', ':guide.md'], ['613', '-G', ':nul.md', 'Snapshot']]:
                    trace.write_text('')
                    self.assertEqual(subprocess.check_output([BINARY, *args], env=env), self.invoke(*args).encode())
                    self.assertEqual(trace.read_text().count('cat-file'), 1)

    @unittest.skipUnless(BINARY.is_file(), 'requires built CLI')
    def test_native_scoped_markdown_with_fences_and_unicode(self):
        if '113' not in subprocess.check_output([BINARY, '--native-ids'], text=True).split():
            self.skipTest('requires md4c and utf8proc')

        def compare(*args, status=0):
            expected = self.invoke(*args, status=status)
            p = subprocess.run([BINARY, *args], env={**os.environ, 'PATH': ''}, capture_output=True)
            self.assertEqual((p.returncode, p.stdout, p.stderr), (status, expected.encode(), b''), args)

        body = ('Project\n  Title ###\n=====\n## Straße ##\nBuild\n### Local\n~~~md\n## Example\n~~~\n'
                '> # Quote\n\n<!--\n# Comment\n-->\n\nBuild  \n  more\n  ---\n\n## Build\nOne\n## Build\nTwo\n')
        for data in [body, '\ufeff' + body.rstrip('\n').replace('\n', '\r\n')]:
            Path('file').write_bytes(data.encode())
            for query in [['file'], ['file', 'build'], ['file', 'STRASSE'], ['file', 'uil', 'Build'],
                          ['file', 'local', 'straße', 'Local'], ['--locations', 'file', 'local', 'straße', 'Local']]:
                for code in ['113', '613']:
                    compare(code, *query)
        compare('113', '--tree', 'file', 'local', 'Straße')
        compare('613', '-t', 'file', 'Build')
        compare('113', 'file', 'absent', 'Build', 'absent', 'Other', status=1)
        compare('613', '-l', 'file', 'missing', status=1)

    @unittest.skipUnless(BINARY.is_file(), 'requires built CLI')
    def test_fallback_for_nontrivial_heading_whitespace(self):
        Path('guide.md').write_text('My\u00a0\n' + self.source)
        for args in [['613', 'guide.md'], ['113', 'guide.md', 'Build']]:
            self.assertEqual(subprocess.check_output([BINARY, *args], text=True), self.invoke(*args))

    @unittest.skipUnless(BINARY.is_file(), 'requires built CLI')
    def test_interrupted_paragraphs_match_the_full_parser(self):
        # MD4C alone reads each of these differently.
        for text in ['[ref]: /url\n\tCode\n---\n', 'Guide\n    <!--\n===\n', 'Guide\n1.\t\n   Build\n==\n',
                     '# Top\n\nGuide\n\t<!-- run -->\nBuild\n---\n']:
            Path('guide.md').write_text(text)
            with self.subTest(text=text):
                p = subprocess.run([BINARY, '613', '-l', 'guide.md'], capture_output=True, text=True)
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    code = cops.main(['613', '-l', 'guide.md'])
                self.assertEqual((p.returncode, p.stdout), (code, out.getvalue()))
