"""Exercise real Git locally, with no commits or model."""
import os
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from tests.git_fixture import GitFixture
from tools.checked_patch import ProposalWriteError, apply_proposal, retry_proposal


def proposal(body):
    return ('*** Begin Patch\n' + body + '\n*** End Patch\n').encode()


class ProposalTests(GitFixture):
    original = b'one\ntwo\ntwo\nthree\n'
    files = {'src': original}

    def setUp(self):
        super().setUp()
        self.enterContext(patch.dict(os.environ, self.env, clear=True))
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(self.root)
        self.src = Path('src')

    def git(self, *args):
        return subprocess.run(['git', *args], check=True, capture_output=True).stdout

    def test_multiple_hunks_add_and_repair_without_staging(self):
        update = '*** Update File: src\n@@\n one\n+insert\n@@\n-two\n three'
        add = '*** Add File: tests/new 日.py\n+print("café")\n+\n+# last'
        reply = b'One change.\n\n' + proposal(update + '\n' + add)
        index = self.git('ls-files', '--stage')
        self.assertEqual(apply_proposal(reply.replace(b'\n', b'\r\n')), 'One change.')
        self.assertEqual(self.src.read_bytes(), b'one\ninsert\ntwo\nthree\n')
        new = Path('tests/new 日.py')
        self.assertEqual(new.read_bytes(), 'print("café")\n\n# last\n'.encode())
        self.assertEqual(apply_proposal(proposal('*** Update File: tests/new 日.py\n@@\n-# last\n+# ok')), '')
        self.assertTrue(new.read_bytes().endswith(b'# ok\n'))
        self.assertEqual(self.git('ls-files', '--stage'), index)

    def test_reuse_requires_complete_previous_sections_and_rechecks_each_edit(self):
        update = '*** Update File: src\n@@\n-missing\n+first'
        new = '*** Add File: other\n+contents'
        prior = proposal(new + '\n' + update)
        reuse = '*** Reuse Edit: other'
        for old, body in [(b'', reuse), (prior, reuse + '\n+extra'), (prior, reuse + '\n' + new),
                          (prior, reuse + '\n*** Reuse Edit: src'), (prior, '*** Reuse Edit: absent'),
                          (prior[:-2], reuse), (proposal(reuse + '\n' + update), reuse),
                          (proposal(new + 'x' * 65536 + '\n' + update), reuse),
                          (prior, reuse + '\n*** Add File: x\n+' + 'y' * 262100)]:
            with self.subTest(lengths=(len(old), len(body))), self.assertRaises(ValueError):
                apply_proposal(proposal(body), previous=old)
            self.assertFalse(Path('other').exists())
            self.assertEqual(self.src.read_bytes(), self.original)

    def test_extra_prose_does_not_enable_ambiguous_or_unbounded_reuse(self):
        patch = proposal('*** Add File: a\n+one\n*** Add File: b\n+two')
        for reply in (b'notes\n- more\n' + patch, patch + b'notes\n'):
            with self.assertRaises(ValueError):
                apply_proposal(reply)
            self.assertEqual(retry_proposal(reply, b''), (patch.rstrip(), True))
        for reply in (patch + patch, patch + b'*** Add File: c\n+gone', b'```diff\n' + patch,
                      patch + b'+missed', b'notes\n-removed\n' + patch,
                      patch + b'x' * 65536, patch + b'\0', patch[:-18] + b'notes',
                      proposal('*** Add File: a\n+one') + b'notes'):
            with self.subTest(size=len(reply)):
                self.assertEqual(retry_proposal(reply, b''), (reply, False))
        self.assertFalse(Path('a').exists())
        self.assertFalse(Path('b').exists())

    def test_missing_opener_needs_explicit_reuse_and_a_complete_end(self):
        reply = b'*** New File: a\nfirst\n*** End File\n*** Update File: src\n@@\n-one\n+changed\n*** End Patch\n'
        with self.assertRaisesRegex(ValueError, 'Begin Patch'):
            apply_proposal(reply)
        patch, reuse = retry_proposal(reply, b'')
        self.assertTrue(reuse)
        self.assertFalse(Path('a').exists())
        apply_proposal(proposal('*** Reuse Edit: a'), previous=patch)
        self.assertEqual(Path('a').read_bytes(), b'first\n')
        self.assertEqual(self.src.read_bytes(), self.original)
        for bad in (reply[:-4], reply + b'notes', b'notes\n' + reply, reply + reply,
                    reply.replace(b'*** End File\n', b''), reply.replace(b'first', b'x' * 65440)):
            self.assertEqual(retry_proposal(bad, b''), (bad, False))

    def test_literal_file_preserves_indentation_plus_blank_lines_and_directives(self):
        text = '+value\n\n\tindent\n@@\n---\n🎹\n'
        literal = '*** New File: example.txt\n' + text + '*** End File'
        update = '*** Update File: src\n@@\n-one\n+first'
        apply_proposal(proposal(literal + '\n' + update).replace(b'\n', b'\r\n'))
        self.assertEqual(Path('example.txt').read_bytes(), text.encode())
        self.assertEqual(self.src.read_bytes(), self.original.replace(b'one', b'first'))

    def test_missing_literal_ends_can_only_be_reused_on_an_explicit_retry(self):
        body = ('*** New File: a\nfirst\n\n+literal\n'
                '*** Update File: src\n@@\n-one\n+fixed\n*** New File: b\nlast')
        reply = proposal(body).replace(b'\n', b'\r\n')
        with self.assertRaisesRegex(ValueError, 'expected .* End File'):
            apply_proposal(reply)
        patch, reuse = retry_proposal(reply, b'')
        self.assertTrue(reuse)
        self.assertIn(b'+literal\n*** End File\n*** Update File: src', patch)
        self.assertIn(b'last\n*** End File\n*** End Patch', patch)
        self.assertFalse(Path('a').exists())
        self.assertFalse(Path('b').exists())
        self.assertEqual(self.src.read_bytes(), self.original)
        apply_proposal(proposal('*** Reuse Edit: b\n*** Reuse Edit: a'), previous=patch)
        self.assertEqual(Path('a').read_bytes(), b'first\n\n+literal\n')
        self.assertEqual(Path('b').read_bytes(), b'last\n')
        self.assertEqual(self.src.read_bytes(), self.original)

    def test_retry_does_not_guess_across_mixed_or_partial_literal_sections(self):
        raw = proposal('*** New File: a\ncontent\n*** New File: b\nlast')
        for bad in (raw[:-5], raw + b'notes\n', b'notes\n' + raw, raw + raw, raw.replace(b'last', b'\0'),
                    raw.replace(b'content\n', b''), raw.replace(b'content', b'*** Unknown: path'),
                    raw.replace(b'content', b'content\n*** End File'), raw.replace(b'last', b'x' * 65480),
                    raw.replace(b'File: b', b'File: a'), raw.replace(b'content', b'*** Reuse Edit: src'),
                    raw.replace(b'content', b'  ```patch'), raw.replace(b'content', b'~~~')):
            with self.subTest(reply=bad[:80]):
                self.assertEqual(retry_proposal(bad, b''), (bad, False))
        self.assertEqual(retry_proposal(raw, proposal('*** Add File: x\n+one')), (raw, False))

    def test_literal_file_requires_a_terminator_and_rejects_nested_sections(self):
        start = '*** New File: example.txt\n'
        for body in ('unfinished', '*** End File', 'text\n*** End File\nstray',
                     'text\n*** Update File: src\n@@\n-one\n+changed\n*** End File',
                     'text\n*** End File\n*** Add File: example.txt\n+extra'):
            with self.subTest(body=body), self.assertRaises(ValueError):
                apply_proposal(proposal(start + body))
            self.assertFalse(Path('example.txt').exists())
            self.assertEqual(self.src.read_bytes(), self.original)

    def test_git_checkout_endings_for_new_and_updated_files(self):
        self.git('config', 'core.eol', 'crlf')
        Path('.gitattributes').write_bytes(b'* text=auto\n*.cmd text eol=crlf\n*.raw -text eol=crlf\n')
        self.src.write_bytes(b'one\r\ntwo\r\n')
        self.git('add', '.gitattributes', 'src')
        index = self.git('ls-files', '--stage')
        apply_proposal(proposal('*** Update File: src\n@@\n-one\n+first\n'
                                '*** Add File: demo.txt\n+hello\n'
                                '*** Add File: run 日.cmd\n+echo hello\n+exit /b 0\n'
                                '*** Add File: sample.raw\n+plain'))
        self.assertEqual(self.src.read_bytes(), b'first\r\ntwo\r\n')
        self.assertEqual(Path('demo.txt').read_bytes(), b'hello\n')
        self.assertEqual(Path('run 日.cmd').read_bytes(), b'echo hello\r\nexit /b 0\r\n')
        self.assertEqual(Path('sample.raw').read_bytes(), b'plain\n')
        self.assertEqual(self.git('ls-files', '--stage'), index)

    def test_unsupported_checkout_encoding_or_eol_conflict_precedes_writes(self):
        for policy, reason in [(b'*.cmd text working-tree-encoding=UTF-16', 'encoding'),
                               (b'src text eol=crlf', 'line endings')]:
            Path('.gitattributes').write_bytes(policy + b'\n')
            with self.subTest(policy=policy):
                with self.assertRaisesRegex(ValueError, reason) as caught:
                    apply_proposal(proposal('*** Update File: src\n@@\n-one\n+first\n'
                                            '*** Add File: demo.cmd\n+echo hello'))
                self.assertNotIsInstance(caught.exception, ProposalWriteError)
                self.assertEqual(self.src.read_bytes(), self.original)
                self.assertFalse(Path('demo.cmd').exists())

    def test_blank_context_line_is_one_space(self):
        self.src.write_bytes(b'one\n\none\n')
        apply_proposal(proposal('*** Update File: src\n@@\n one\n \n-one\n+last'))
        self.assertEqual(self.src.read_bytes(), b'one\n\nlast\n')

    def test_hunk_without_an_edit_or_anchor_gives_distinct_repairs(self):
        update = '*** Update File: src\n@@\n-one\n+first\n@@'
        for extra, message in (
                ('', 'empty hunk'),
                ('\n+last', 'include an exact context line')):
            with self.subTest(extra=extra):
                with self.assertRaisesRegex(ValueError, 'src hunk 2: ' + message):
                    apply_proposal(proposal(update + extra))
                self.assertEqual(self.src.read_bytes(), self.original)

    def test_unchanged_hunks_can_anchor_a_real_edit_in_the_same_file(self):
        for end in (' three', '-three\n+three', '+three\n-three'):
            with self.subTest(end=end):
                self.src.write_bytes(b'one\r\ntwo\r\nthree')
                patch = '*** Update File: src\n@@\n one\n@@\n' + end + '\n@@\n-two\n+second'
                apply_proposal(proposal(patch))
                self.assertEqual(self.src.read_bytes(), b'one\r\nsecond\r\nthree')

    def test_unchanged_hunks_still_require_a_unique_match_and_a_changed_file(self):
        start = '*** Add File: other\n+text\n*** Update File: src\n@@\n'
        for hunks, message in (
                (' one\n@@\n-three\n+three', 'no change'),
                ('-one\n+first\n@@\n missing', 'missing exact'),
                ('-one\n+first\n@@\n two', 'ambiguous'),
                ('-one\n+first\n@@\n one', 'overlapping')):
            with self.subTest(hunks=hunks):
                with self.assertRaisesRegex(ValueError, message):
                    apply_proposal(proposal(start + hunks))
                self.assertEqual(self.src.read_bytes(), self.original)
                self.assertFalse(Path('other').exists())

    def test_missing_prefix_names_first_bad_line_without_quoting_content(self):
        update = '*** Update File: src\n@@\n-one\n+first'
        for extra, message in (
                ('@@\n-three\n+last\n\n+more', 'src hunk 2 blank line 3: prefix'),
                ('@@\n-three\nprivate content\n\n+more', 'src hunk 2 line 2: prefix'),
                ('*** Add File: new\n+first\n\n+more', 'new line 2: prefix')):
            with self.subTest(extra=extra):
                with self.assertRaisesRegex(ValueError, message) as caught:
                    apply_proposal(proposal(update + '\n' + extra))
                self.assertNotIn('private content', str(caught.exception))
                self.assertEqual(self.src.read_bytes(), self.original)
                self.assertFalse(Path('new').exists())

    @unittest.skipIf(os.name == 'nt', 'POSIX mode bits')
    def test_special_permissions_rejected(self):
        self.src.chmod(0o2750)
        with self.assertRaisesRegex(ValueError, 'special file permissions'):
            apply_proposal(proposal('*** Update File: src\n@@\n-one\n+first'))
        self.assertEqual(self.src.read_bytes(), self.original)

    def test_changed_output_is_a_nonretryable_application_error(self):
        run = subprocess.run

        def altered(args, **kwargs):
            result = run(args, **kwargs)
            if 'apply' in args and '--check' not in args:
                self.src.write_bytes(b'altered\n')
            return result

        with patch.object(subprocess, 'run', altered), self.assertRaisesRegex(ProposalWriteError, 'contents differ'):
            apply_proposal(proposal('*** Update File: src\n@@\n-one\n+first'))
        self.assertEqual(self.src.read_bytes(), b'altered\n')

    def test_new_ignored_files_are_not_reported_as_success(self):
        with self.assertRaisesRegex(ProposalWriteError, 'ignored path'):
            apply_proposal(proposal('*** Add File: .gitignore\n+hidden\n*** Add File: hidden\n+bad'))

    def test_repair_must_not_hide_earlier_edits(self):
        apply_proposal(proposal('*** Add File: earlier\n+keep'))
        apply_proposal(proposal('*** Add File: .gitignore\n+other'))
        with self.assertRaisesRegex(ProposalWriteError, 'ignored path'):
            apply_proposal(proposal('*** Update File: .gitignore\n@@\n other\n+earlier'))

    def test_skip_worktree_and_assume_unchanged_are_rejected(self):
        for flag in ['assume-unchanged', 'skip-worktree']:
            self.git('update-index', '--' + flag, 'src')
            with self.subTest(flag=flag), self.assertRaisesRegex(ValueError, 'hidden'):
                apply_proposal(proposal('*** Update File: src\n@@\n-one\n+first'))
            self.git('update-index', '--no-' + flag, 'src')
            self.assertEqual(self.src.read_bytes(), self.original)

    def test_reversed_edits_use_original_lines_and_preserve_the_last_ending(self):
        for eol in (b'\n', b'\r\n'):
            self.src.write_bytes(eol.join([b'one', b'two', b'three']))
            apply_proposal(proposal('*** Update File: src\n@@\n-three\n@@\n-two\n+three\n@@\n-one\n+two'))
            self.assertEqual(self.src.read_bytes(), b'two' + eol + b'three' + eol)

    def test_reversed_edits_still_reject_partial_overlap_and_ambiguous_lines(self):
        for hunks in ('@@\n-two\n three\n@@\n one\n two\n-two', '@@\n-three\n+last\n@@\n-two\n+second'):
            with self.subTest(hunks=hunks), self.assertRaises(ValueError):
                apply_proposal(proposal('*** Add File: new\n+content\n*** Update File: src\n' + hunks))
            self.assertFalse(Path('new').exists())
            self.assertEqual(self.src.read_bytes(), self.original)

    def test_delete_unterminated_line_preserves_previous_eol(self):
        for eol in [b'\n', b'\r\n']:
            self.src.write_bytes(b'first' + eol + b'last')
            apply_proposal(proposal('*** Update File: src\n@@\n first\n-last'))
            self.assertEqual(self.src.read_bytes(), b'first' + eol)

    def test_mode_endings_and_point_edit_in_large_file(self):
        for eol in [b'\r\n', b'\n']:
            for final in (eol, b''):
                with self.subTest(eol=eol, final=final):
                    original = (b'line' + eol) * 2048 + b'point' + eol + b'end' + final
                    self.src.write_bytes(original)
                    if os.name != 'nt':
                        self.src.chmod(0o750)
                    mode = self.src.stat().st_mode
                    apply_proposal(proposal('*** Update File: src\n@@\n-point\n+new\n@@\n-end\n+last'))
                    self.assertEqual(self.src.read_bytes(), original.replace(b'point', b'new').replace(b'end', b'last'))
                    self.assertEqual(self.src.stat().st_mode, mode)

    def test_invalid_or_truncated_replies_do_not_apply(self):
        good = proposal('*** Update File: src\n@@\n-one\n+first')
        for bad in (good[:-8], good + b'extra', good + good, good.replace(b'@@', b'@@ -1,55 +1 @@'),
                    good.replace(b'-one', b'one'), good.replace(b'first', b'one'),
                    good.replace(b'-one\n', b''), good.replace(b'-one', b'-two'),
                    good.replace(b'-one', b'-on'), good.replace(b'-one', b'-missing'),
                    good.replace(b'first', b'first\n@@\n-one\n+other'),
                    good.replace(b'first', b'first\n*** Update File: src\n@@\n-three\n+other'),
                    proposal('*** Add File: new\n+ok\n*** Update File: src\n@@\n-nope\n+other')):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                apply_proposal(bad)
            self.assertEqual(self.src.read_bytes(), self.original)
            self.assertFalse(Path('new').exists())

    def test_path_collisions_are_rejected_before_writing(self):
        for first, second in [('a', 'a/b'), ('a/b', 'a'), ('foo', 'FOO'), ('new', 'src/child')]:
            with self.subTest(paths=(first, second)), self.assertRaises(ValueError):
                apply_proposal(proposal(f'*** Add File: {first}\n+ok\n*** Add File: {second}\n+other'))
            self.assertFalse(Path(first).exists())

    def test_paths_ignored_targets_and_symlinks(self):
        Path('.gitignore').write_text('ignored\n')
        for name in ('/bad', '../bad', 'a/../bad', 'c:bad', 'bad\\name', '.Git/config',
                     'src', 'ignored', 'a//b', 'bad\x00name', 'bad\tname'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                apply_proposal(proposal('*** Add File: ' + name + '\n+bad'))
        self.assertEqual(self.src.read_bytes(), self.original)
        self.assertFalse(Path('ignored').exists())
        if os.name != 'nt':
            Path('redirect').symlink_to('.')
            with self.assertRaisesRegex(ValueError, 'symlink'):
                apply_proposal(proposal('*** Add File: redirect/new\n+bad'))
            self.assertFalse(Path('new').exists())

    def test_mixed_endings_and_binary_rejected(self):
        for data in (b'one\r\nother\n', b'one\n\x00', b'one\n\xff'):
            self.src.write_bytes(data)
            with self.assertRaises(ValueError):
                apply_proposal(proposal('*** Update File: src\n@@\n-one\n+first'))
            self.assertEqual(self.src.read_bytes(), data)
