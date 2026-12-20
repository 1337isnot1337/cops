"""One review must preserve both diffs, filenames, check failures and the Git index."""
from contextlib import chdir, redirect_stderr, redirect_stdout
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


class ReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.native = BINARY.exists() and '51' in subprocess.check_output([BINARY, '--native-ids'], text=True).split()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.deps = self.base / 'deps'
        self.deps.mkdir()
        (self.deps / 'git').symlink_to(shutil.which('git'))
        self.repo = self.base / 'work tree'
        self.repo.mkdir()
        self.enterContext(chdir(self.repo))
        self.git('init', '-q', '-b', 'main')
        self.git('config', 'user.name', 'Test')
        self.git('config', 'user.email', 'fixture@example.invalid')
        self.git('config', 'commit.gpgsign', 'false')
        self.git('config', 'core.autocrlf', 'false')
        self.git('config', 'diff.renames', 'true')

    def git(self, *args, ok=True):
        return subprocess.run(['git', *args], check=ok, capture_output=True).stdout

    def commit(self):
        self.git('add', '-A')
        self.git('commit', '-qm', 'snapshot')

    def invoke(self, *args, status=0, native=True):
        before = self.index()
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            got = cops.main(list(args))
        self.assertEqual(got, status, err.getvalue())
        if self.native and native:
            p = subprocess.run([BINARY, *args], capture_output=True, timeout=30,
                               env=dict(os.environ, PATH=str(self.deps)))
            self.assertEqual((p.returncode, p.stdout, p.stderr), (got, out.getvalue().encode(), err.getvalue().encode()))
        self.assertEqual(self.index(), before)
        return out.getvalue()

    def index(self):
        index = Path('.git/index')
        if index.is_file():
            return (index.stat().st_mtime_ns, index.read_bytes())

    def test_short_review_keeps_both_status_columns_and_renames(self):
        self.assertEqual(self.invoke('51', '-s'), 'clean\n')
        Path('a').write_text('before\n')
        Path('old').write_text('rename\n')
        self.commit()
        self.git('mv', 'old', 'renamed')
        Path('a').write_text('staged\n')
        self.git('add', 'a')
        Path('a').write_text('unstaged\n')
        Path('new\nname').touch()
        self.assertEqual(self.invoke('51', '--short'), 'MM a\nR  old -> renamed\n?? "new\\nname"\n')
        self.assertEqual(self.invoke('51', '-s', '-n1'), 'MM a\n+2 files\n')
        self.assertEqual(self.invoke('51', '-s', '-g', 'a'), 'paths ["a"]\nMM a\n')
        self.assertEqual(self.invoke('551', '-s'), self.invoke('551'))
        if self.native:
            trace = self.base / 'trace'
            subprocess.check_output([BINARY, '51', '-s'], env=dict(os.environ, PATH=str(self.deps), GIT_TRACE=str(trace)))
            commands = trace.read_text()
            self.assertNotIn('--numstat', commands)
            self.assertEqual(commands.count('--check'), 2)
        self.invoke('51', '-s', '-n1', '--save', '../full', native=False)
        self.assertEqual(len(json.loads(Path('../full').read_text())['changes']), 3)

    def test_short_review_checks_individual_new_files_from_a_subdirectory(self):
        Path('src').mkdir()
        Path('src/a').write_text('ok\n')
        Path('src/b').write_text('ok\n')
        with chdir('src'):
            self.assertEqual(self.invoke('51', '-su'), '?? src/a\n?? src/b\n')
            for i in range(14):
                Path(f'a{i}').write_text('ok\n')
            self.assertEqual(self.invoke('51', '-s', '-u', '-n1'), '?? src/a\n+15 files\n')
        Path('src/b').write_text('bad  \n')
        full = self.invoke('51', '-u', '-n1', native=False, status=1)
        self.assertIn('src/b:1:', full)
        if self.native:
            child = subprocess.run([BINARY, '51', '-su', '-n1'], capture_output=True, timeout=30)
            self.assertEqual((child.returncode, child.stdout), (1, full.encode()))

    def test_short_review_keeps_full_diagnostics_even_beyond_limit(self):
        Path('a').write_text('one\n')
        Path('b').write_text('two\n')
        self.commit()
        Path('a').write_text('change\n')
        Path('b').write_text('bad  \n')
        for staged in (False, True):
            if staged:
                self.git('add', 'b')
            full = self.invoke('51', '-n1', status=1)
            self.assertIn('b:1:', full)
            self.assertEqual(self.invoke('51', '-s', '-n1', status=1), full)
        self.assertEqual(self.invoke('51', '-s', '-g', 'a'), 'paths ["a"]\n M a\n')
        for flag in ('--staged', '-p', '-L', '-S', '-f', '-U0'):
            self.invoke('51', '-s', flag, status=2, native=False)

    def test_quiet_clean_scope_keeps_history_and_structured_output(self):
        Path('a').write_text('before\n')
        self.commit()
        Path('b').touch()
        scope = ('-g', 'a', '-l1')
        sha = self.git('rev-parse', '--short', 'HEAD').decode().strip()
        self.assertEqual(self.invoke('51', '-q', *scope), f'clean\n{sha} snapshot\n')
        self.assertEqual(self.invoke('51', '--quiet', '--staged'), 'clean\n')
        self.assertEqual(self.invoke('51', '-q'), self.invoke('51'))
        self.assertEqual(self.invoke('51', '-q', '-f', *scope), self.invoke('51', '-f', *scope))
        self.assertEqual(self.invoke('551', '-q', *scope), self.invoke('551', *scope))

    def test_empty_unborn_untracked_and_staged_only(self):
        self.assertEqual(self.invoke('51'), 'main@unborn clean\n')
        self.assertEqual(self.invoke('51', '-f'), 'main@unborn clean\n')
        self.assertEqual(json.loads(self.invoke('551', '-l3'))['commits'], [])
        Path('file').write_text('stage\n')
        Path('new\nname').touch()
        self.assertIn('?? "new\\nname"', self.invoke('repo', 'review'))
        self.assertIn('staged clean', self.invoke('51', '--staged'))
        self.git('add', 'file')
        Path('file').write_text('unstaged\n')
        data = json.loads(self.invoke('551'))
        self.assertEqual(data['changes_total'], 2)
        self.assertEqual([g['scope'] for g in data['diffs']], ['staged', 'unstaged'])
        self.assertEqual(self.invoke('51', '--staged').splitlines()[1:], ['staged +1 -0', 'A +1 -0 file'])

    def test_pathspecs_scope_status_history_patch_and_checks_from_the_root(self):
        Path('dir').mkdir()
        Path('dir/main.py').write_text('first\n')
        self.commit()
        first = self.git('rev-parse', 'HEAD').decode().strip()
        Path('other').write_text('elsewhere\n')
        self.commit()
        Path('dir/main.py').write_text('second\n')
        self.git('add', 'dir')
        Path('dir/main.py').write_text('third\n')
        Path('dir/new.py').touch()
        Path('other').write_text('outside  \n')
        only = ['dir', '-g', 'dir/*.py']
        text = self.invoke('51', '-p', *only)
        self.assertTrue(text.startswith('paths ["dir/*.py"]\n'))
        self.assertIn('+second', text)
        self.assertIn('+third', text)
        self.assertIn('?? dir/new.py', text)
        self.assertNotIn('outside', text)
        data = json.loads(self.invoke('551', '-f', '-l3', *only))
        self.assertEqual(data['pathspecs'], ['dir/*.py'])
        self.assertEqual(data['changes_total'], 2)
        self.assertEqual([row['sha'] for row in data['commits']], [first])
        self.assertIn('clean', self.invoke('51', '-g', 'absent'))
        self.assertIn('clean', self.invoke('51', '--range', 'HEAD~1..HEAD', *only))
        self.assertEqual(json.loads(self.invoke('550', *only))['pathspecs'], ['dir/*.py'])
        for code in ('50', '51', '550', '551'):
            with self.subTest(code=code):
                self.invoke(code, *only, '--pathspec', 'other', status=1)
                self.invoke(code, '-g', ':(exclude)other')
        self.invoke('51', '-g', 'dir', '--save', 'dir/main.py', native=False, status=2)
        self.assertEqual(Path('dir/main.py').read_text(), 'third\n')

    def test_history_tracks_the_reviewed_head_and_range(self):
        Path('file').write_text('first\n')
        self.commit()
        Path('file').write_text('second\n')
        self.git('commit', '-am', 'fix "α"')
        Path('file').write_text('third\n')
        self.commit()
        expected = self.invoke('542', '2')
        data = json.loads(self.invoke('551', '--log', '2'))
        self.assertEqual(data['commits'], json.loads(expected)['commits'])
        self.assertTrue(self.invoke('51', '-l2').endswith(self.invoke('42', '2')))
        args = ['--range', 'HEAD~2...HEAD~1', '-l', '5']
        entry, = json.loads(self.invoke('551', *args))['commits']
        self.assertEqual(entry['subject'], 'fix "α"')
        self.assertIn(entry['sha'] + ' fix "α"', self.invoke('51', '-p', *args))
        self.assertEqual(self.invoke('51', '-p', '--range', 'HEAD..HEAD'), 'HEAD..HEAD clean\n')
        self.assertEqual(json.loads(self.invoke('551', '-l1', '--range', 'HEAD..HEAD'))['commits'], [])
        head, prev = self.git('log', '-2', '--format=%H').decode().splitlines()
        self.assertEqual(self.invoke('51', '-f', '-l2'),
                         f'main@{head} clean\n@ snapshot\n{prev} fix "α"\n')
        self.assertEqual(self.invoke('42', '--full', '2'), f'{head} snapshot\n{prev} fix "α"\n')
        self.assertEqual(json.loads(self.invoke('542', '2', '-f'))['commits'],
                         json.loads(self.invoke('551', '-l2', '--full'))['commits'])
        self.assertEqual(self.invoke('51', '--full', '--range', 'HEAD..HEAD'), f'{head}..{head} clean\n')
        ranged = self.invoke('51', '-f', '--range', 'HEAD~1...HEAD', '-l1')
        self.assertTrue(ranged.startswith(f'{prev}...{head} check OK\n'))
        self.assertTrue(ranged.endswith('@ snapshot\n'))

    def test_three_states_and_exact_hunk_payload(self):
        Path('old file').write_text('one\ntwo\nthree\nfour\nfive\n')
        self.commit()
        self.git('mv', 'old file', 'new file')
        Path('new file').write_text('one\ntwo\nthree\nfour\nfive\nsix\n')
        self.git('add', 'new file')
        Path('new file').write_text('one\ntwo\nthree\nfour\nfive\nsix\n++ text\nno newline')
        Path('binary').write_bytes(b'\0\xff')
        self.git('add', 'binary')
        summary = self.invoke('51')
        self.assertIn('R +1 -0 old file -> new file', summary)
        self.assertIn('A binary binary', summary)
        self.assertIn('M +2 -0 new file', summary)
        text = self.invoke('51', '-p')
        self.assertIn('+++ text\n+no newline\n\\ No newline at end of file', text)
        self.assertNotIn('diff --git', text)
        data = json.loads(self.invoke('551', '-U0'))
        for group, flags in zip(data['diffs'], (['--cached'], [])):
            patch = self.git('diff', '--no-color', '--no-ext-diff', '--no-textconv', '--no-relative',
                             '-U0', '--submodule=short', *flags, '--')
            self.assertEqual(group['patch'].encode(), patch)
        self.commit()
        a = json.loads(self.invoke('551', '--range', 'HEAD~1...HEAD'))
        self.assertEqual(a['revisions']['head'], self.git('rev-parse', 'HEAD').decode().strip())
        self.assertEqual(a['diffs'][0]['files_total'], 2)
        self.assertEqual(self.invoke('51', '--range', 'HEAD..HEAD'), 'HEAD..HEAD clean\n')
        self.invoke('51', '--range', 'HEAD', status=2, native=False)

    def test_locations_report_changed_lines_on_each_side_without_patch_text(self):
        name = Path('driver.py')
        name.write_text('a\nb\nc\nd\ne\nf\ng\n')
        self.commit()
        self.git('config', 'diff.interHunkContext', '99')
        name.write_text('a\none\ntwo\nc\nd\ne\ng\n')
        self.git('add', '--', name)
        name.write_text('extra\na\none\ntwo\nc\nd\ne\n')
        text = self.invoke('51', '-L')
        self.assertIn('staged +2 -2\nM +2 -2 driver.py\n-2,6 +2-3\n', text)
        self.assertIn('unstaged +1 -1\nM +1 -1 driver.py\n-7 +1\n', text)
        self.assertNotIn('one', text)
        groups = json.loads(self.invoke('551', '--locations'))['diffs']
        self.assertEqual(groups[0]['files'][0]['lines'], {'old': [[2, 2], [6, 6]], 'new': [[2, 3]]})
        self.assertEqual(groups[1]['files'][0]['lines'], {'old': [[7, 7]], 'new': [[1, 1]]})
        self.assertNotIn('patch', groups[0])
        self.invoke('51', '-p', '-L', status=2, native=False)
        self.invoke('51', '-L', '-U0', status=2, native=False)

    def test_location_pages_renames_binary_empty_and_saved_ranges(self):
        self.assertEqual(self.invoke('51', '-L'), 'main@unborn clean\n')
        Path('from').write_text('a\nb\nc\nd\ne\n')
        Path('gone').write_text('one\ntwo\n')
        self.commit()
        self.git('mv', 'from', 'renamed')
        Path('renamed').write_text('a\nb\nc\nd\ne\nnew\n')
        Path('gone').unlink()
        Path('binary').write_bytes(b'binary\0')
        Path('empty').touch()
        Path('new\nname').write_text('diff --git a b\n@@ -400 +400 @@\nlast')
        self.commit()
        args = ('551', '--range', 'HEAD~1..HEAD', '-L')
        all_files = json.loads(self.invoke(*args))['diffs'][0]['files']
        rows = {f['path']: f['lines'] for f in all_files}
        self.assertEqual(rows, {
            'binary': None, 'empty': {'old': [], 'new': []},
            'renamed': {'old': [], 'new': [[6, 6]]}, 'gone': {'old': [[1, 2]], 'new': []},
            'new\nname': {'old': [], 'new': [[1, 3]]},
        })
        self.assertEqual(json.loads(self.invoke(*args, '-n1'))['diffs'][0]['files'], all_files[:1])
        self.invoke(*args, '-n1', '--save', 'result', native=False)
        self.assertEqual(json.loads(Path('result').read_text())['diffs'][0]['files'], all_files)
        self.assertIn('from -> renamed\n+6\n', self.invoke('51', *args[1:]))

    def test_symbol_review_uses_the_correct_copy_for_each_side(self):
        path = Path('src\nitem.py')
        path.write_text('class Client:\n    def read(self):\n        return 1\n\nflag = True\n')
        self.commit()
        path.write_text(path.read_text().replace('return 1', 'return 2'))
        self.git('add', '--', path)
        path.write_text(path.read_text().replace('def read', 'def get').replace('True', 'False'))
        text = self.invoke('51', '-S', native=False)
        self.assertIn('-3 +3 Client.read\n', text)
        self.assertIn('-2 Client.read\n', text)
        self.assertIn('+2 Client.get\n', text)
        self.assertIn('-5 +5 <module>\n', text)
        self.assertNotIn('return', text)
        data = json.loads(self.invoke('551', '--symbols', native=False))
        staged, work = [group['files'][0] for group in data['diffs']]
        self.assertEqual(staged['symbols'], [
            dict(name='Client.read', old=[[3, 3]], new=[[3, 3]])])
        self.assertEqual({s['name'] for s in work['symbols']}, {'Client.read', 'Client.get', None})
        self.assertEqual(work['lines'], {'old': [[2, 2], [5, 5]], 'new': [[2, 2], [5, 5]]})
        self.assertEqual(len(json.loads(self.invoke('551', '--staged', '-S', native=False))['diffs']), 1)
        self.invoke('51', '-S', '-p', status=2, native=False)

    def test_symbol_review_handles_added_nested_deleted_and_unparsed_files(self):
        Path('gone.py').write_text('def removed():\n    pass\n')
        Path('doc.md').write_text('note\n')
        self.commit()
        Path('new.py').write_text('def outer():\n    def inner():\n        return 3\n    return inner()\n')
        Path('gone.py').unlink()
        Path('broken.py').write_text('def broken(:\n')
        Path('doc.md').write_text('more\n')
        Path('image').write_bytes(b'data\0')
        self.commit()
        Path('new.py').write_text('def unrelated(): pass\n')
        args = ('-S', '--range', 'HEAD^...HEAD')
        text = self.invoke('51', *args, native=False)
        self.assertIn('-1-2 removed\n', text)
        self.assertIn('+1,4 outer\n', text)
        self.assertIn('+2-3 outer.inner\n', text)
        self.assertIn('+1 <unresolved>\n', text)
        self.assertNotIn('unrelated', text)
        data = json.loads(self.invoke('551', *args, '-n1', '--save', 'report', native=False))
        self.assertEqual(len(data['diffs'][0]['files']), 1)
        files = json.loads(Path('report').read_text())['diffs'][0]['files']
        rows = {f['path']: f for f in files}
        self.assertEqual(rows['broken.py']['symbols'][0]['unresolved'], True)
        self.assertNotIn('symbols', rows['doc.md'])
        self.assertIsNone(rows['image']['lines'])
        self.assertEqual(rows['new.py']['symbols'][1],
                         dict(name='outer.inner', old=[], new=[[2, 3]]))

    def test_symbol_review_omits_unreliable_names_and_preserves_whitespace_failure(self):
        Path('cr.py').write_bytes(b'def one(): pass\rdef two(): pass\n')
        Path('link.py').symlink_to('cr.py')
        Path('edited.py').write_text('def run():\n    return 1\n')
        self.git('add', '-A')
        Path('edited.py').write_text('def run():\n    return 2   \n')
        from unittest.mock import patch
        import cops_review
        def during_diff(*a, **kw):
            result = cops.read_diff(*a, **kw)
            if '--cached' not in a[1]:
                Path('edited.py').write_text('def unrelated():\n    return 3\n')
            return result
        with patch.object(cops_review, 'read_diff', during_diff):
            data = json.loads(self.invoke('551', '-S', status=1, native=False))
        staged, work = data['diffs']
        self.assertFalse(data['passed'])
        self.assertIn('trailing whitespace', work['diagnostics'])
        files = {r['path']: r for r in staged['files']}
        for path in ('cr.py', 'link.py'):
            self.assertEqual(files[path]['symbols'], [dict(name=None, old=[], new=[[1, 1]], unresolved=True)])
        self.assertEqual(work['files'][0]['symbols'], [
            dict(name='run', old=[[2, 2]], new=[]), dict(name=None, old=[], new=[[2, 2]], unresolved=True)])

    def test_symbol_review_does_not_decode_patch_text_as_source(self):
        Path('a.py').write_bytes(b'# coding: latin-1\ndef caf\xe9():\n    return 1\n')
        Path('b.py').write_bytes(b'def invalid():\n    return "\xff"\n')
        Path('c.txt').write_bytes(b'@@ -2 +4 @@\ndiff --git a/f b/f\nindex 123..456\n\xff\n')
        self.git('add', '-A')
        rows = json.loads(self.invoke('551', '-S', native=False))['diffs'][0]['files']
        self.assertEqual(rows[0]['symbols'][1], dict(name='café', old=[], new=[[2, 3]]))
        self.assertTrue(rows[1]['symbols'][0]['unresolved'])
        self.assertEqual(rows[2]['lines'], dict(old=[], new=[[1, 4]]))

    @unittest.skipUnless((ROOT / 'build/grammars').is_dir(), 'make parsers for non-Python sources')
    def test_symbol_review_of_a_renamed_file_from_a_subdirectory(self):
        Path('lib').mkdir()
        source = 'export class Client {\n    current(): number {\n        return 21\n    }\n}\n'
        Path('lib/old.ts').write_text(source)
        self.commit()
        self.git('mv', 'lib/old.ts', 'lib/revised name.ts')
        Path('lib/revised name.ts').write_text(source.replace('21', '22'))
        Path('other.py').write_text('def unrelated(): pass\n')
        self.git('add', '-A')
        args = ('--staged', '-g', 'lib', '-S')
        result = json.loads(self.invoke('551', *args, native=False))
        row, = result['diffs'][0]['files']
        self.assertEqual(row['old_path'], 'lib/old.ts')
        self.assertEqual(row['symbols'], [dict(name='Client.current', old=[[3, 3]], new=[[3, 3]])])
        if BINARY.exists():
            before = self.index()
            raw = subprocess.check_output([BINARY, 'repo', 'review', '--json', *args], cwd='lib', timeout=30)
            self.assertEqual(json.loads(raw), result)
            self.assertEqual(self.index(), before)

    def test_patch_boundaries_clipping_and_long_lines(self):
        for path in ('a', 'b', 'c'):
            Path(path).write_text('before\n')
        self.commit()
        Path('a').write_text('diff --git a/a b/a\n+++ line\n@@ hunk\n')
        Path('b').write_text('after\n')
        Path('c').write_text('🎨' * 3000 + '\n')
        first = self.invoke('51', '-n1', '-U', '1')
        self.assertIn('+diff --git a/a b/a\n++++ line\n+@@ hunk\n+2 files\n', first)
        self.assertNotIn('+after', first)
        data = json.loads(self.invoke('551', '-n1', '--patch'))
        self.assertEqual(len(data['diffs'][0]['files']), 1)
        self.assertEqual(data['diffs'][0]['patch'].encode(), self.git('diff', '-U2', '--'))

    def test_large_patch_is_read_once_and_clipping_keeps_exact_json(self):
        (self.repo / 'nested').mkdir()
        Path('a').write_text('before\n')
        Path('nested/large').write_text('before\n')
        self.commit()
        Path('a').write_text('first\n')
        Path('nested/large').write_text(''.join(f'row {i} {"🎶" * 10}\n' for i in range(3500)))
        expected = self.git('diff', '-U2', '--')
        self.assertGreater(len(expected), 65536)
        self.assertIn('+1 files', self.invoke('51', 'nested', '-n1', '-p'))
        data = json.loads(self.invoke('551', 'nested', '-n1', '-p'))
        self.assertEqual(data['diffs'][0]['patch'].encode(), expected)
        self.assertEqual(data['root'], str(self.repo))

    def test_large_status_and_numstat_keep_exact_totals_and_order(self):
        Path('root').write_text('ok\n')
        self.commit()
        sha = self.git('rev-parse', 'HEAD:root').strip()
        data = b''.join(b'100644 ' + sha + b'\t' + f'src/{i:04d}/{"x" * 90}.py\0'.encode()
                        for i in range(700))
        subprocess.run(['git', 'update-index', '-z', '--index-info'], input=data, check=True)
        self.assertGreater(len(self.git('status', '--porcelain=v2', '-z')), 65536)
        self.assertGreater(len(self.git('diff', '--cached', '--numstat', '-z')), 65536)
        self.assertIn('+697 files', self.invoke('51', '--staged', '-p', '-n3'))
        result = json.loads(self.invoke('551', '-n4'))
        self.assertEqual(result['changes_total'], 700)
        self.assertEqual([d['files_total'] for d in result['diffs']], [700, 700])
        self.assertEqual(len(result['changes']), 4)
        self.assertIn('700 files', self.invoke('50', '--staged', '--limit', '4'))
        self.assertEqual(json.loads(self.invoke('549', '--limit', '2'))['changes_total'], 700)
        self.assertEqual(len(json.loads(self.invoke('551', '--staged', '-n120'))['changes']), 120)
        self.assertEqual(len(json.loads(self.invoke('550', '--staged', '--limit', '120'))['diffs'][0]['files']), 120)
        self.assertEqual(len(json.loads(self.invoke('549', '--limit', '120'))['changes']), 120)

    def test_wide_patch_only_captures_displayed_files_but_checks_all(self):
        if not self.native:
            self.skipTest('requires native review')
        Path('root').write_text('ok\n')
        self.commit()
        sha = self.git('rev-parse', 'HEAD:root').strip()
        names = [':literal[*]', 'a\tb', *[f'module/file-{i:03d}' for i in range(300)]]
        data = b''.join(b'100644 ' + sha + b'\t' + name.encode() + b'\0' for name in names)
        subprocess.run(['git', 'update-index', '-z', '--index-info'], input=data, check=True)
        Path('zz').write_text('bad   \n')
        self.git('add', 'zz')
        Path('nested').mkdir()
        git = self.deps / 'git'
        binary = git.resolve()
        git.unlink()
        capture = self.base / 'patch'
        git.write_text(f'''#!/bin/sh
case " $* " in
    *" --unified="*) "{binary}" "$@" >"{capture}" || exit $?
        exec "{shutil.which('cat')}" "{capture}" ;;
esac
exec "{binary}" "$@"
''')
        git.chmod(0o700)
        short = self.invoke('51', 'nested', '--staged', '-p', '-n2', status=1)
        self.assertIn('zz:1: trailing whitespace', short)
        self.assertIn('+301 files', short)
        self.assertEqual(capture.read_bytes().count(b'diff --git '), 2)
        full = json.loads(self.invoke('551', '--staged', '-p', '-n2', status=1))
        self.assertEqual(full['diffs'][0]['patch'].count('diff --git '), 303)

    def test_review_status_codes_follow_diff_order_across_the_limit(self):
        Path('a').write_text('before\n')
        Path('z').write_text('last\n')
        self.commit()
        Path('a').write_text('updated\n')
        Path('z').rename('z renamed')
        self.git('add', '-A')
        Path('z renamed').write_text('extra\n')
        order = self.repo / '.git/order'
        order.write_text('z*\n')
        self.git('config', 'diff.orderFile', str(order))
        text = self.invoke('51', '-n1')
        self.assertIn('R +0 -0 z -> z renamed', text)
        self.assertIn('M +1 -1 z renamed', text)
        self.assertIn('+1 files', text)

    def test_diff_reads_leave_a_stale_index_untouched(self):
        Path('same').write_text('same\n')
        Path('changed').write_text('before\n')
        self.commit()
        self.git('config', 'diff.autoRefreshIndex', 'true')
        Path('changed').write_text('after\n')
        for stamp, command in enumerate(('32', '50', '51'), 100):
            with self.subTest(command=command):
                os.utime('same', (stamp, stamp))
                self.assertIn('changed', self.invoke(command))

    def test_diagnostic_limit_does_not_change_a_large_failed_check(self):
        Path('file').write_text('old\n')
        self.commit()
        Path('file').write_text('trailing space   \n' * 5200)
        self.assertGreater(len(self.git('diff', '--check', ok=False)), 65536)
        data = json.loads(self.invoke('551', '-n3', status=1))
        self.assertTrue(data['diffs'][0]['diagnostics_truncated'])
        self.assertIn('more diagnostics', self.invoke('51', '-n3', status=1))
        self.assertIn('additional diagnostics', self.invoke('50', '--limit', '2', status=1))

    def test_clean_review_and_range_invoke_only_required_git_commands(self):
        if not self.native:
            self.skipTest('requires native review')
        Path('a').write_text('x\n')
        self.commit()
        Path('a').write_text('y\n')
        self.commit()
        git = self.deps / 'git'
        binary = git.resolve()
        git.unlink()
        log = self.base / 'git-calls'
        git.write_text(f'#!/bin/sh\ncase "$3" in -c) echo "$5";; *) echo "$3";; esac >> "{log}"\n'
                       f'exec "{binary}" "$@"\n')
        git.chmod(0o700)
        self.invoke('51')
        self.assertEqual(log.read_text().splitlines(), ['status'])
        log.write_text('')
        self.invoke('51', '--range', 'HEAD~1...HEAD', '-p')
        self.assertEqual(log.read_text().splitlines(), ['rev-parse', 'diff', 'diff'])
        log.write_text('')
        self.invoke('51', '--range', 'HEAD..HEAD', '-p')
        self.assertEqual(log.read_text().splitlines(), ['rev-parse', 'diff'])

    def test_diagnostics_limits_and_private_full_save(self):
        Path('a').write_text('before\n')
        Path('b').write_text('before\n')
        self.commit()
        for name in ('a', 'b'):
            Path(name).write_text('bad   \n')
        text = self.invoke('51', '-n', '1', status=1)
        self.assertEqual(self.invoke('51', '-q', '-n', '1', status=1), text)
        self.assertIn('check FAILED', text)
        self.assertIn('trailing whitespace', text)
        self.assertIn('+1 files', text)
        summary = json.loads(self.invoke('551', '--limit', '1', status=1))
        self.assertTrue(summary['diffs'][0]['diagnostics_truncated'])
        dest = self.base / 'result'
        self.invoke('51', '--limit', '1', '--save', str(dest), status=1, native=False)
        saved = json.loads(dest.read_text())
        self.assertEqual(len(saved['changes']), 2)
        self.assertEqual(len(saved['diffs'][0]['files']), 2)
        self.assertEqual(dest.stat().st_mode & 0o777, 0o600)
        self.invoke('51', '--save', 'a', status=2, native=False)
        self.assertEqual(Path('a').read_text(), 'bad   \n')
        self.invoke('50', '--limit', '1', '--save', 'b', status=2, native=False)
        self.assertEqual(Path('b').read_text(), 'bad   \n')

    def test_unmerged_is_never_reported_clean(self):
        Path('conflict').write_text('original\n')
        self.commit()
        self.git('checkout', '-qb', 'other')
        Path('conflict').write_text('other\n')
        self.commit()
        self.git('checkout', '-q', 'main')
        Path('conflict').write_text('this\n')
        self.commit()
        self.git('merge', '--no-edit', 'other', ok=False)
        data = json.loads(self.invoke('551', '-p', status=1, native=False))
        self.assertFalse(data['passed'])
        self.assertFalse(data['clean'])
        self.assertEqual(data['conflicts'], ['conflict'])
        self.assertEqual(data['diffs'][1]['patch'].encode(), self.git('diff', '-U2', '--'))
        self.assertIn('diff --cc conflict', self.invoke('51', '-p', status=1, native=False))
        if self.native:
            p = subprocess.run([BINARY, '51'], capture_output=True, timeout=30)
            self.assertEqual(p.returncode, 1, p.stderr)
            self.assertIn(b'unmerged conflict', p.stdout)
