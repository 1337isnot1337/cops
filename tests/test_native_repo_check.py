"""CLI parity for a repository check and its per-operation timeout."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest


ROOT = Path(__file__).resolve().parents[1]
NATIVE = ROOT / 'build/cops'
PYTHON = ROOT / 'cops.py'


@unittest.skipUnless(NATIVE.is_file(), 'build the native CLI with make')
class NativeRepoCheck(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.repo = self.base / 'repo space'
        self.repo.mkdir()
        self.deps = self.base / 'deps'
        self.deps.mkdir()
        (self.deps / 'git').symlink_to(shutil.which('git'))
        self.env = {**os.environ, 'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': os.devnull,
                    'CODEX_HOME': str(self.base / 'config'), 'GIT_AUTHOR_NAME': 'Author', 'GIT_AUTHOR_EMAIL': 'author@example.invalid',
                    'GIT_COMMITTER_NAME': 'Author', 'GIT_COMMITTER_EMAIL': 'author@example.invalid'}
        self.git('init', '-q', '-b', 'main')

    def git(self, *args):
        return subprocess.check_output(['git', *args], cwd=self.repo, env=self.env)

    def compare(self, *args, direct=True, cwd=None):
        results = []
        for binary in (PYTHON, NATIVE):
            env = self.env.copy()
            if binary == NATIVE and direct:
                env['PATH'] = str(self.deps)
            p = subprocess.run([binary, *map(str, args)], cwd=cwd or self.repo, env=env, capture_output=True)
            results.append((p.returncode, p.stdout, p.stderr))
        self.assertEqual(*results, msg=str(args))
        return results[1]

    def test_unborn_staged_unstaged_paths_and_boundaries(self):
        (self.repo / 'untracked').write_text('bad whitespace  \n')
        self.compare('repo', 'check')
        self.assertEqual(self.compare(50, '-q'), (0, b'PASS 0 files\n', b''))
        self.compare('653', self.repo)
        for name in ('first', 'second'):
            (self.repo / name).write_text('one   \nsecond  \n')
        (self.repo / 'binary').write_bytes(b'\0abc')
        self.git('add', 'binary', 'first', 'second')
        (self.repo / 'first').write_text('changed\n')
        index = self.repo / '.git/index'
        stamp = index.stat().st_mtime_ns
        self.compare(50, self.repo)
        self.assertEqual(self.compare(153, self.repo), self.compare(153, self.repo, '--brief'))
        rc, text, _ = self.compare(50, '-q', '--limit', 1)
        self.assertEqual(rc, 1)
        self.assertIn(b'additional diagnostics', text)
        self.assertTrue(text.endswith(b'PASS unstaged 1 file +1 -2\n'))
        self.compare(50, '--limit', 1)
        rc, value, err = self.compare(550, '--limit', 2)
        self.assertEqual((rc, err), (1, b''))
        staged, unstaged = json.loads(value)['diffs']
        self.assertEqual(staged['files'][0], {'added': None, 'deleted': None, 'path': 'binary'})
        self.assertEqual((staged['files_total'], unstaged['files_total']), (3, 1))
        self.assertTrue(staged['diagnostics_truncated'])
        self.assertEqual(index.stat().st_mtime_ns, stamp)

    def test_rename_and_resolved_commit_ranges(self):
        old, new = 'first\nname', 'new\tname'
        (self.repo / old).write_text('original\n')
        self.git('add', '.')
        self.git('commit', '-qm', 'initial')
        self.git('branch', 'base')
        self.git('mv', old, new)
        self.git('commit', '-qm', 'rename')
        for value in ('base..HEAD', 'base...HEAD'):
            self.compare('repo', 'check', self.repo, '--range', value)
            rc, out, _ = self.compare(550, '--range', value)
            self.assertEqual(rc, 0)
            self.assertEqual(json.loads(out)['diffs'][0]['files'][0]['old_path'], old)
        for bad in ('base', 'missing..HEAD'):
            self.assertEqual(self.compare(50, '--range', bad, direct=False)[0], 2)

    def test_truncation_and_fallback_for_surrogateescaped_paths_and_save(self):
        path = self.repo / 'long'
        path.write_text('é' * 2300 + '  \n')
        self.git('add', '.')
        self.assertEqual(self.compare(550, '--staged', '--limit', 1)[0], 1)
        self.assertEqual(self.compare(550, '--staged')[0], 1)
        raw = os.fsencode(self.repo) + b'/non-utf8-\xff'
        with open(raw, 'wb') as target:
            target.write(b'text')
        self.git('add', '.')
        self.compare(653, direct=False)
        saved = self.base / 'out.json'
        self.compare(653, '--save', saved, direct=False)
        self.assertTrue(saved.is_file())

    def inspect_enabled(self):
        if '49' not in subprocess.check_output([NATIVE, '--native-ids'], text=True).split():
            self.skipTest('build repo inspect with Jansson')

    def test_inspect_instruction_order_rename_and_detached_worktrees(self):
        self.inspect_enabled()
        config = self.base / 'config'
        config.mkdir()
        self.env['CODEX_HOME'] = str(config)
        sub = self.repo / 'dir'
        sub.mkdir()
        (config / 'AGENTS.md').touch()
        for directory in (self.repo, sub):
            (directory / 'AGENTS.md').touch()
        (self.repo / 'AGENTS.override.md').touch()
        src = sub / 'old\nfile'
        src.write_text('one\n')
        self.git('add', '.')
        self.git('commit', '-qm', 'base')
        self.git('branch', '-m', 'café')
        wt = self.base / 'other tree'
        self.git('worktree', 'add', '-q', '--detach', str(wt), 'HEAD')
        self.git('worktree', 'lock', '--reason', 'in use', str(wt))
        self.compare(49, src)
        code, body, _ = self.compare(549, src)
        data = json.loads(body)
        self.assertTrue(data['clean'])
        local = [f for f in data['instruction_files'] if Path(f).is_relative_to(self.base)]
        self.assertEqual(local, [str(config / 'AGENTS.md'),
                          str(self.repo / 'AGENTS.override.md'), str(sub / 'AGENTS.md')])
        self.assertEqual(data['worktrees'][1]['locked'], 'in use')
        dest = sub / 'new\tfile'
        self.git('mv', str(src), str(dest))
        (self.repo / 'untracked').touch()
        linked = self.base / 'repo-link'
        linked.symlink_to(self.repo, target_is_directory=True)
        self.compare('repo', 'inspect', linked, '--limit', 1)
        code, body, _ = self.compare(549, linked / 'dir' / dest.name)
        changes = json.loads(body)['changes']
        self.assertEqual(len(changes), 2)
        rename, = [c for c in changes if 'original_path' in c]
        self.assertEqual(rename['original_path'], 'dir/old\nfile')
        self.compare(549, wt, '--limit', 1)
        self.env['CODEX_HOME'] = str(self.repo)
        self.compare(549, sub)  # Duplicate instruction locations appear only once.

    def test_inspect_unmerged_records_and_unborn_head(self):
        self.inspect_enabled()
        self.compare(49)
        self.compare(549)
        path = self.repo / 'conflict'
        path.write_text('base\n')
        self.git('add', '.')
        self.git('commit', '-qm', 'base')
        self.git('switch', '-qc', 'other')
        path.write_text('other\n')
        self.git('commit', '-qam', 'other')
        self.git('switch', '-q', 'main')
        path.write_text('main\n')
        self.git('commit', '-qam', 'main')
        merged = subprocess.run(['git', 'merge', '--no-edit', 'other'], cwd=self.repo,
                                env=self.env, capture_output=True)
        self.assertEqual(merged.returncode, 1)
        _, data, _ = self.compare(549)
        self.assertEqual(json.loads(data)['changes'], [{'status': 'UU', 'path': 'conflict'}])

    def test_timeout_is_shared_by_git_children_and_fallback(self):
        git = self.deps / 'git'
        git.unlink()
        git.write_text('#!/bin/sh\n/bin/sleep .12\nexec "$REAL_GIT" "$@"\n')
        git.chmod(0o700)
        env = {**self.env, 'REAL_GIT': shutil.which('git'), 'PATH': str(self.deps)}
        started = time.monotonic()
        result = subprocess.run([NATIVE, '50', '--timeout', '.30'], cwd=self.repo,
                                env=env, capture_output=True, timeout=3)
        self.assertLess(time.monotonic() - started, 1)
        self.assertEqual((result.returncode, result.stdout), (124, b''))
        self.assertIn(b'timed out after', result.stderr)
        # Force a late encoding fallback by adding a filename Python decodes with surrogateescape.
        with open(os.fsencode(self.repo) + b'/\xff', 'wb') as target:
            target.write(b'one')
        self.git('add', '.')
        (self.deps / 'python3').symlink_to(shutil.which('python3'))
        result = subprocess.run([NATIVE, '653', '--timeout', '.55'], cwd=self.repo,
                                env=env, capture_output=True, timeout=3)
        self.assertEqual((result.returncode, result.stdout), (124, b''))
