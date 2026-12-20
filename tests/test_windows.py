"""Disjoint source locations use a single, labeled stream per file."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
NATIVE = ROOT / 'build/cops'
REFERENCE = ROOT / 'cops.py'


class WindowTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name)
        self.reference = self.base / 'cops'
        self.reference.symlink_to(REFERENCE)
        (self.base / 'a:b').write_bytes('first\n🌐\n3\n\n5\r\n6\n7\n8\n9\nlast'.encode())
        (self.base / 'other').write_text('test\n2\n3\n4\n5\n')
        self.env = {**os.environ, 'XDG_STATE_HOME': directory.name, 'NO_COLOR': '1', 'COLUMNS': '80'}
        self.env.update(XDG_RUNTIME_DIR=directory.name, COPS_SOURCE_CACHE='1')
        self.env.pop('PYTHONWARNINGS', None)
        self.env.pop('PYTHONINTMAXSTRDIGITS', None)

    def run_cli(self, *args, fast=True):
        def run(cli, env):
            p = subprocess.run([cli, *args], cwd=self.base, env=env, capture_output=True)
            return p.returncode, p.stdout, p.stderr

        reference = run(self.reference, self.env)
        if NATIVE.exists():
            env = self.env
            if fast and b'114' in subprocess.check_output([NATIVE, '--native-ids']).splitlines():
                env = {**env, 'PATH': str(self.base)}
            self.assertEqual(run(NATIVE, env), reference)
        return reference

    def test_preview_merges_before_splitting_and_keeps_full_save(self):
        args = ('-p2', 'a:b:1-4,4-6,9-10', 'other:1-5')
        code, out, err = self.run_cli('114', *args)
        self.assertEqual((code, err), (0, b''))
        self.assertEqual(out.decode(), 'a:b\n@@1-2\nfirst\n🌐\n... 3-4\n@@5-6\n5\r\n6\n@@9-10\n9\nlast\n'
                                       'other\n@@1-2\ntest\n2\n... 3-3\n@@4-5\n4\n5\n')
        blocks = json.loads(self.run_cli('614', *args)[1])['blocks']
        self.assertEqual(blocks[0]['omitted'], [3, 4])
        saved = self.run_cli('614', *args, '--save', 'full.json', fast=False)
        self.assertEqual(json.loads(saved[1])['blocks'], blocks)
        full = json.loads((self.base / 'full.json').read_bytes())
        self.assertEqual(full, json.loads(self.run_cli('614', '-C0', *args[1:], fast=False)[1]))

    def test_preview_tail_overlap_and_eof(self):
        got = self.run_cli('114', '-p1', 'other:1-3,-3')
        self.assertEqual(got, (0, b'@@1-1\ntest\n... 2-4\n@@5-5\n5\n', b''))
        code, out, err = self.run_cli('614', '-p2', 'other:1-20', fast=False)
        self.assertEqual(code, 2)
        self.assertIn(b'5 lines', err)
        self.assertTrue(json.loads(out)['partial'])
        self.assertEqual(json.loads(out)['blocks'][0]['omitted'], [3, 5])
        for location in ('other:1-20', 'other:1-20,-2', 'other:1-6,20', 'other:1-2,20,-2'):
            with self.subTest(location=location):
                args = ('614', '-p2', location)
                code, out, err = self.run_cli(*args, fast=False)
                saved = self.run_cli(*args, '--save', 'full.json', fast=False)
                self.assertEqual(code, 2)
                self.assertEqual((saved[0], saved[2]), (code, err))
                self.assertEqual(json.loads(saved[1])['blocks'], json.loads(out)['blocks'])
                full = json.loads((self.base / 'full.json').read_bytes())
                self.assertEqual(full, json.loads(self.run_cli('614', '-C0', location, fast=False)[1]))

    def test_preview_tail_skips_omitted_lines(self):
        from unittest.mock import patch
        import io
        import cops

        class Log(io.BytesIO):
            reads = 0

            def readline(self):
                self.reads += 1
                return super().readline()

        for location in ('log:1-80000,-20001', 'log:-100000'):
            with self.subTest(location=location):
                stream = Log(b'first\n' + b'x\n' * 99998 + b'last')
                with patch.object(Path, 'open', return_value=stream), patch('sys.stdout', new=io.StringIO()) as out:
                    self.assertEqual(cops.main(['114', '-p1', location]), 0)
                self.assertEqual(out.getvalue(), '@@1-1\nfirst\n... 2-99999\n@@100000-100000\nlast\n')
                self.assertLess(stream.reads, 10)

    def test_mixed_suffix_skips_gap_and_resumes_overlap(self):
        from unittest.mock import patch
        import io
        import cops

        class Log(io.FileIO):
            consumed = 0

            def readinto(self, buffer):
                size = super().readinto(buffer)
                self.consumed += size
                return size

        path = self.base / 'log'
        path.write_bytes(b'head\n' + b'x\n' * 100000 + b'last')
        raw = Log(path)
        with io.BufferedReader(raw, 8192) as stream, patch.object(Path, 'open', return_value=stream), \
                patch('sys.stdout', new=io.StringIO()) as out:
            self.assertEqual(cops.main(['114', '-b', 'log:1,-2']), 0)
        self.assertEqual(out.getvalue(), 'head\nx\nlast\n')
        self.assertLess(raw.consumed, path.stat().st_size // 2)
        with patch('sys.stdout', new=io.StringIO()) as out:
            self.assertEqual(cops.main(['614', '-b', f'{path}:1,-2']), 0)
        blocks = json.loads(out.getvalue())['blocks']
        self.assertEqual([(b['first'], b['last']) for b in blocks], [(1, 1), (100001, 100002)])
        path.write_bytes(b'x' * 70000 + b'\nhead\nlast\n')
        with patch('sys.stdout', new=io.StringIO()) as out:
            self.assertEqual(cops.main(['114', '-b', f'{path}:2,-2']), 0)
        self.assertEqual(out.getvalue(), 'head\nlast\n')

    def test_preview_git_tail_preserves_next_blob(self):
        self.revisions()
        (self.base / 'git').symlink_to(shutil.which('git'))
        args = ('614', '-G', '-p1', 'HEAD:a:b:1-6,-5', 'HEAD:file name.py:1-3')
        code, out, err = self.run_cli(*args)
        self.assertEqual((code, err), (0, b''))
        blocks = json.loads(out)['blocks']
        self.assertEqual([r['lines'] for r in blocks], [['first'], ['last'], ['class C:'], ['        return 1']])
        self.assertEqual(blocks[0]['omitted'], [2, 9])
        got = self.run_cli('114', '-Gp1', '-W4', 'HEAD:a:b:1-6,-5', ':file name.py:1-3')
        self.assertEqual((got[0], got[2]), (0, b''))
        self.assertIn('firs…\n... 2-9\n@@10-10\nlast\n', got[1].decode())

    def test_preview_skips_an_oversized_middle_row_before_the_next_git_blob(self):
        self.revisions()
        (self.base / 'git').symlink_to(shutil.which('git'))
        (self.base / 'wide').write_bytes(b'first\n' + b'x' * (5 * 1024 * 1024) + b'\nlast')
        subprocess.run(['git', 'add', 'wide'], cwd=self.base, env=self.env, check=True)
        result = self.run_cli('114', '-Gp1', ':wide:1-3', 'HEAD:file name.py:1-3')
        self.assertEqual((result[0], result[2]), (0, b''))
        self.assertIn(b'@@1-1\nfirst\n... 2-2\n@@3-3\nlast\n', result[1])
        self.assertTrue(result[1].endswith(b'@@3-3\n        return 1\n'))

    def test_bounded_windows_across_multibyte_and_unterminated_lines(self):
        with (self.base / 'wide').open('wb') as log:
            log.write('🫧βγ\r\nδβγδε\n'.encode() + b'x' * 8000000 + b'\nshort\nend\r')
        got = self.run_cli('114', '-bW3', 'wide:1-3,-2')
        self.assertEqual(got, (0, '🫧βγ\r\nδβγ…\nxxx…\nsho…\nend\r\n'.encode(), b''))
        got = self.run_cli('114', '--width=3', '--preview', '1', 'wide:1-3,-2')
        self.assertEqual(got, (0, '@@1-1\n🫧βγ\r\n... 2-4\n@@5-5\nend\r\n'.encode(), b''))
        got = self.run_cli('114', 'wide:3-4', '-W', '4', '-C0')
        self.assertEqual(got, (0, '@@3-4\nxxxx…\nshor…\n'.encode(), b''))
        saved = self.run_cli('614', '-W1', '-p1', 'wide:1-5')
        self.assertEqual(json.loads(saved[1])['blocks'][0]['lines'], ['🫧βγ\r'])

    def revisions(self):
        self.env.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull, GIT_OPTIONAL_LOCKS='0')
        def git(*args):
            return subprocess.check_output(['git', *args], cwd=self.base, env=self.env)
        git('init', '-qb', 'main')
        git('config', 'user.name', 'Fixture')
        git('config', 'user.email', 'source@example.invalid')
        git('config', 'core.autocrlf', 'false')
        module = self.base / 'file name.py'
        module.write_text('class C:\n    def old(self):\n        return 1\n')
        (self.base / 'odd\nname').write_text('from Git\n')
        git('add', '--', 'file name.py', 'a:b', 'odd\nname')
        git('commit', '-qm', 'first')
        module.write_text('class C:\n    def indexed(self):\n        return 2\n')
        git('add', '--', 'file name.py')
        module.write_text('class C:\n    def live(self):\n        return 3\n')

    def test_git_windows_combine_commit_index_and_working_file(self):
        self.revisions()
        index = self.base / '.git/index'
        before = index.stat().st_mtime_ns, index.read_bytes()
        locations = ('HEAD:file name.py:3', ':file name.py:3', 'file name.py:3')
        code, out, err = self.run_cli('114', '-Gl', *locations, fast=False)
        self.assertEqual((code, err), (0, b''))
        self.assertEqual(out.decode(), 'HEAD:file name.py\n2-3 C.old\n:file name.py\n2-3 C.indexed\n'
                                       'file name.py\n2-3 C.live\n')
        code, out, err = self.run_cli('614', '--git', '-s', *locations, fast=False)
        self.assertEqual((code, err), (0, b''))
        rows = json.loads(out)['blocks']
        self.assertEqual([r['name'] for r in rows], ['C.old', 'C.indexed', 'C.live'])
        self.assertEqual([r['lines'][-1].strip() for r in rows], ['return 1', 'return 2', 'return 3'])
        code, out, err = self.run_cli('114', '-G', '-C0', *locations, 'HEAD:file name.py:2', fast=False)
        self.assertEqual((code, err), (0, b''))
        self.assertEqual(out.decode(), 'HEAD:file name.py\n@@2-3\n    def old(self):\n        return 1\n'
                                       ':file name.py\n@@3-3\n        return 2\nfile name.py\n@@3-3\n        return 3\n')
        self.assertEqual((index.stat().st_mtime_ns, index.read_bytes()), before)

    def test_git_symbol_reads_keep_each_version_and_order(self):
        self.revisions()
        paths = ('HEAD:file name.py', ':file name.py', 'file name.py')
        names = ['C.old', 'C.indexed', 'C.live']
        index = self.base / '.git/index'
        initial = index.stat().st_mtime_ns, index.read_bytes()
        for command in ('527', '529'):
            code, out, err = self.run_cli(command, '-G', ','.join(names), *paths, fast=False)
            self.assertEqual((code, err), (0, b''))
            rows = json.loads(out)['definitions']
            self.assertEqual([(r['path'], r['name']) for r in rows], list(zip(paths, names)))
            self.assertEqual([r['source'].splitlines()[-1].strip() for r in rows],
                             ['return 1', 'return 2', 'return 3'])
        code, out, err = self.run_cli('528', '-GlmC.', '-n2', *paths, '--save', 'all.json', fast=False)
        self.assertEqual((code, err), (0, b''))
        self.assertEqual(json.loads(out)['next'], 2)
        saved = json.loads((self.base / 'all.json').read_text())
        self.assertEqual([r['name'] for r in saved['symbols']], names)
        self.assertEqual(self.run_cli('28', '--git', '-cmC.', *paths, fast=False), (0, b'3\n', b''))
        self.assertEqual((index.stat().st_mtime_ns, index.read_bytes()), initial)

    def test_git_symbol_reads_preserve_local_colons_and_report_incomplete_results(self):
        self.revisions()
        label = 'HEAD:file name.py'
        (self.base / label).write_text('def local(): pass\n')
        self.assertEqual(self.run_cli('28', '-l', label, fast=False), (0, b'1 local\n', b''))
        code, out, err = self.run_cli('529', '-Gl', 'old', 'HEAD:gone.py', label, fast=False)
        self.assertEqual(code, 2)
        self.assertIn(b'HEAD:gone.py', err)
        result = json.loads(out)
        self.assertTrue(result['partial'])
        self.assertEqual(result['definitions'], [dict(path=label, name='C.old', start=2, end=3)])
        for options in ((), ('.',), ('--hidden', label), ('-g*.py', label)):
            code, _, err = self.run_cli('28', '-G', *options, fast=False)
            self.assertEqual(code, 2)
            self.assertIn(b'explicit', err)

    def test_git_windows_preserve_boundaries_and_report_missing_inputs(self):
        self.revisions()
        (self.base / 'a:b').write_text('modified\n')
        code, out, err = self.run_cli('614', '-G', 'HEAD:a:b:10', 'HEAD:missing:1', 'HEAD:odd\nname:1',
                                      ':a:b:2', '-C0', '--save', 'snapshot.json', fast=False)
        self.assertEqual(code, 2)
        self.assertIn(b'HEAD:missing', err)
        info = json.loads(out)
        self.assertTrue(info['partial'])
        self.assertEqual([r['lines'] for r in info['blocks']], [['last'], ['from Git'], ['🌐']])
        self.assertEqual(json.loads((self.base / 'snapshot.json').read_text())['blocks'], info['blocks'])
        self.assertEqual(self.run_cli('114', 'a:b:1', '-C0'), (0, b'@@1-1\nmodified\n', b''))
        self.assertEqual(self.run_cli('114', '-G', 'HEAD:a:b:1', 'other:1', '--save', 'other', fast=False)[0], 2)
        self.assertEqual((self.base / 'other').read_text(), 'test\n2\n3\n4\n5\n')

    def test_git_failure_after_output_keeps_existing_save(self):
        self.revisions()
        self.env.update(REAL_GIT=shutil.which('git'), PATH=str(self.base) + os.pathsep + self.env['PATH'])
        git = self.base / 'git'
        git.write_text('#!/bin/sh\n"$REAL_GIT" "$@"\nexit 2\n')
        git.chmod(0o700)
        saved = self.base / 'snapshot.json'
        saved.write_text('previous')
        code, out, err = self.run_cli('114', '-G', ':file name.py:3', '--save', saved.name, fast=False)
        self.assertEqual((code, out, saved.read_text()), (2, b'', 'previous'))
        self.assertIn(b'Git blob read failed', err)

    def test_git_windows_use_one_reader_and_limit_oversize_scopes(self):
        self.revisions()
        (self.base / 'huge.py').write_bytes(b'# tail\n' * 650000 + b'last\n')
        subprocess.run(['git', 'add', 'huge.py'], env=self.env, cwd=self.base, check=True)
        self.env['GIT_TRACE'] = str(self.base / 'trace')
        args = ('114', '-G', '-C0', ':file name.py:3', 'HEAD:file name.py:2', 'HEAD:a:b:2')
        native = NATIVE.is_file() and b'114' in subprocess.check_output([NATIVE, '--native-ids']).splitlines()
        if native:
            (self.base / 'git').symlink_to(shutil.which('git'))
        code, out, err = self.run_cli(*args, fast=native)
        self.assertEqual((code, err), (0, b''))
        self.assertIn(b'def old(self)', out)
        trace = (self.base / 'trace').read_text()
        self.assertEqual(trace.count('built-in: git cat-file '), 2 if NATIVE.is_file() else 1, trace)
        self.assertEqual(self.run_cli('114', '-GC0', ':huge.py:650001,2,3', 'HEAD:a:b:10', fast=native),
                         (0, b':huge.py\n@@2-3\n# tail\n# tail\n@@650001-650001\nlast\nHEAD:a:b\n@@10-10\nlast\n', b''))
        self.assertEqual(self.run_cli('114', '-G', '-C1', ':huge.py:1', fast=native),
                         (0, b'@@1-2\n# tail\n# tail\n', b''))
        self.assertEqual(self.run_cli('114', '-GC0', ':huge.py:650001', fast=native),
                         (0, b'@@650001-650001\nlast\n', b''))
        code, out, err = self.run_cli('114', '-Gl', ':huge.py:1', 'HEAD:file name.py:3', fast=False)
        self.assertEqual(code, 2)
        self.assertIn(b'4 MiB', err)
        self.assertIn(b'C.old', out)

    def test_git_windows_keep_deleted_files_and_recheck_moving_versions(self):
        self.revisions()
        path = self.base / 'file name.py'
        for method in ('indexed', 'updated'):
            code, output, errors = self.run_cli('114', '-Gl', ':file name.py:3', 'HEAD:file name.py:3',
                                                fast=False)
            self.assertEqual((code, errors), (0, b''))
            self.assertIn(('C.' + method).encode(), output)
            self.assertIn(b'C.old', output)
            path.write_text('class C:\n    def updated(self):\n        return 4\n')
            subprocess.run(['git', 'add', '--', path.name], cwd=self.base, env=self.env, check=True)
        path.unlink()
        code, output, errors = self.run_cli('614', '-G', 'file name.py:1', 'HEAD:file name.py:3', '-C0', fast=False)
        self.assertEqual(code, 2)
        self.assertIn(b'file name.py', errors)
        result = json.loads(output)
        self.assertTrue(result['partial'])
        self.assertEqual(result['blocks'], [dict(path='HEAD:file name.py', first=3, last=3, lines=['        return 1'])])

    def test_git_scope_requires_matching_physical_lines(self):
        self.revisions()
        (self.base / 'cr.py').write_bytes(b'# note\rdef first():\r    pass\nother = 2\n')
        subprocess.run(['git', 'add', '--', 'cr.py'], cwd=self.base, env=self.env, check=True)
        self.assertEqual(self.run_cli('114', '-GC0', ':cr.py:2', fast=False),
                         (0, b'@@2-2\nother = 2\n', b''))
        code, out, err = self.run_cli('614', '-Gl', ':cr.py:2', 'HEAD:file name.py:3', fast=False)
        self.assertEqual(code, 2)
        self.assertIn(b'line numbers', err)
        self.assertEqual([b['name'] for b in json.loads(out)['blocks']], ['C.old'])

    def test_bare_exact_lines_merge_without_losing_json_labels(self):
        self.assertEqual(self.run_cli('114', '-b', 'a:b:10,3,2-3', 'other:2', 'a:b:6'),
                         (0, '🌐\n3\n6\nlast\n2\n'.encode(), b''))
        self.revisions()
        args = ('HEAD:file name.py:3', ':file name.py:3', 'file name.py:3')
        self.assertEqual(self.run_cli('114', '-Gb', *args, fast=False),
                         (0, b'        return 1\n        return 2\n        return 3\n', b''))
        code, out, err = self.run_cli('614', '--bare', '--git', *args, '--save', 'out.json', fast=False)
        self.assertEqual((code, err), (0, b''))
        blocks = json.loads(out)['blocks']
        self.assertEqual([(b['path'], b['first'], b['last']) for b in blocks],
                         [(name[:-2], 3, 3) for name in args])
        self.assertEqual(blocks, json.loads((self.base / 'out.json').read_text())['blocks'])
        # No unlabeled partial output on missing or short files.
        for extra in ('absent:1', 'other:6'):
            code, out, err = self.run_cli('114', '-b', 'other:1', extra, fast=False)
            self.assertEqual((code, out), (2, b''))
            self.assertIn(extra.split(':')[0].encode(), err)
        self.assertEqual(self.run_cli('114', '-b', '-C2', 'other:1', fast=False)[0], 2)

    def test_bounded_windows_up_to_requires_every_start_before_merging(self):
        args = ('other:3-9', 'a:b:9-30', 'other:2-3')
        code, data, err = self.run_cli('114', '-u', *args)
        self.assertEqual((code, data, err), (0, b'other\n@@2-5\n2\n3\n4\n5\na:b\n@@9-10\n9\nlast\n', b''))
        info = json.loads(self.run_cli('614', '--up-to', *args)[1])
        self.assertEqual([(b['first'], b['last']) for b in info['blocks']], [(2, 5), (9, 10)])
        self.assertNotIn('partial', info)
        self.assertEqual(self.run_cli('114', '-uW2', 'a:b:10-30,-2'),
                         (0, '@@9-10\n9\nla…\n'.encode(), b''))
        for spec in ('other:1-20,6-9', 'other:1-20,6', 'other:6-9,-2'):
            code, out, err = self.run_cli('614', '-u', spec, fast=False)
            self.assertEqual(code, 2)
            self.assertIn(b'5 lines (requested 6)', err)
            self.assertTrue(json.loads(out)['partial'])
        self.assertEqual(self.run_cli('114', '-C0', *args, fast=False)[0], 2)
        for flag in ('-C1', '-b', '-p2', '-s', '-l'):
            self.assertEqual(self.run_cli('114', flag, '-u', 'other:1', fast=False)[0], 2)

    def test_labeled_reads_keep_neighbors_when_a_local_file_is_missing(self):
        args = ('other:4-20', 'gone:1', 'a:b:1')
        code, text, err = self.run_cli('114', '-u', *args, fast=False)
        self.assertEqual(code, 2)
        self.assertEqual(text, b'other\n@@4-5\n4\n5\na:b\n@@1-1\nfirst\n')
        self.assertIn(b'gone: file not found', err)
        code, data, err = self.run_cli('614', '-C0', 'gone:1', 'other:1', '--save', 'result', fast=False)
        self.assertEqual(code, 2)
        result = json.loads(data)
        self.assertTrue(result['partial'])
        self.assertIn('gone', result['diagnostic'])
        self.assertEqual(result['blocks'], [dict(path='other', first=1, last=1, lines=['test'])])
        self.assertEqual(Path(result.pop('saved_to')), (self.base / 'result').resolve())
        self.assertEqual(json.loads((self.base / 'result').read_bytes()), result)
        code, data, err = self.run_cli('114', '-u', *args, '--save', 'gone', fast=False)
        self.assertEqual((code, data), (2, b''))
        self.assertIn(b'overwrite', err)
        self.assertFalse((self.base / 'gone').exists())
        self.assertEqual(self.run_cli('114', '-b', *args, fast=False)[:2], (2, b''))
        self.assertEqual(self.run_cli('614', '-u', 'gone:1', 'absent:1', fast=False)[:2], (2, b''))

    def test_short_range_does_not_suppress_the_first_missing_file_hint(self):
        self.revisions()
        code, text, err = self.run_cli('114', '-u', 'other:6', 'wrong/file name.py:1',
                                       'another/file name.py:2', 'a:b:3', fast=False)
        self.assertEqual((code, text), (2, b'a:b\n@@3-3\n3\n'))
        self.assertEqual(err.count(b'Same name: file name.py'), 1, err)

    def test_bounded_windows_up_to_keeps_git_blobs_separate(self):
        self.revisions()
        (self.base / 'git').symlink_to(shutil.which('git'))
        args = ('HEAD:a:b:9-200', ':file name.py:3-50', 'other:5-6')
        code, out, err = self.run_cli('614', '-Gu', *args)
        self.assertEqual((code, err), (0, b''))
        blocks = json.loads(out)['blocks']
        self.assertEqual([b['lines'] for b in blocks], [['9', 'last'], ['        return 2'], ['5']])
        saved = self.run_cli('614', '-Gu', *args, '--save', 'saved', fast=False)
        self.assertEqual(saved[0], 0)
        self.assertEqual(json.loads((self.base / 'saved').read_bytes()), json.loads(out))

    def test_file_order_unions_and_context_clipped_at_eof(self):
        args = ('./a:b:10,2', 'other:4-5', 'a:b:1,5,2', '-C1')
        code, data, errors = self.run_cli('114', *args)
        self.assertEqual((code, errors), (0, b''))
        self.assertEqual(data.decode(), 'a:b\n@@1-6\nfirst\n🌐\n3\n\n5\r\n6\n@@9-10\n9\nlast\n'
                         'other\n@@3-5\n3\n4\n5\n')
        result = json.loads(self.run_cli('614', *args)[1])
        self.assertEqual([(b['path'], b['first'], b['last']) for b in result['blocks']],
                         [('a:b', 1, 6), ('a:b', 9, 10), ('other', 3, 5)])
        self.assertEqual(result['blocks'][0]['lines'][3:5], ['', '5\r'])

    def test_exact_ranges_late_and_partial_last_line(self):
        (self.base / 'log').write_bytes(b'x\n' * 200000 + b'end')
        self.assertEqual(self.run_cli('windows', '-C0', 'log:200001,1-2,2-3'),
                         (0, b'@@1-3\nx\nx\nx\n@@200001-200001\nend\n', b''))
        self.assertEqual(self.run_cli('114', 'a:b:1')[1], '@@1-3\nfirst\n🌐\n3\n'.encode())

    def test_scope_and_locations_use_the_smallest_enclosing_declaration(self):
        source = ('import os\nclass Client:\n    @staticmethod\n    def fetch():\n'
                  '        def nested():\n            return "🌐"\n        return nested()')
        path = self.base / 'a:b.py'
        path.write_text(source)
        fast = (ROOT / 'build/hash.so').is_file()
        self.assertEqual(self.run_cli('114', '-l', 'a:b.py:7,6,1,4,5-7,5', fast=fast),
                         (0, b'1 <module>\n3-7 Client.fetch\n5-6 Client.fetch.nested\n', b''))
        self.assertEqual(self.run_cli('114', '--scope', 'a:b.py:7,3', './a:b.py:4', fast=fast),
                         (0, ('@@3-7 Client.fetch\n' + source.split('\n', 2)[2] + '\n').encode(), b''))
        (self.base / 'b.py').write_text('def call(): pass\n')
        args = ('b.py:1', 'a:b.py:1-3,6,5')
        self.assertEqual(self.run_cli('windows', '--locations', *args, fast=fast),
                         (0, b'b.py\n1 call\na:b.py\n1-3 <module>\n5-6 Client.fetch.nested\n', b''))
        blocks = json.loads(self.run_cli('614', '-s', *args, fast=fast)[1])['blocks']
        self.assertIsNone(blocks[1]['name'])
        self.assertEqual(blocks[2], dict(path='a:b.py', first=5, last=6, name='Client.fetch.nested',
                                         lines=source.splitlines()[4:6]))
        self.assertEqual(json.loads(self.run_cli('614', '-l', *args, fast=fast)[1])['blocks'],
                         [{k: v for k, v in b.items() if k != 'lines'} for b in blocks])
        stamp = path.stat()
        path.write_text(source.replace('fetch', 'other'))
        os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        if NATIVE.exists():
            # Exercise the miss before the reference can index the replacement.
            self.assertEqual(subprocess.check_output([NATIVE, '114', '-l', 'a:b.py:4'],
                                                     cwd=self.base, env=self.env), b'3-7 Client.other\n')
        self.assertEqual(self.run_cli('114', '-l', 'a:b.py:4', fast=False)[1], b'3-7 Client.other\n')

    @unittest.skipUnless((ROOT / 'build/grammars').is_dir(), 'make parsers for non-Python sources')
    def test_scope_includes_tree_sitter_methods_and_top_level_fallback(self):
        (self.base / 'test.ts').write_text('class C {\n  $item() {\n    return 42;\n  }\n}\nrun();\n')
        fast = (ROOT / 'build/hash.so').is_file()
        self.assertEqual(self.run_cli('114', 'test.ts:6,3,2-4', '-l', fast=fast),
                         (0, b'2-4 C.$item\n6 <module>\n', b''))
        result = json.loads(self.run_cli('614', 'test.ts:1-4,4-6', '-s', fast=fast)[1])
        self.assertEqual([block['name'] for block in result['blocks']], ['C', None])
        self.assertEqual(result['blocks'][1]['lines'], ['  }', '}', 'run();'])

    def test_scope_partial_results_and_save(self):
        (self.base / 'good.py').write_bytes(b'def f():\r\n    return 0\r\n')
        (self.base / 'bad.py').write_text('def f(:\n')
        (self.base / 'empty.py').touch()
        args = ('-s', 'good.py:2,3', 'empty.py:1', 'bad.py:1', 'other:2', 'missing.py:3')
        code, data, errors = self.run_cli('614', *args, '--save', 'result', fast=False)
        self.assertEqual(code, 2)
        result = json.loads(data)
        self.assertTrue(result['partial'])
        self.assertEqual(result.pop('saved_to'), str(self.base / 'result'))
        self.assertEqual(result, json.loads((self.base / 'result').read_text()))
        self.assertEqual(result['blocks'][0]['name'], 'f')
        for error in (b'2 lines (requested 3)', b'0 lines (requested 1)', b'bad.py:', b'other:', b'missing.py:'):
            self.assertIn(error, errors)
        (self.base / 'alias').symlink_to('good.py')
        for flags in [('-s', '--save', 'alias'), ('-s', '-C0'), ('-l', '-s'), ('-C1', '-l')]:
            self.assertEqual(self.run_cli('114', 'good.py:1', *flags, fast=False)[0], 2)
        self.assertTrue((self.base / 'alias').is_symlink())

    def test_partial_data_reports_missing_lines_and_invalid_requests(self):
        code, data, err = self.run_cli('614', 'a:b:1', 'other:400', fast=False)
        self.assertEqual(code, 2)
        self.assertIn(b'5 lines (requested 400)', err)
        self.assertTrue(json.loads(data)['partial'])
        for args in [('a:b:0',), ('other:4-3',), ('other:2-',), ('other:1,,4',), ('other:',),
                     ('other',), ('other:2', '-C-1'), ('a:b:1', 'missing:2')]:
            with self.subTest(args=args):
                self.assertEqual(self.run_cli('114', *args, fast=False)[0], 2)

    def test_suffix_windows_clip_and_merge_in_source_order(self):
        self.assertEqual(self.run_cli('114', '-b', 'a:b:1-2,-2', 'other:-1', 'a:b:-3'),
                         (0, 'first\n🌐\n8\n9\nlast\n5\n'.encode(), b''))
        self.assertEqual(self.run_cli('114', '-C1', 'a:b:-2,5-6'),
                         (0, b'@@4-10\n\n5\r\n6\n7\n8\n9\nlast\n', b''))
        self.assertEqual(self.run_cli('114', '-b', 'other:1,3,-4'),
                         (0, b'test\n2\n3\n4\n5\n', b''))
        code, out, err = self.run_cli('614', 'other:-999', 'a:b:1,-2', '-C0')
        self.assertEqual((code, err), (0, b''))
        self.assertEqual([(r['first'], r['last']) for r in json.loads(out)['blocks']], [(1, 5), (1, 1), (9, 10)])
        (self.base / 'empty').touch()
        self.assertEqual(self.run_cli('614', 'empty:-1', fast=False), (1, b'{"blocks":[]}\n', b''))
        self.assertEqual(self.run_cli('114', '-b', 'empty:-1', 'other:-2', fast=False), (0, b'4\n5\n', b''))
        for args in [('other:-0',), ('other:--1',), ('other:1,-2', '-l'), ('other:-2', '-s'),
                     ('-b', 'other:-2,9')]:
            self.assertEqual(self.run_cli('114', *args, fast=False)[0], 2)

    def test_suffix_windows_skip_unselected_binary_lines_and_mix_git_inputs(self):
        self.revisions()
        (self.base / 'bulk').write_bytes(b'head\n' + b'\0\xff\n' * 55000 + b'\nend')
        subprocess.check_call(['git', 'add', 'bulk'], cwd=self.base, env=self.env)
        (self.base / 'git').symlink_to(shutil.which('git'))
        self.assertEqual(self.run_cli('114', '-Gb', 'HEAD:a:b:-1', ':bulk:1,-2', 'bulk:-1'),
                         (0, b'last\nhead\n\nend\nend\n', b''))

    def test_save_keeps_inputs_intact(self):
        saved = self.base / 'result'
        files = ('a:b:3', 'other:2')
        self.assertEqual(self.run_cli('114', *files, '--save', 'result', fast=False)[0], 0)
        self.assertEqual(len(json.loads(saved.read_text())['blocks']), 2)
        (self.base / 'alias').symlink_to('other')
        code, _, err = self.run_cli('114', *files, '--save', 'alias', fast=False)
        self.assertEqual(code, 2)
        self.assertIn(b'overwrite', err)
        self.assertTrue((self.base / 'alias').is_symlink())
