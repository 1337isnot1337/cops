from contextlib import chdir, redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import cops


class LookupTests(unittest.TestCase):
    def cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = cops.main(list(map(str, args)))
        return rc, out.getvalue(), err.getvalue()

    def git(self, *args):
        subprocess.run(['git', *args], check=True, capture_output=True)

    def test_where_git_root_literal_names_ignored_deleted_and_explicit_scope(self):
        with tempfile.TemporaryDirectory() as d, chdir(d):
            self.git('init', '-q')
            name = 'st[ar]*?\\.json'
            for directory in ('docs', 'gone', 'src', 'ignored', '.hidden'):
                Path(directory).mkdir()
            Path('.gitignore').write_text('ignored/\n')
            for directory in ('docs', 'gone', 'ignored', '.hidden'):
                (Path(directory) / name).touch()
            Path('docs/starrX.json').touch()
            self.git('add', 'docs', 'gone', '.gitignore')
            (Path('gone') / name).unlink()
            with chdir('src'):
                code, out, err = self.cli('where', 'mistake/' + name, '--json')
                self.assertEqual(code, 0, err)
                self.assertEqual(json.loads(out)['paths'], ['../.hidden/' + name, '../docs/' + name])
                self.assertEqual(self.cli('where', name, '.')[:2], (1, ''))
                self.assertEqual(
                    json.loads(self.cli('where', name, '-n', 1, '--json')[1])['paths'], ['../.hidden/' + name]
                )
                code, out, err = self.cli('lines', name, 1, 2)
                self.assertEqual((code, out), (2, ''))
                self.assertIn('../docs/', err)
                self.assertNotIn('.hidden/', err)  # Missing-file hints only consult the Git index.

    def test_where_outside_git_matches_hidden_and_quotes_control_characters(self):
        with tempfile.TemporaryDirectory() as d, chdir(d):
            name = 'a[*]?\nb'
            for directory in ('.private', '.git', 'elsewhere'):
                Path(directory).mkdir()
                (Path(directory) / name).write_text('original')
            code, out, err = self.cli('where', name, '.', '--json')
            self.assertEqual(code, 0, err)
            self.assertEqual(json.loads(out)['paths'], ['.private/' + name, 'elsewhere/' + name])
            code, _, _ = self.cli('where', name, '.', '--save', '.private/' + name)
            self.assertEqual(code, 2)
            self.assertEqual((Path('.private') / name).read_text(), 'original')
            self.assertEqual(self.cli('where', 'absent', '.')[0], 1)
            self.assertEqual(self.cli('where', 'absent', 'missing-root')[0], 2)

    def test_at_literal_matches_merge_windows_and_limit_hits(self):
        with tempfile.TemporaryDirectory() as d, chdir(d):
            p = Path('s')
            p.write_bytes(b'first\n.*\nmid\n.*\r\nsep\nx\nmore\n.*\nlast')
            code, out, err = self.cli('at', 's', '.*', '-C', 1)
            self.assertEqual(code, 0, err)
            self.assertEqual(out, '1-first\n2:.*\n3-mid\n4:.*\r\n5-sep\n--\n7-more\n8:.*\n9-last\n')
            self.assertEqual(self.cli('at', 's', '.*', '-C', 0, '-n', 2)[1], '2:.*\n--\n4:.*\r\n+ -n 4\n')
            self.assertEqual(self.cli('at', 's', 'missing')[:2], (1, ''))
            self.assertEqual(self.cli('at', 's', '.*', '--save', 's')[0], 2)
            self.assertEqual(self.cli('match', '-F', '.*', 's')[1], '2:.*\n4:.*\r\n8:.*\n')

    def test_at_line_boundaries_and_eof(self):
        with tempfile.TemporaryDirectory() as d, chdir(d):
            Path('a:b').write_text('start\n\nend')
            self.assertEqual(self.cli('at', 'a:b:1', '-C', 1)[:2], (0, '1:start\n2-\n'))
            self.assertEqual(self.cli('at', 'a:b:3', '-C', 0)[:2], (0, '3:end\n'))
            code, out, err = self.cli('at', 'a:b:7', '--json')
            self.assertEqual(code, 1)
            self.assertEqual(json.loads(out)['line_count'], 3)
            self.assertIn('requested 7', err)
            self.assertEqual(self.cli('at', 'a:b:0')[0], 2)
            self.assertEqual(self.cli('at', 'a:b:1', '-C', -1)[0], 2)

    def test_missing_root_keeps_successful_searches_with_nonzero_exit(self):
        with tempfile.TemporaryDirectory() as d, chdir(d):
            Path('file').write_text('hit\n')
            for verb, selector, key in [('match', 'hit', 'matches'), ('files', 'file', 'paths')]:
                with self.subTest(verb=verb):
                    dest = Path('result.json')
                    code, out, err = self.cli(verb, selector, 'file', 'absent', '--save', dest, '--json')
                    self.assertEqual(code, 2)
                    self.assertIn('No such file', err)
                    value = json.loads(out)
                    self.assertTrue(value['partial'])
                    self.assertEqual(len(value[key]), 1)
                    self.assertEqual(value['diagnostic'], json.loads(dest.read_text())['diagnostic'])
                    self.assertEqual(self.cli(verb, selector, 'file', 'absent', '--save', 'file')[0], 2)
                    self.assertEqual(Path('file').read_text(), 'hit\n')
            self.assertEqual(self.cli('match', '[', 'file')[:2], (2, ''))
            self.assertEqual(self.cli('files', 'zz', 'file')[:2], (1, ''))

    def test_last_traceback_is_from_the_last_exception_and_no_fallback_on_truncation(self):
        with tempfile.TemporaryDirectory() as d, chdir(d):
            path = Path('run.log')
            run = subprocess.run(
                [
                    os.sys.executable,
                    '-c',
                    "try:\n  int('x')\nexcept ValueError as e:\n  raise RuntimeError('message') from e",
                ],
                capture_output=True,
                text=True,
                env={**os.environ, 'PYTHON_COLORS': '0'},
            )
            self.assertNotEqual(run.returncode, 0)
            path.write_text(run.stderr + 'later application log\n')
            code, out, err = self.cli('tb', path, '--json')
            self.assertEqual(code, 0, err)
            info = json.loads(out)
            self.assertEqual(info['exception'], 'RuntimeError: message')
            self.assertEqual(info['frame'], {'file': '<string>', 'line': 4, 'function': '<module>'})
            self.assertEqual(self.cli('tb', path, '--save', path)[0], 2)
            with path.open('a') as f:
                f.write('Traceback (most recent call last):\n  File "next.py", line 1, in check\n')
            self.assertEqual(self.cli('tb', path)[0], 2)
            with path.open('a') as f:
                f.write('INFO: worker is exiting\nKeyError: unrelated log message\n')
            self.assertEqual(self.cli('tb', path)[0], 2)
            path.write_text('other log line\n')
            self.assertEqual(self.cli('tb', path)[:2], (1, ''))

    def test_traceback_color_qualified_exception_and_group(self):
        with tempfile.TemporaryDirectory() as d, chdir(d):
            path = Path('run.log')
            path.write_text(
                'Traceback (most recent call last):\n  File "odd name.py", line 18\n\x1b[31mmodule.SomeProblem: missing\x1b[0m\n'
            )
            self.assertEqual(self.cli('tb', path)[:2], (0, 'odd name.py:18\nmodule.SomeProblem: missing\n'))
            with path.open('a') as f:
                f.write('  + Exception Group Traceback (most recent call last):\n')
            self.assertEqual(self.cli('tb', path)[0], 2)
