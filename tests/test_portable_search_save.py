"""Counted matches save all rows while displaying only the requested page."""
from contextlib import redirect_stderr, redirect_stdout
import gzip
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tests.portable_cli import run_cli

CLI = Path(__file__).resolve().parents[1] / 'cops.py'


class SearchSaveTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.log = self.root / 'input 日.log'
        self.saved = self.root / 'result'
        self.saved.write_bytes(b'previous')
        self.log.write_bytes(b'WARN one\nother\nWARN two\n')

    def cli(self, *args, status=0, isolated=False):
        if isolated:
            p = subprocess.run([sys.executable, '-S', CLI, *args], cwd=self.root,
                               capture_output=True, timeout=20)
        else:
            p = run_cli(self.root, *args)
        self.assertEqual(p.returncode, status, (args, p.stdout[:300], p.stderr))
        return p

    @staticmethod
    def document(value):
        return (json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode('utf-8', 'backslashreplace')

    @unittest.skipUnless(shutil.which('rg'), 'requires ripgrep')
    def test_counted_plain_and_compressed_bytes(self):
        other = self.root / 'z.log'
        line = 'WARN "retry"\t\\ ☃\r'
        other.write_bytes((line + '\nWARN WARN\n').encode() + b'WARN' + b'x' * 70000)
        rows = [dict(path=self.log.name, line=1, text='WARN one'),
                dict(path=self.log.name, line=3, text='WARN two'),
                dict(path=other.name, line=1, text=line),
                dict(path=other.name, line=2, text='WARN WARN'),
                dict(path=other.name, line=3, text='WARN' + 'x' * 70000)]
        for flag in ('--save', '--save-gz'):
            for options, pattern, shown, status in [
                (['-cn1', '-s1'], '^WARN', rows[1:2], 0),
                (['-tcn1', '-s1'], '^WARN', rows[-2:-1], 0),
                (['-tn1', '-s8'], 'WARN', [], 1),
                (['-Fn0'], 'WARN', [], 0),
                (['-s8'], 'WARN', [], 1),
                (['-Fc'], '^WARN', [], 1),
            ]:
                with self.subTest(flag=flag, options=options):
                    result = self.cli('510', *options, pattern, self.log.name, other.name,
                                      flag, self.saved, status=status)
                    page = json.loads(result.stdout)
                    self.assertEqual(page['matches'], shown)
                    self.assertEqual(Path(page['saved_to']), self.saved)
                    self.assertEqual(page.get('next'), 2 if shown else None)
                    expected = [] if options == ['-Fc'] else rows
                    data = self.saved.read_bytes()
                    if flag == '--save-gz':
                        data = gzip.decompress(data)
                    self.assertEqual(data, self.document(dict(matches=expected, total=len(expected))))

    @unittest.skipUnless(shutil.which('rg'), 'requires ripgrep')
    def test_counted_tail_crosses_repeated_input(self):
        result = self.cli('510', '-tcn1', '-s2', 'WARN', self.log.name, self.log.name, '--save', self.saved)
        page = json.loads(result.stdout)
        rows = json.loads(self.saved.read_bytes())['matches']
        self.assertEqual([r['line'] for r in rows], [1, 3, 1, 3])
        self.assertEqual(page['matches'], rows[1:2])

    @unittest.skipUnless(shutil.which('rg'), 'requires ripgrep')
    def test_errors_and_input_alias_leave_no_temporary_files(self):
        for flag in ('--save', '--save-gz'):
            hidden = self.root / 'other.log'
            hidden.write_bytes(b'no match')
            alias = '.' + os.sep + hidden.name
            p = self.cli('10', '-cn1', 'WARN', self.log.name, hidden.name, flag, alias, status=2)
            self.assertIn(b'overwrite', p.stderr)
            self.assertEqual(hidden.read_bytes(), b'no match')
            self.assertFalse(self.cli('10', '-c', '(', self.log.name, flag, self.saved, status=2).stdout)
            self.assertEqual(self.saved.read_bytes(), b'previous')
            self.assertEqual(set(self.root.iterdir()), {self.log, hidden, self.saved})

    def test_saved_records_require_complete_json(self):
        self.enterContext(patch.object(sys, 'path', [str(CLI.parent), str(CLI.parent / 'src'), *sys.path]))
        from cops_reads import saved_matches
        record = (b'{"type":"match","data":{"path":{"text":"warn.log"},"lines":{"text":"WARN\\n"},'
                  b'"line_number":1,"absolute_offset":0,"submatches":[{"match":{"text":"WARN"},'
                  b'"start":0,"end":4}]}}\n')
        reordered = json.dumps(json.loads(record), sort_keys=True).encode()
        binary = record.replace(b'"text":"WARN\\n"', b'"bytes":"V0FSTiEK"')
        self.assertEqual(list(saved_matches([record, reordered, binary])),
                         [('warn.log', 1, 'WARN'), ('warn.log', 1, 'WARN'),
                          ('warn.log', 1, 'WARN!')])
        for invalid in (record + b'junk', record.replace(b'"end":4', b'"end":04'),
                        record.replace(b'WARN\\n', b'WARN\t\\n')):
            with self.assertRaises(json.JSONDecodeError):
                list(saved_matches([invalid]))

    def test_non_utf8_log_bytes_have_the_same_offsets_on_windows(self):
        self.enterContext(patch.object(sys, 'path', [str(CLI.parent), str(CLI.parent / 'src'), *sys.path]))
        from cops_reads import match_window, saved_matches
        record = (b'{"type":"match","data":{"path":{"text":"warn.log"},"lines":{"bytes":"YZJaV0FSTg0K"},'
                  b'"line_number":1}}\n')
        # Windows decodes paths with surrogatepass. It cannot decode a bare 0x92.
        with patch.object(os, 'fsdecode', lambda b: b.decode('utf-8', 'surrogatepass')), \
             patch.object(os, 'fsencode', lambda s: s.encode('utf-8', 'surrogatepass')):
            [(path, number, line)] = saved_matches([record])
            self.assertEqual((path, number, line), ('warn.log', 1, 'a\udc92ZWARN\r'))
            self.assertEqual(match_window(line, 3, 1), '…ZW…')

    @unittest.skipUnless(shutil.which('rg'), 'requires ripgrep')
    def test_non_utf8_bytes_survive_json_search_and_save(self):
        self.log.write_bytes(b'WARN won\x92t run\r\n')
        expected = 'WARN won\udc92t run\r'
        for options in [[], ['-cn1', '--save', self.saved]]:
            data = json.loads(self.cli('510', *options, 'WARN', self.log.name, isolated=True).stdout)
            self.assertEqual(data['matches'][0]['text'], expected)
            if options:
                self.assertEqual(json.loads(self.saved.read_bytes())['matches'][0]['text'], expected)

    def test_late_diagnostic_is_saved_with_all_matches_in_one_pass(self):
        self.enterContext(patch.object(sys, 'path', [str(CLI.parent), str(CLI.parent / 'src'), *sys.path]))
        import cops
        data = {'path': {'text': str(self.log)}, 'lines': {'text': 'WARN\n'}, 'line_number': 1}
        record = json.dumps(dict(type='match', data=data)).encode() + b'\n'
        program = f'import sys; sys.stdout.buffer.write({record!r}); sys.stderr.write("late error"); sys.exit(2)'
        launch = subprocess.Popen

        def fake_rg(command, **kwargs):
            self.assertEqual(command[0], 'rg')
            return launch([sys.executable, '-S', '-c', program], **kwargs)

        out, err = io.StringIO(), io.StringIO()
        with patch.object(subprocess, 'Popen', side_effect=fake_rg) as calls, redirect_stdout(out), redirect_stderr(err):
            code = cops.main(['510', '-cn0', 'WARN', str(self.log), '--save-gz', str(self.saved)])
        self.assertEqual(calls.call_count, 1)
        self.assertEqual(code, 2)
        self.assertIn('late error', err.getvalue())
        self.assertEqual(json.loads(out.getvalue())['matches'], [])
        rows = [dict(path=str(self.log), line=1, text='WARN')]
        expected = dict(matches=rows, total=1, partial=True, diagnostic='late error')
        self.assertEqual(gzip.decompress(self.saved.read_bytes()), self.document(expected))
