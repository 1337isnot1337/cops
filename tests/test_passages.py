"""Search project paragraphs, agent notes and memory in one invocation."""
from contextlib import chdir, redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import cops


BINARY = Path(__file__).resolve().parents[1] / 'build/cops'


class PassageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(chdir(tmp.name))
        self.enterContext(patch.dict(os.environ, HOME=tmp.name, CODEX_HOME=tmp.name + '/tool',
                                     XDG_STATE_HOME=tmp.name, XDG_CONFIG_HOME=tmp.name + '/.config',
                                     NO_COLOR='1'))
        notes = Path('.config/cops/context')
        notes.mkdir(parents=True)
        (notes / 'systems.md').write_text('related\n\nNote build\nfailed 🌳\n')
        memory = Path('tool/memories')
        memory.mkdir(parents=True)
        (memory / 'MEMORY.md').write_text('Memory build failed\n')
        Path('a').write_bytes(b'Build alone\r\n\r\nfailed\r\n \t\r\nBuild\r\nFAILED\r\n\r\nfailed build')
        Path('b').write_text('build failed\n\nnew BUILD\nfailed again\n')

    def run_cli(self, *args, native=True):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            status = cops.main(args)
        expected = status, out.getvalue(), err.getvalue()
        if BINARY.exists():
            env = dict(os.environ, PATH='') if native else os.environ
            p = subprocess.run([BINARY, *args], capture_output=True, env=env, timeout=15)
            self.assertEqual((p.returncode, p.stdout.decode(), p.stderr.decode()), expected, args)
        return expected

    def test_explicit_files_replace_defaults_and_ranges_feed_windows(self):
        rc, out, _ = self.run_cli('4', '-l', '-fa', '-f', 'b', '-f', 'a', 'build', 'failed')
        self.assertEqual(rc, 0)
        self.assertEqual(out.splitlines()[:2], ['a:5-6,8', 'b:1,3-4'])
        with redirect_stdout(io.StringIO()) as text:
            self.assertEqual(cops.main(['114', *out.splitlines()[:2]]), 0)
        self.assertIn('failed again', text.getvalue())
        self.assertNotIn('alone', text.getvalue())
        rc, page, _ = self.run_cli('504', '-l', '-s1', '-n2', '-fa', '-fb', 'failed build')
        obj = json.loads(page)
        self.assertEqual((obj['searched'], obj['matches_total'], obj['next']), (['a', 'b'], 4, 3))
        self.assertEqual(obj['matches'], [{'file': 'a', 'line': 8, 'last': 8}, {'file': 'b', 'line': 1, 'last': 1}])
        self.assertEqual(self.run_cli('4', '-s2', '-fa', 'build', 'failed')[0], 1)

    def test_default_notes_memory_and_excerpt_offsets(self):
        self.run_cli('context', 'search', 'failed', '--topic', 'systems', '--memory', '--json')
        self.run_cli('4', '--topic=systems', 'build', 'failed', '--chars=4')
        self.assertEqual(self.run_cli('4', 'absent')[0], 1)
        self.run_cli('4', '--dir', '.config/cops/context', 'build', 'failed')
        doc = json.loads(self.run_cli('504', '-m', '-fa', 'build', 'failed')[1])
        self.assertEqual(doc['matches_total'], 3)
        self.assertTrue(doc['searched'][-1].endswith('memories/MEMORY.md'))
        Path('c').write_text('🎼' * 72 + '\n' + '語' * 10 + ' build\nfailed')
        match = json.loads(self.run_cli('504', '-fc', '-c12', 'build')[1])['matches'][0]
        self.assertEqual((match['line'], match['text'], match['truncated']), (2, '語語 build\nfai', True))

    def test_xdg_sorted_hidden_notes_and_memory_page(self):
        os.environ['XDG_CONFIG_HOME'] = './settings//'
        notes = Path('settings/cops/context')
        notes.mkdir(parents=True)
        for name in ('é.md', 'z.md', 'A.md', '.private.md', '.md', 'ignored.MD', 'other.md.bak'):
            (notes / name).write_text('Build\nfailed\n')
        (notes / 'nested.md').mkdir()
        (notes / 'nested.md/child.md').write_text('build failed')
        (notes / 'link.md').symlink_to('A.md')
        (notes / 'broken.md').symlink_to('missing')
        doc = json.loads(self.run_cli('504', '-ml', '-s2', '-n2', 'build failed')[1])
        names = ['.md', '.private.md', 'A.md', 'link.md', 'z.md', 'é.md']
        sources = [str(notes / name) for name in names] + [str(Path.cwd() / 'tool/memories/MEMORY.md')]
        self.assertEqual(doc['searched'], sources)
        self.assertEqual((doc['matches_total'], doc['next']), (7, 4))
        self.run_cli('4', '-lt.private', 'failed')
        self.run_cli('504', '-t', 'é', 'failed')

    def test_home_defaults_relative_dirs_and_memory_deduplication(self):
        del os.environ['XDG_CONFIG_HOME']
        del os.environ['CODEX_HOME']
        Path('tool').rename('.codex')
        self.run_cli('504', '-m', 'build')
        os.environ['XDG_CONFIG_HOME'] = ''
        self.run_cli('4', '-mt=systems', 'build')
        Path('here.md').write_text('Build failed')
        self.assertEqual(json.loads(self.run_cli('504', '--dir=.', 'build')[1])['searched'], ['here.md'])
        os.environ['CODEX_HOME'] = './.codex/'
        for topic in ((), ('-tMEMORY',)):
            doc = json.loads(self.run_cli('504', '--dir', './.codex//memories/.', '-m', *topic, 'build')[1])
            self.assertEqual(doc['searched'], ['.codex/memories/MEMORY.md'])
        self.run_cli('504', '--dir=missing', '-m', 'failed')

    def test_topic_bypasses_discovery_limit_and_fallback_keeps_all_notes(self):
        for i in range(513):
            Path(f'{i:03}.md').write_text('build')
        self.run_cli('4', '--dir=.', '-t512', 'build')
        doc = json.loads(self.run_cli('504', '--dir=.', 'build', native=False)[1])
        self.assertEqual(doc['matches_total'], 513)

    def test_directory_and_topic_errors_defer(self):
        for options in (('--dir', 'missing'), ('--topic=',), ('-t', '../systems'), ('-tmissing', '-m'),
                        ('-fa', '--dir=.'), ('-fa', '-tsystems')):
            with self.subTest(options=options):
                self.assertEqual(self.run_cli('4', *options, 'build', native=False)[0], 2)

    def test_compact_options_and_matches_across_read_boundaries(self):
        for size in (4095, 32767, 65535, 131071):
            with self.subTest(size=size):
                Path('many').write_bytes((('A' * size) + '📖Build\r\nfailed\r\n \t\r\n' +
                                          'ok\n\nBuild failed\n\nbuild\nFAILED').encode())
                doc = json.loads(self.run_cli('504', '-mln3', '-fmany', 'build', 'failed')[1])
                self.assertEqual(doc['matches_total'], 4)
                self.assertEqual([(m['line'], m['last']) for m in doc['matches']],
                                 [(1, 2), (6, 6), (8, 9)])
                self.run_cli('504', '-lfmany', '-s1', '-n1', 'failed')
                self.run_cli('504', '-fmany', '-c20', 'build', 'failed')

    def test_full_save_and_protected_sources(self):
        self.run_cli('4', '-fa', '-l', '-n1', '-s1', 'build failed', '--save', 'results', native=False)
        full = json.loads(Path('results').read_text())
        self.assertEqual([m['text'] for m in full['matches']], ['Build\nFAILED', 'failed build'])
        self.assertNotIn('next', full)
        original = Path('a').read_bytes()
        self.assertEqual(self.run_cli('4', '-fa', 'build', '--save', 'a', native=False)[0], 2)
        self.assertEqual(Path('a').read_bytes(), original)

    @unittest.skipUnless(BINARY.exists() and hasattr(os, 'O_TMPFILE'), 'requires native anonymous files')
    def test_save_all_passages_with_paged_locations_and_late_errors(self):
        try:
            os.close(os.open('.', os.O_TMPFILE | os.O_WRONLY, 0o600))
        except OSError:
            self.skipTest('anonymous files unavailable')
        self.run_cli('504', '-ml', '-n1', 'build', '--save', 'results')
        saved = json.loads(Path('results').read_bytes())
        self.assertEqual([m['text'] for m in saved['matches']], ['Note build\nfailed 🌳', 'Memory build failed'])
        paragraph = 'Build 🪁\nFAILED on "step" ' + 'x' * 200
        Path('notes').write_bytes(((paragraph.replace('\n', '\r\n') + '\r\n\r\n') * 4600).encode())
        result = Path('results')
        args = ('-lfa', '-fnotes', '-s2', '-n1', 'build', 'failed')
        for command in ('4', '504'):
            self.assertEqual(self.run_cli(command, *args, '--save', 'results')[0], 0)
            blob = result.read_bytes()
            doc = json.loads(blob)
            self.assertEqual(doc['matches_total'], 4602)
            self.assertEqual(len(doc['matches']), 4602)
            self.assertEqual(doc['matches'][-1], {'file': 'notes', 'line': 13798, 'text': paragraph})
            self.assertEqual(blob, (json.dumps(doc, ensure_ascii=False, indent=2) + '\n').encode())
            self.assertEqual(result.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.run_cli('504', '-fa', 'absent', '--save', 'results')[0], 1)
        self.assertEqual(json.loads(result.read_bytes())['matches'], [])
        before = Path('a').read_bytes()
        self.assertEqual(self.run_cli('4', '-fnotes', '-fa', 'build', '--save', 'a', native=False)[0], 2)
        self.assertEqual(Path('a').read_bytes(), before)
        result.write_text('old')
        self.assertEqual(self.run_cli('4', '-fnotes', '-fmissing', 'build', '--save', 'results', native=False)[0], 2)
        self.assertEqual(result.read_text(), 'old')

    def test_non_ascii_case_folding_whitespace_and_missing_sources(self):
        Path('c').write_text('Straße\n\u2002\nüßÉ\n\nﬃ\n')
        for term in ('Strasse', 'Üssé', 'ffi'):
            self.assertEqual(self.run_cli('4', '-fc', term, native=False)[0], 0)
        self.assertEqual(self.run_cli('504', '-fc', 'Strasse üssé', native=False)[0], 1)
        self.assertEqual(self.run_cli('4', '-fa', '-fnone', 'failed', native=False)[0], 2)
