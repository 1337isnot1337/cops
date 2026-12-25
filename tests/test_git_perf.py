"""Keep plain commit-files reads to one Git process without widening the revision."""
from pathlib import Path
import json
import shlex
import shutil
import subprocess
import sys
import unittest

from git_fixture import GitFixture


ROOT = Path(__file__).resolve().parents[1]
NATIVE = ROOT / 'build' / 'cops'


@unittest.skipUnless(NATIVE.is_file(), 'build the native CLI with make')
class CommitFiles(GitFixture):
    files = {'kept': b'one\n', 'old name': b'a\nb\nc\nd\n'}
    commit = 'first'

    def setUp(self):
        super().setUp()
        self.git('tag', 'base')
        self.git('mv', 'old name', 'new\tname')
        self.git('commit', '-qm', 'second')
        self.git('tag', '-am', 'annotated', 'v1')
        self.git('checkout', '-qb', 'side', 'base')
        (self.root / 'kept').write_bytes(b'two\n')
        self.git('commit', '-qam', 'third')
        self.git('merge', '-q', '--no-ff', '-m', 'merged', 'v1')
        self.calls = self.root / '.git' / 'calls'
        folder = self.root / '.git' / 'wrapper'
        folder.mkdir()
        wrapper = folder / 'git'
        wrapper.write_text('#!/bin/sh\nprintf "%s\\n" "$1" >> {}\nexec {} "$@"\n'.format(
            shlex.quote(str(self.calls)), shlex.quote(shutil.which('git'))))
        wrapper.chmod(0o700)
        self.env['PATH'] = f'{folder}:{self.env["PATH"]}'

    def git(self, *args):
        subprocess.run(['git', '-c', 'maintenance.auto=false', '-c', 'user.name=Tester',
                        '-c', 'user.email=tests@example.org', *args],
                       cwd=self.root, env=self.git_env, check=True, capture_output=True, timeout=30)

    def read(self, *command):
        self.calls.write_text('')
        p = subprocess.run(command, cwd=self.root, env=self.env, capture_output=True, timeout=30)
        return (p.returncode, p.stdout, p.stderr), self.calls.read_text().split()

    def compare(self, code, *refs):
        expected, _ = self.read(sys.executable, ROOT / 'cops.py', code, *refs)
        result, calls = self.read(NATIVE, code, *refs)
        self.assertEqual(result, expected)
        return result, calls

    def test_plain_revisions_use_one_git_process(self):
        for refs in [(), ('HEAD',), ('v1',), ('base',), ('HEAD^2',), ('HEAD~1',), ('@{0}',),
                     ('HEAD^{/second}',), ('v1^{commit}',)]:
            for code in ('40', '540'):
                with self.subTest(refs=refs, code=code):
                    result, calls = self.compare(code, *refs)
                    self.assertEqual((result[0], result[2]), (0, b''))
                    self.assertEqual(calls, ['show'])
        self.assertEqual(json.loads(self.compare('540', 'v1')[0][1]), {'paths': ['new\tname']})

    def test_ranges_never_reach_show(self):
        for ref in ('base..HEAD', 'base...HEAD', 'base..', ':/first..HEAD', 'HEAD^{/first}..HEAD',
                    'HEAD^@', 'HEAD^!', 'HEAD^-', 'HEAD^-1'):
            with self.subTest(ref=ref):
                result, calls = self.compare('40', ref)
                self.assertEqual(result[:2], (2, b''))
                self.assertNotIn('show', calls)

    def test_other_objects_and_exclusions_keep_the_reference_result(self):
        for ref in ('^HEAD', 'missing', 'HEAD^{tree}', 'HEAD:kept', ':kept', ':/first', 'HEAD^9'):
            for code in ('40', '540'):
                with self.subTest(ref=ref, code=code):
                    self.compare(code, ref)


if __name__ == '__main__':
    unittest.main()
