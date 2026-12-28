import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
BINARY = ROOT / 'build/cops-context'


@unittest.skipUnless(BINARY.is_file(), 'build the optional context formatter')
class ContextOutput(unittest.TestCase):
    def run_tool(self, args, data=b'', cwd=None):
        return subprocess.run([BINARY, *args], input=data, capture_output=True, cwd=cwd)

    @unittest.skipUnless(shutil.which('make'), 'requires make')
    def test_install_keeps_occupied_names_and_accepts_its_own_link(self):
        with tempfile.TemporaryDirectory() as tmp:
            bindir = pathlib.Path(tmp) / 'agent bin'
            command = ['make', '-s', 'install-context', f'BINDIR={bindir}']
            link = bindir / 'g'
            link.mkdir(parents=True)
            self.assertNotEqual(subprocess.run(command, cwd=ROOT, capture_output=True).returncode, 0)
            link.rmdir()  # A plain ln -s could have put an extra file in this directory.
            link.write_text('existing command')
            self.assertNotEqual(subprocess.run(command, cwd=ROOT, capture_output=True).returncode, 0)
            self.assertEqual(link.read_text(), 'existing command')
            link.unlink()
            for _ in range(2):
                subprocess.run(command, cwd=ROOT, check=True)
                self.assertTrue(link.is_symlink() and link.samefile(BINARY))

    def test_sparse_matches_keep_line_numbers_and_restore_exact_bytes(self):
        path = b'@@src/long folder/stream\treader.py:'
        rows = [b'7:read("a/b")\r\n', b'19:@@literal\n', b'20:\x00\xff\n', b'427:missing LF']
        raw = b''.join(path + row for row in rows)
        packed = self.run_tool(['--pack'], raw)
        expected = b'@@4\t' + path + b'\n' + rows[0] + rows[1] + b':\x00\xff\n' + rows[3]
        self.assertEqual((packed.returncode, packed.stdout), (0, expected))
        decoded = self.run_tool(['--unpack'], packed.stdout)
        self.assertEqual((decoded.returncode, decoded.stdout), (0, raw))

    def test_repeated_numbered_hits_keep_all_locations_and_literal_bytes(self):
        prefix = b'lib/signals/reader.c:'
        same = b'    return event->next;\x00\xff\r\n'
        hits = [(1, same), (4, same), (7, same), (8, b'@@7:body\n'),
                (10, same), (13, same), (15, same.rstrip())]
        raw = b''.join(prefix + b'%d:' % n + row for n, row in hits)
        result = self.run_tool(['--pack'], raw)
        self.assertEqual(result.stdout, b'@@7\t' + prefix + b'\n1,4,7:' + same +
                         b':@@7:body\n10,13:' + same + b'15:' + same.rstrip())
        restored = self.run_tool(['--unpack'], result.stdout)
        self.assertEqual((restored.returncode, restored.stdout), (0, raw))
        for rows in (b'1,:x\n', b',2:x\n', b'1,1:x\n', b'2,1:x\n', b'1,2,3:x\n',
                     b'1,4294967296:x\n', b'1,02:x\n', b'1,2:no lf', b'1,2:' + b'x' * 32768 + b'\n'):
            self.assertEqual(self.run_tool(['--unpack'], b'@@2\t' + prefix + b'\n' + rows).returncode, 2)

    def test_equal_sparse_hits_can_include_adjacent_lines_and_short_statements(self):
        prefix = b'lib/signals/reader.c:'
        hits = [(1, b'    return event->next;\n'), (2, b'    return event->next;\n'),
                (7, b'    break;\n'), (11, b'    break;\n'), (12, b'    continue;\n')]
        raw = b''.join(prefix + b'%d:' % n + body for n, body in hits)
        result = self.run_tool(['--pack'], raw)
        self.assertEqual(result.stdout, b'@@5\t' + prefix +
                         b'\n1,2:    return event->next;\n7,11:    break;\n:    continue;\n')
        self.assertEqual(self.run_tool(['--unpack'], result.stdout).stdout, raw)

    def test_sparse_code_prefix_is_local_and_keeps_opaque_tails(self):
        path = b'code/long_test_name.py:'
        start = b'    self.assertEqual('
        tails = [b'alpha, 1)\n', b'beta, 2)\r\n', b'@@9:literal\n', b'\0\xff\n', b'*5\tend*']
        numbers = (7, 8, 40, 53, 54)
        raw = path + b'2:other()\n' + b''.join(path + b'%d:' % n + start + tail
                                               for n, tail in zip(numbers, tails))
        packed = (b'@@6\t' + path + b'\n2:other()\n*5\t' + start + b'*\n' +
                  b''.join(label + tail for label, tail in zip((b'7:', b':', b'40:', b'53:', b':'), tails)))
        result = self.run_tool(['--pack'], raw)
        self.assertEqual((result.returncode, result.stdout), (0, packed))
        decoded = self.run_tool(['--unpack'], packed)
        self.assertEqual((decoded.returncode, decoded.stdout), (0, raw))

    def test_sparse_prefix_rejects_bad_counts_and_limits_expansion(self):
        frame = b'@@4\tlib.c:\n'
        rows = b'1:a\n2:b\n3:c\n4:d\n'
        for header in (b'*0\tabc*\n', b'*1\tabc*\n', b'*5\tabc*\n', b'*4\t*\n', b'*4\tabc\n',
                       b'*4\tabs*cd*\n', b'*4\tbad\0*\n', b'*4\t' + b'x' * 129 + b'*\n'):
            self.assertEqual(self.run_tool(['--unpack'], frame + header + rows).returncode, 2, header)
        prefix = b'*4\tshared_code(*\n'
        for remaining in (prefix + rows, b'1,2:a\n3:c\n4:d\n', rows[:-4],
                          rows[:-4] + b'4:' + b'x' * 65470 + b'\n'):
            self.assertEqual(self.run_tool(['--unpack'], frame + prefix + remaining).returncode, 2)

    def test_single_file_shares_numbered_bodies_without_a_filename(self):
        template = b'        self.assertEqual('
        raw = b''.join(b'%d:' % (i * 3) + template + b'%d, result)\n' % i for i in range(1, 9))
        raw += b'28:    value = get_default_value()\n40:    value = get_default_value()\n'
        packed = self.run_tool(['--pack'], raw).stdout
        self.assertTrue(packed.startswith(b'@@10\t\n*8\t' + template + b'*\n'))
        self.assertTrue(packed.endswith(b'28,40:    value = get_default_value()\n'))
        self.assertEqual(self.run_tool(['--unpack'], packed).stdout, raw)
        for malformed in (b'@@2\t\n:a\n:b\n', b'@@2\t\n3:a\n', b'@@2\t\n1,3:a'):
            self.assertEqual(self.run_tool(['--unpack'], malformed).returncode, 2)

    def test_single_file_with_unrelated_hits_keeps_contiguous_ranges(self):
        divider = b'-' * 64 + b'\n'
        pair = b'1:' + divider + b'7:' + divider
        self.assertEqual(self.run_tool(['--pack'], pair).stdout, pair)
        first = b''.join(b'%d:item %d\n' % (i, i) for i in range(101, 121))
        last = b'180:short\n230:note\n'
        packed = self.run_tool(['--pack'], first + last).stdout
        self.assertEqual(packed, self.run_tool(['--pack'], first).stdout + last)
        self.assertEqual(self.run_tool(['--unpack'], packed).stdout, first + last)
        # An earlier gap should not split this six-line run at row 64.
        prefix = b''.join(b'%d:x%d\n' % (2 * i, i) for i in range(1, 62))
        run = b''.join(b'%d:y%d\n' % (i, i) for i in range(725, 731))
        self.assertEqual(self.run_tool(['--pack'], prefix + run).stdout,
                         prefix + self.run_tool(['--pack'], run).stdout)

    def test_identical_numbered_runs_need_one_literal_body(self):
        for path in (b'', b'src/reader.c'):
            lead = path + b':' if path else b''
            body = b'@@13:literal\x00\xff\r\n'
            raw = b''.join(lead + b'%d:' % n + body for n in range(11, 75))
            packed = b'@@11-74:=\t' + path + b'\n' + body
            self.assertEqual(self.run_tool(['--pack'], raw).stdout, packed)
            for stream in (packed, b'@@11-74:*\t' + path + b'\n' + body * 64):
                result = self.run_tool(['--unpack'], stream)
                self.assertEqual((result.returncode, result.stdout), (0, raw))
            partial = self.run_tool(['--pack'], raw[:-1]).stdout
            self.assertNotIn(b':=\t', partial)
            self.assertEqual(self.run_tool(['--unpack'], partial).stdout, raw[:-1])
        for data in (b'@@1-2:=\t\ntruncated', b'@@1-1:=\tp\nx\n', b'@@1-65:=\tp\nx\n',
                     b'@@1-64:=\tp\n' + b'x' * 1024 + b'\n',
                     b'@@10-73:=\tp\n' + b'x' * 1019 + b'\n'):
            self.assertEqual(self.run_tool(['--unpack'], data).returncode, 2)
        boundary = b'@@10-73:=\tp\n' + b'x' * 1018 + b'\n'
        result = self.run_tool(['--unpack'], boundary)
        self.assertEqual((result.returncode, len(result.stdout)), (0, 65536))

    def test_centered_numbered_windows_and_legacy_ranges(self):
        path = b'lib/signals/reader.c'
        for center, width in ((2, 1), (1002, 2), (4294967264, 31)):
            raw = b''.join(path + sep + str(n).encode() + sep + b'code\n'
                           for n in range(center - width, center + width + 1)
                           for sep in [b':' if n == center else b'-'])
            expected = f'@@{center}±{width}'.encode() + b'\t' + path + b'\n' + b'code\n' * (2 * width + 1)
            old = f'@@{center - width}-{center + width}:{center}'.encode() + expected[expected.index(b'\t'):]
            self.assertEqual(self.run_tool(['--pack'], raw).stdout, expected)
            for stream in (old, expected):
                actual = self.run_tool(['--unpack'], stream)
                self.assertEqual((actual.returncode, actual.stdout), (0, raw))
        for header in ('1±1', '2±0', '2±01', '2±1,5', '3±1:3', '72±32', '4294967295±1'):
            bad = f'@@{header}\tx\n'.encode() + b'x\n' * 65
            self.assertEqual(self.run_tool(['--unpack'], bad).returncode, 2)

    def test_plain_matches_share_paths_without_reinterpreting_source(self):
        path = b'@@project/long folder/reader.c'
        bodies = [b'char *s = "a:b";\r\n', b'@@2:fake.txt\n', b'\n', b':\x00\xff\n', b'no LF']
        raw = b''.join(path + b':' + body for body in bodies)
        packed = self.run_tool(['--pack'], raw)
        self.assertEqual(packed.stdout, b'@@5:' + path + b'\n' + b''.join(bodies))
        decoded = self.run_tool(['--unpack'], packed.stdout)
        self.assertEqual((decoded.returncode, decoded.stdout), (0, raw))

    def test_plain_groups_stop_at_path_and_numbering_changes(self):
        prefix = b'src/repeated/path.c:'
        mixed = (prefix + b'abc\n') * 67 + prefix + b'1:first\n' + prefix + b'10:next\n'
        raw = mixed + b'different/file.c:xyz\n' * 3 + prefix
        packed = self.run_tool(['--pack'], raw)
        self.assertIn(b'@@64:src/repeated/path.c\n', packed.stdout)
        self.assertIn(b'@@2\tsrc/repeated/path.c:\n1:first\n10:next\n', packed.stdout)
        self.assertEqual(self.run_tool(['--unpack'], packed.stdout).stdout, raw)
        for data in (b'x.c:y\n' * 2, b'https://example.com\n' * 10, b'  self.name: foo\n' * 4,
                     b'ordinary text: with a colon\n' * 8, b'src/a.c:' + b'x' * 70000):
            self.assertEqual(self.run_tool(['--pack'], data).stdout, data)

    def test_plain_groups_reject_missing_rows_and_excessive_expansion(self):
        for data in (b'@@2:src/a.c\nx\n', b'@@1:src/a.c\nx\n', b'@@2:\nx\ny\n',
                     b'@@2:file', b'@@65:a.c\n' + b'x\n' * 65, b'@@2:' + b'a' * 32768 + b'\nx\ny\n'):
            self.assertEqual(self.run_tool(['--unpack'], data).returncode, 2)

    def test_unnumbered_context_keeps_separators_and_distinguishes_empty_lines_from_gaps(self):
        path = b'@@src/long folder/file-2-name.py'
        rows = [b'-def f():\r\n', b':@@5 fake\n', b'-\n', b'--\n', b'-@@3 x.c\n', b'\n',
                b'-\x00\xff\n', b':target\n', b'-no LF']
        raw = b''.join(path + r if r != b'\n' else b'--\n' for r in rows)
        out = self.run_tool(['--pack'], raw)
        expected = b'@@9 ' + path + b'\ndef f():\r\n:@@5 fake\n-\n--\n-@@3 x.c\n\n\x00\xff\n:target\nno LF'
        self.assertEqual((out.returncode, out.stdout), (0, expected))
        restored = self.run_tool(['--unpack'], out.stdout)
        self.assertEqual((restored.returncode, restored.stdout), (0, raw))

    def test_object_fields_and_numbers_stay_in_the_body(self):
        path = b'logs/archive/task-2-old.jsonl'
        rows = [b'-{"id":"run-1-first"}\n', b':{"id":"run-2-next"}\n', b'-{"id":3}\n']
        raw = b''.join(path + r for r in rows)
        out = self.run_tool(['--pack'], raw)
        self.assertEqual(out.stdout, b'@@3 ' + path + b'\n' + rows[0][1:] + rows[1] + rows[2][1:])
        self.assertEqual(self.run_tool(['--unpack'], out.stdout).stdout, raw)

    def test_unnumbered_context_requires_a_hit_and_respects_similar_paths(self):
        path = b'src/long-folder/lib.c'
        noise = (path + b'-only a dash\n') * 4
        self.assertEqual(self.run_tool(['--pack'], noise).stdout, noise)
        raw = path + b':one\n' + (path + b'-old.c:two\n') * 2
        out = self.run_tool(['--pack'], raw)
        self.assertEqual(out.stdout, path + b':one\n@@2:' + path + b'-old.c\ntwo\ntwo\n')
        self.assertEqual(self.run_tool(['--unpack'], out.stdout).stdout, raw)
        mixed = b'--\n'.join(path + b'-before\n' + path + b':hit\n' + path + b'-after\n' for _ in range(80))
        packed = self.run_tool(['--pack'], mixed)
        self.assertLess(len(packed.stdout), len(mixed))
        self.assertGreaterEqual(packed.stdout.count(path), 5)
        restored = self.run_tool(['--unpack'], packed.stdout)
        self.assertEqual((restored.returncode, restored.stdout), (0, mixed))

    def test_invalid_unnumbered_context_frames(self):
        for data in (b'@@2 x.c\n:hit\n', b'@@2 x.c\n:hit\n-text\n', b'@@2 x.c\nleft\nright\n',
                     b'@@2 x.c\n:hit\n@@2 file\n', b'@@2 x.c\n:hit\n-', b'@@2 x.c\n:hit\n:',
                     b'@@2 x.c\n\n:hit\n', b'@@2 x.c\n:hit\n\n', b'@@4 x.c\n:hit\n\n\nnext\n',
                     b'@@2 ' + b'a' * 32768 + b'\n:hit\nnext\n'):
            self.assertEqual(self.run_tool(['--unpack'], data).returncode, 2, data[:30])

    def test_long_unnumbered_context_reuses_the_confirmed_path(self):
        path = b'src/long-folder/reader.py'
        hit = path + b':def load():\n'
        bodies = [b'    step %d\n' % n for n in range(150)]
        bodies[140:144] = [b'\n', b'@@3 x.c\n', b'- item\n', b'\x00\xff\r\n']
        bodies[-1] = b'no LF'
        context = [path + b'-' + body for body in bodies]
        raw = hit + b''.join(context)
        # A dash stays before an empty line and before the format's own punctuation.
        shown = [b'-' + b if b[:1] in b'\n@-' else b for b in bodies]
        first = b'@@64 ' + path + b'\n:def load():\n' + b''.join(shown[:63])
        packed = self.run_tool(['--pack'], raw)
        self.assertEqual(packed.returncode, 0)
        self.assertEqual(packed.stdout, first + b'@@64\n' + b''.join(shown[63:127]) +
                         b'@@23 ' + path + b'\n' + b''.join(shown[127:]))
        # Older streams repeat the path on every row after the first frame.
        for stream in (packed.stdout, first + b''.join(context[63:])):
            decoded = self.run_tool(['--unpack'], stream)
            self.assertEqual((decoded.returncode, decoded.stdout), (0, raw))

    def test_long_context_resumes_after_ambiguous_rows_but_not_for_other_paths(self):
        path, other = b'src/long-folder/reader.py', b'src/long-folder/writer.py'
        block = (path + b'-    step\n') * 70
        noise = (other + b'-only a dash\n') * 4
        # "else" could end a filename, so that row stays literal between two frames.
        raw = path + b':def load():\n' + block + path + b'-else:\n' + block + b'--\n' + noise
        packed = self.run_tool(['--pack'], raw)
        self.assertIn(b'\n' + path + b'-else:\n@@', packed.stdout)
        self.assertLessEqual(packed.stdout.count(path), 6)
        self.assertTrue(packed.stdout.endswith(b'--\n' + noise))
        decoded = self.run_tool(['--unpack'], packed.stdout)
        self.assertEqual((decoded.returncode, decoded.stdout), (0, raw))

    def test_unnamed_context_needs_an_immediately_preceding_named_frame(self):
        first = b'@@2 src/example.py\n:hit\nbody\n'
        next_frame = b'@@2\nleft\nright\n'
        got = self.run_tool(['--unpack'], first + next_frame)
        self.assertEqual((got.returncode, got.stdout), (0, b'src/example.py:hit\nsrc/example.py-body\n'
                                                        b'src/example.py-left\nsrc/example.py-right\n'))
        for prefix in (b'', first + next_frame, first + b'--\n', first + b'text\n',
                       first + b'@@2:other.py\nfoo\nbar\n', first + b'@@1-2:*\tfile\nx\ny\n'):
            self.assertEqual(self.run_tool(['--unpack'], prefix + next_frame).returncode, 2)

    def test_context_continuations_stop_at_a_file_separator(self):
        a, b = b'src/lib.c', b'src/lib.c-old.c'
        for before, length in ((4, 3), (4, 80), (60, 3), (70, 3), (70, 80)):
            raw = (a + b':hit\n' + (a + b'-body\n') * before + b'--\n'
                   + (b + b'-before\n') * length + b + b':hit\n' + (b + b'-after\n') * 3)
            packed = self.run_tool(['--pack'], raw)
            self.assertEqual(packed.returncode, 0)
            self.assertNotIn(b'\nold.c-before', packed.stdout)
            if length == 3:
                self.assertIn(b'@@7 src/lib.c-old.c\n', packed.stdout)
            decoded = self.run_tool(['--unpack'], packed.stdout)
            self.assertEqual((decoded.returncode, decoded.stdout), (0, raw))

    def test_split_window_keeps_leading_context_with_its_hit(self):
        a = b'src/module/reader.py'
        for first in ((a + b'-one\n') * 60, a + b'-' + b'x' * 65410 + b'\n'):
            raw = a + b':hit\n' + first + b'--\n' + (a + b'-before\n') * 2 + a + b':hit\n' + a + b'-after\n'
            packed = self.run_tool(['--pack'], raw)
            self.assertEqual(packed.returncode, 0)
            self.assertIn(b'@@4 ' + a + b'\nbefore\nbefore\n:hit\nafter\n', packed.stdout)
            decoded = self.run_tool(['--unpack'], packed.stdout)
            self.assertEqual((decoded.returncode, decoded.stdout), (0, raw))

    def test_context_frame_without_a_hit_needs_the_preceding_path(self):
        hit, rest = b'@@2 x.c\n:hit\nnext\n', b'@@2 x.c\nleft\nright\n'
        decoded = self.run_tool(['--unpack'], hit + rest + rest)
        self.assertEqual((decoded.returncode, decoded.stdout),
                         (0, b'x.c:hit\nx.c-next\n' + b'x.c-left\nx.c-right\n' * 2))
        for data in (rest, hit + b'--\n' + rest, b'@@2:x.c\nhit\nnext\n' + rest, hit.replace(b'x.c', b'y.c') + rest,
                     hit.replace(b'x.c', b'x.cc') + rest, hit + hit.replace(b'x.c', b'y.c') + rest,
                     hit + rest[:-6], hit + b'@@2 x.c\n\nleft\n', hit + b'@@2 x.c\nleft\n\n'):
            self.assertEqual(self.run_tool(['--unpack'], data).returncode, 2, data)

    @unittest.skipUnless(shutil.which('rg'), 'requires ripgrep')
    def test_long_context_search_matches_rg_and_refreshes_each_filename(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = pathlib.Path(tmp) / 'project'
            directory.mkdir()
            for name in ('first-file.py', 'second-file.py'):
                (directory / name).write_text('match\n' + '    body\n' * 200)
            for flag, headers in (('-A150', 2), ('-C80', 1)):
                args = ['--no-config', '--sort', 'path', '-F', flag, 'match', 'project']
                raw = subprocess.run(['rg', *args], cwd=tmp, capture_output=True)
                out = self.run_tool(args, cwd=tmp)
                self.assertEqual((out.returncode, out.stderr), (raw.returncode, raw.stderr))
                for name in (b'first-file.py', b'second-file.py'):
                    self.assertEqual(out.stdout.count(name), headers, (flag, name))
                decoded = self.run_tool(['--unpack'], out.stdout)
                self.assertEqual((decoded.returncode, decoded.stdout), (0, raw.stdout))

    @unittest.skipUnless(shutil.which('rg'), 'requires ripgrep')
    def test_unnumbered_search_reads_the_original_rg_stream(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = pathlib.Path(tmp) / 'project'
            directory.mkdir()
            for name in ('long-path-example.c', 'long-path-example.c-old.c'):
                (directory / name).write_bytes((b'before\nmatch\nafter\n' + b'gap\n' * 6) * 7)
            for flag in ('-C2', '-B1', '-A3'):
                args = ['--no-config', '--sort', 'path', '-F', flag, 'match', 'project']
                raw = subprocess.run(['rg', *args], cwd=tmp, capture_output=True)
                out = self.run_tool(args, cwd=tmp)
                self.assertEqual((out.returncode, out.stderr), (raw.returncode, raw.stderr))
                self.assertLess(len(out.stdout), len(raw.stdout))
                self.assertEqual(out.stdout, self.run_tool(['--pack'], raw.stdout).stdout)
                decoded = self.run_tool(['--unpack'], out.stdout)
                self.assertEqual((decoded.returncode, decoded.stdout), (0, raw.stdout))

    @unittest.skipUnless(shutil.which('rg'), 'requires ripgrep')
    def test_plain_search_preserves_rg_output_and_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = pathlib.Path(tmp) / 'project'
            directory.mkdir()
            path = directory / 'implementation.c'
            path.write_bytes(b'first find\nnoise\nfind: here\nfind\n')
            for term in ('find', 'absent'):
                args = ['--no-config', '-F', term, 'project']
                raw = subprocess.run(['rg', *args], cwd=tmp, capture_output=True)
                packed = self.run_tool(args, cwd=tmp)
                self.assertEqual((packed.returncode, packed.stderr), (raw.returncode, raw.stderr))
                if raw.returncode == 0:
                    self.assertLess(len(packed.stdout), len(raw.stdout))
                restored = self.run_tool(['--unpack'], packed.stdout)
                self.assertEqual((restored.returncode, restored.stdout), (0, raw.stdout))

    def test_unterminated_empty_body_round_trips(self):
        for sep in (b':', b'-'):
            path = b'project/long_name.py' + sep
            raw = path + b'10' + sep + b'line\n' + path + b'11' + sep
            packed = self.run_tool(['--pack'], raw)
            decoded = self.run_tool(['--unpack'], packed.stdout)
            self.assertEqual((decoded.returncode, decoded.stdout), (0, raw))

    def test_every_line_matched(self):
        raw = b''.join(b'project/lib/tool.py:%d:code%d\n' % (n, n) for n in range(110, 150))
        packed = self.run_tool(['--pack'], raw)
        self.assertEqual(packed.stdout, b'@@110-149:*\tproject/lib/tool.py\n' +
                         b''.join(b'code%d\n' % n for n in range(110, 150)))
        self.assertEqual(self.run_tool(['--unpack'], packed.stdout).stdout, raw)
        for field in (b'**', b'1,*', b'*,2', b'*2'):
            data = b'@@1-2:' + field + b'\tfile\na\nb\n'
            self.assertEqual(self.run_tool(['--unpack'], data).returncode, 2)

    def test_hits_in_numbered_context_use_ranges_for_three_or_more(self):
        hits = [10, 12, 13, 14, 16, 17, 19, 20, 21, 22]
        raw = b''.join(b'lib/io.c:%d:hit\n' % n if n in hits else b'lib/io.c-%d-other\n' % n
                       for n in range(10, 23))
        packed = self.run_tool(['--pack'], raw).stdout
        fields = b'10,12-14,16,17,19-22'
        self.assertTrue(packed.startswith(b'@@10-22:' + fields + b'\tlib/io.c\n'))
        legacy = packed.replace(fields, b','.join(str(n).encode() for n in hits))
        for data in (packed, legacy):
            decoded = self.run_tool(['--unpack'], data)
            self.assertEqual((decoded.returncode, decoded.stdout), (0, raw))
        for bad in (b'9-11', b'13-12', b'10-23', b'11-', b'13-13', b'13-14-15', b'11-13,'):
            self.assertEqual(self.run_tool(['--unpack'], packed.replace(fields, bad)).returncode, 2)

    def test_multiple_hits_share_the_context_width_and_keep_literal_rows(self):
        path = b'lib/source.py'

        def window(start, end, hits):
            return b''.join(path + sep + str(n).encode() + sep + b'@@31,32\n'
                            for n in range(start, end + 1)
                            for sep in [b':' if n in hits else b'-'])

        raw = b'--\n'.join([window(10, 18, [12, 13, 14, 16]), window(29, 34, [31, 32]),
                           window(41, 46, [42, 43, 44]), window(61, 65, [63])])
        packed = self.run_tool(['--pack'], raw).stdout
        self.assertTrue(packed.startswith('@@12-14,16±2\tlib/source.py\n'.encode()))
        self.assertIn(b'--\n@@31,32\n', packed)
        self.assertIn(b'--\n@@41-46:42-44\n', packed)
        self.assertIn('--\n@@63±2\n'.encode(), packed)
        legacy = packed.replace('@@12-14,16±2'.encode(), b'@@10-18:12-14,16').replace(
            b'--\n@@31,32\n', b'--\n@@29-34:31,32\n')
        for data in (packed, legacy):
            result = self.run_tool(['--unpack'], data)
            self.assertEqual((result.returncode, result.stdout), (0, raw))

    def test_multi_hit_bounds_include_context_on_both_sides(self):
        for start in (2, 4294967233):
            stop = start + 61
            header = f'@@{start}-{stop}±1\tsrc/code.c\n'.encode()
            raw = b''.join(b'src/code.c' + sep + str(n).encode() + sep + b'line\n'
                           for n in range(start - 1, stop + 2)
                           for sep in [b':' if start <= n <= stop else b'-'])
            packed = self.run_tool(['--pack'], raw).stdout
            self.assertEqual(packed, header + b'line\n' * 64)
            self.assertEqual(self.run_tool(['--unpack'], packed).stdout, raw)
        for bad in ('2,64±1', '2-65±1', '2,4294967295±1', '2,5±2', '3,2±1', '2,2±1',
                    '3-6,5±1', '3,±1', '3,,5±1', '3,5±0', '3,5±1:5', '3,5', '3-6'):
            stream = f'@@{bad}\tfile\n'.encode() + b'x\n' * 68
            self.assertEqual(self.run_tool(['--unpack'], stream).returncode, 2, bad)

    def test_ranges_can_use_the_preceding_path_across_rg_separators(self):
        def window(path, first):
            return b''.join(path + sep + str(first + index).encode() + sep + b'code\n'
                            for index, sep in enumerate((b'-', b':', b'-')))
        a, b = b'folder/source.c', b'folder/other.c'
        raw = b'--\n'.join([window(a, 10), window(a, 30), window(b, 40), window(b, 99)])
        packed = self.run_tool(['--pack'], raw)
        self.assertEqual(packed.stdout.count(a), 1)
        self.assertEqual(packed.stdout.count(b), 1)
        self.assertIn(b'--\n@@31\n', packed.stdout)
        self.assertIn(b'--\n@@100\n', packed.stdout)
        self.assertEqual(self.run_tool(['--unpack'], packed.stdout).stdout, raw)
        legacy = packed.stdout.replace(b'@@31\n', '@@31±1\n'.encode())
        self.assertEqual(self.run_tool(['--unpack'], legacy).stdout, raw)
        many = b'--\n'.join(window(a, n) for n in range(1, 231, 10))
        packed = self.run_tool(['--pack'], many).stdout
        self.assertEqual(packed.count(a), 2)
        self.assertEqual(self.run_tool(['--unpack'], packed).stdout, many)
        bare = b'@@30-32:31\n' + b'body\n' * 3
        first = b'@@1-2:*\tfile\nhello\nworld\n'
        for invalid in (bare, first + b'unrelated\n' + bare, first + b'@@1-64:*\n' + b'x\n' * 64):
            self.assertEqual(self.run_tool(['--unpack'], invalid).returncode, 2)

    def test_inherited_radius_is_bounded_by_the_last_numbered_window(self):
        path = b'src/long_name.py'
        def window(hit, radius):
            return b''.join(path + sep + str(n).encode() + sep + b'@@15\n'
                            for n in range(hit - radius, hit + radius + 1)
                            for sep in [b':' if n == hit else b'-'])
        raw = b'--\n'.join([window(5, 1), window(15, 2), window(25, 2), window(35, 1)])
        packed = self.run_tool(['--pack'], raw).stdout
        self.assertIn('--\n@@15±2\n'.encode(), packed)
        self.assertIn(b'--\n@@25\n', packed)
        self.assertIn('--\n@@35±1\n'.encode(), packed)
        self.assertEqual(self.run_tool(['--unpack'], packed).stdout, raw)
        for replacement in (b'@@2\n', b'@@4294967294\n', b'@@025\n', b'@@25\tother\n',
                            b'unrelated\n@@25\n', b'@@22-23:*\na\nb\n@@25\n'):
            bad = packed.replace(b'@@25\n', replacement)
            self.assertEqual(self.run_tool(['--unpack'], bad).returncode, 2)

    def test_long_search_rows_stay_literal_and_recover_the_next_group(self):
        prefix = b'src/deep/module.cc:'
        short = (prefix + b'body\n') * 4
        long = b'@@' + prefix + b'x' * 65536 + b'@@' + b'\x00' * 300000
        for data in (long, short + long + b'\n' + short, long[:65536] + b'\n' + short):
            packed = self.run_tool(['--pack'], data)
            restored = self.run_tool(['--unpack'], packed.stdout)
            self.assertEqual((packed.returncode, restored.returncode, restored.stdout), (0, 0, data))

    def test_sparse_groups_preserve_context_and_do_not_grow_short_results(self):
        short = b'a:1:x\na:4:y\n1:bare\n9:bare\n'
        self.assertEqual(self.run_tool(['--pack'], short).stdout, short)
        path = b'project/lib/nested/2026-12-01-transform.py'
        hits = b''.join(path + b':%d:match\n' % (i * 5 + 1) for i in range(130))
        context = b''.join(path + sep + str(i).encode() + sep + b'body\n'
                           for i, sep in enumerate([b'-', b':', b'-'], 647))
        source = hits + context + b'--\n' + path + b':4294967295:final\n'
        packed = self.run_tool(['--pack'], source)
        self.assertEqual(packed.stdout.count(b'@@64\t'), 2)
        self.assertIn('@@648±1\t'.encode() + path, packed.stdout)
        self.assertEqual(self.run_tool(['--unpack'], packed.stdout).stdout, source)

    def test_invalid_sparse_frames_are_rejected(self):
        for raw in (b'@@2\tfile:\n1:x\n', b'@@1\tfile:\n1:x\n', b'@@2\tfile:\nx\ny\n',
                    b'@@2\tfile:\n:no first number\n:next\n', b'@@2\tfile:\n4294967295:x\n:next\n',
                    b'@@2\tfile:\n3:x\n2:y\n', b'@@2\tfile:\n3:x\n4294967296:y\n'):
            self.assertEqual(self.run_tool(['--unpack'], raw).returncode, 2)

    def test_round_trip_opaque_paths_gaps_source_markers_and_partial_line(self):
        raw = [b'@@13-19:16\tfile\n', b'--\n', b'@@\x00\n']
        for path in (b'', b'@@name', b'a folder/weird\tfile', b'a:2:name'):
            for n in range(190, 305):
                sep = b':' if n % 9 == 0 else b'-'
                raw.append((path + sep if path else b'') + str(n).encode() + sep +
                           (b'@@1-2:1\t\r\n' if n % 4 else b'\xff\x00\n'))
            raw.append(b'--\n')
        source = b''.join(raw)[:-1]
        compact = self.run_tool(['--pack'], source)
        self.assertEqual(compact.returncode, 0)
        self.assertLess(len(compact.stdout), len(source))
        result = self.run_tool(['--unpack'], compact.stdout)
        self.assertEqual((result.returncode, result.stdout), (0, source))

    @unittest.skipUnless(shutil.which('rg'), 'requires ripgrep')
    def test_matching_paths_and_counts_share_directories_and_restore_rg(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = pathlib.Path(tmp) / 'long directory with spaces'
            d.mkdir()
            for name in ('first', '@@name', 'third:3', 'last'):
                (d / name).write_text('find find\nfind\n')
            for flags in (['--files'], ['-l', 'find'], ['-il', 'FIND'], ['-c', 'find'],
                          ['find', '-l'], ['-e', 'find', '-c'], ['-ieFIND', '-l'],
                          ['--regexp=absent', '--regexp', 'find', '--count-matches'],
                          ['--fixed-strings', 'find', '--files-with-matches'],
                          ['--hidden', '-g', '*', '-l', 'find'], ['--glob=*', '-ic', 'Find'],
                          ['--files-with-matches', 'find'], ['--files-without-match', 'absent'],
                          ['--count', 'find'], ['--count-matches', 'find']):
                args = ['--sort', 'path', *flags, d.name]
                raw = subprocess.run(['rg', *args], cwd=tmp, capture_output=True, check=True)
                result = self.run_tool(args, cwd=tmp)
                self.assertEqual((result.returncode, result.stderr), (0, raw.stderr))
                self.assertTrue(result.stdout.startswith(b'@@4\tlong directory with spaces/\n'), flags)
                self.assertLess(len(result.stdout), len(raw.stdout))
                decoded = self.run_tool(['--unpack'], result.stdout)
                self.assertEqual((decoded.returncode, decoded.stdout), (0, raw.stdout))
            for args in (['-l', '-0', '--sort', 'path', 'find', d.name], ['-c', 'absent', d.name],
                         ['-l', 'find', 'missing'], ['--files', '--null', '--sort', 'path', d.name]):
                raw = subprocess.run(['rg', *args], cwd=tmp, capture_output=True)
                result = self.run_tool(args, cwd=tmp)
                self.assertEqual((result.returncode, result.stderr), (raw.returncode, raw.stderr))
                self.assertEqual(self.run_tool(['--unpack'], result.stdout).stdout, raw.stdout)

    @unittest.skipUnless(shutil.which('rg'), 'requires ripgrep')
    def test_literal_option_values_keep_matching_line_groups(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = pathlib.Path(tmp) / 'long directory'
            d.mkdir()
            (d / 'longname.c').write_text('-l --files -c\n' * 10)
            for args in (['-e', '-l'], ['-e--files'], ['--regexp', '-c'], ['-ie-l'], ['--', '-c']):
                query = [*args, d.name]
                raw = subprocess.check_output(['rg', *query], cwd=tmp)
                result = self.run_tool(query, cwd=tmp)
                expected = self.run_tool(['--pack'], raw)
                self.assertEqual((result.returncode, result.stdout), (0, expected.stdout))
                self.assertIn(b'longname.c\n', result.stdout)

    @unittest.skipUnless(shutil.which('rg'), 'requires ripgrep')
    def test_direct_paths_preserve_names_filters_and_gitignore(self):
        import errno
        import os
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            directory = root / 'deeply-shared-directory'
            directory.mkdir()
            for name in (' alpha.py', '@@header.py', 'normal.py', '.hidden.py',
                         'two\n@@physical.py', 'tab\tname.py', 'other.txt'):
                (directory / name).touch()
            try:
                (directory / os.fsdecode(b'raw-\xff.py')).touch()
            except OSError as exc:
                if exc.errno != errno.EILSEQ:  # APFS requires valid UTF-8 filenames.
                    raise
            (root / '@@literal.py').touch()
            (root / '.ignore').write_text('ignored.py\n')
            (directory / 'ignored.py').touch()
            for filters in (['-g', '*.py'], ['--hidden', '--glob=*.py'], []):
                args = ['--sort', 'path', *filters, '--', '.']
                raw = subprocess.run(['rg', '--files', '--color=never', *args], cwd=root,
                                     capture_output=True, check=True)
                packed = self.run_tool(['--paths', *args], cwd=root)
                self.assertEqual((packed.returncode, packed.stderr), (0, raw.stderr))
                self.assertRegex(packed.stdout, rb'@@[2-9][0-9]*\t[^\n]+/\n')
                decoded = self.run_tool(['--unpack'], packed.stdout)
                self.assertEqual((decoded.returncode, decoded.stdout), (0, raw.stdout))
            read_fd, write_fd = os.pipe()
            os.close(read_fd)
            try:
                for cmd in (['rg', '--files'], [BINARY, '--paths']):
                    result = subprocess.run(cmd, cwd=root, stdout=write_fd, stderr=subprocess.PIPE)
                    self.assertEqual((result.returncode, result.stderr), (0, b''))
            finally:
                os.close(write_fd)
            error = subprocess.run(['rg', '--files', 'missing'], cwd=root, capture_output=True)
            failed = self.run_tool(['--paths', 'missing'], cwd=root)
            self.assertEqual((failed.returncode, failed.stderr), (error.returncode, error.stderr))
            for invalid in (['--json'], ['--null'], ['-g'], ['--sort']):
                self.assertEqual(self.run_tool(['--paths', *invalid], cwd=root).returncode, 2)

    def test_path_groups_share_extensions_and_delimited_stems(self):
        for prefix in (b'tests/test_', b'source dir/', b'src/build-'):
            for counts in (False, True):
                cases = [(name, b':%d' % n if counts else b'')
                         for n, name in enumerate((b'one', b'two', b'three', b'four', b'five', b'last.part'))]
                raw = b''.join(prefix + name + b'.py' + count + b'\n' for name, count in cases)
                packed = self.run_tool(['--pack-paths'], raw)
                self.assertEqual(packed.stdout, b'@@6\t' + prefix + b'*.py\n' +
                                 b''.join(name + count + b'\n' for name, count in cases))
                decoded = self.run_tool(['--unpack'], packed.stdout)
                self.assertEqual((decoded.returncode, decoded.stdout), (0, raw))

    def test_small_groups_share_a_long_pattern_but_not_a_short_suffix_alone(self):
        for directory in (b'', b'src/'):
            raw = b''.join(directory + b'test_command_' + stem + b'.py:3\n'
                           for stem in (b'one', b'two', b'three', b'four'))
            packed = self.run_tool(['--pack-paths'], raw).stdout
            self.assertEqual(packed, b'@@4\t' + directory + b'test_command_*.py\none:3\ntwo:3\nthree:3\nfour:3\n')
            self.assertEqual(self.run_tool(['--unpack'], packed).stdout, raw)
        for raw in (b'a.c\nb.c\nc.c\n', b'd/a.c\nd/b.c\nd/c.c\n', b'@@a.c\n@@b.c\n',
                    b'a.example\nb.example\nc.example\n', b'test_a.py\ntest_b.py\ntest_c.py\n'):
            packed = self.run_tool(['--pack-paths'], raw).stdout
            self.assertNotIn(b'*.', packed)
            self.assertEqual(self.run_tool(['--unpack'], packed).stdout, raw)
        # The first stem can end at the prefix shared by the other names.
        raw = b'tests/test_.py\n' + b'tests/test_more.py\n' * 5
        packed = self.run_tool(['--pack-paths'], raw).stdout
        self.assertEqual(self.run_tool(['--unpack'], packed).stdout, raw)

    def test_bare_pattern_after_an_unrelated_name(self):
        raw = b'README\n' + b''.join(b'test_command_%d.py\n' % i for i in range(3))
        packed = self.run_tool(['--pack-paths'], raw).stdout
        self.assertEqual(packed, b'README\n@@3\ttest_command_*.py\n0\n1\n2\n')
        self.assertEqual(self.run_tool(['--unpack'], packed).stdout, raw)

    def test_shared_extensions_do_not_reinterpret_punctuation_or_unusual_names(self):
        old = b'@@6\tsrc/*/\n' + b'original.py\n' * 6
        self.assertEqual(self.run_tool(['--unpack'], old).stdout, b'src/*/original.py\n' * 6)
        for odd in (b'.py', b'name:3.py', b'*.py', b'file.py:yes', b'mixed.else', b'file.py:2:3'):
            raw = b'example/directory/a.py\n' * 6 + b'example/directory/' + odd + b'\n'
            p = self.run_tool(['---'], raw)
            self.assertNotIn(b'*.py\n', p.stdout.splitlines(True)[0])
            self.assertEqual(self.run_tool(['--unpack'], p.stdout).stdout, raw)
        for data in (b'@@2\tpath/**.py\na\nb\n', b'@@2\tpath/*.py\na:2:b\nc\n',
                     b'@@2\tpath/*.py\na/b\nc\n', b'@@2\tpath/*.py\n:3\nb\n',
                     b'@@2\tpath/*.py\na\nb', b'@@2\tpath/*.\na\nb\n',
                     b'@@2\t' + b'd' * 32765 + b'/*.py\na\nb\n'):
            self.assertEqual(self.run_tool(['--unpack'], data).returncode, 2)

    def test_pack_final_path_lines_and_command_status(self):
        lines = b''.join(b'long/shared/directory/file-%d.py\n' % i for i in range(15))
        odd = b'\n@@2\tpretend/\n@@@\n\r\ncontrol/\x00\xff\r\n@@' + bytes(180000) + b'\nlast/partial'
        raw = lines + odd
        packed = self.run_tool(['--pack-paths'], raw)
        self.assertEqual((packed.returncode, packed.stderr), (0, b''))
        self.assertLess(len(packed.stdout), len(raw))
        short = self.run_tool(['---'], raw)
        self.assertEqual((short.returncode, short.stderr, short.stdout), (0, b'', packed.stdout))
        self.assertEqual(self.run_tool(['--unpack'], short.stdout).stdout, raw)
        for last in [b'', b'\n', b'@', b'@@', b'@@@', b'a' * 65536, b'\x00' * 131072 + b'\n']:
            result = self.run_tool(['--pack-paths'], last)
            restored = self.run_tool(['--unpack'], result.stdout)
            self.assertEqual((result.returncode, restored.returncode, restored.stdout), (0, 0, last))
        for spelling in ('---', '--pack-paths'):
            child = self.run_tool([spelling, 'sh', '-c', 'cat; echo diagnostic >&2; exit 7'], raw)
            self.assertEqual((child.returncode, child.stderr, child.stdout), (7, b'diagnostic\n', packed.stdout))

    @unittest.skipUnless(shutil.which('rg'), 'requires ripgrep')
    def test_short_path_form_respects_forwarded_options_and_literal_patterns(self):
        import os
        with tempfile.TemporaryDirectory() as tmp:
            config = pathlib.Path(tmp) / 'config'
            config.write_text('--fixed-strings\n')
            env = dict(os.environ, RIPGREP_CONFIG_PATH=str(config))
            for args in ([], ['--'], ['--', '---'], ['-e', '---'], ['-p', '--', '---'],
                         ['--help'], ['--not-a-real-rg-option']):
                opts = dict(input=b'one\n---\n', capture_output=True, cwd=tmp, env=env)
                old = subprocess.run(['rg', *args], **opts)
                new = subprocess.run([BINARY, *args], **opts)
                decoded = self.run_tool(['--unpack'], new.stdout)
                self.assertEqual((decoded.returncode, new.returncode, new.stderr, decoded.stdout),
                                 (0, old.returncode, old.stderr, old.stdout), args)

    def test_exec_retains_shell_fallback_and_error_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = pathlib.Path(tmp) / 'fixture'
            script.write_text('printf "%s" "$1"; exit 7\n')
            script.chmod(0o700)
            result = self.run_tool(['--exec', str(script), 'value'])
            self.assertEqual((result.stdout, result.stderr, result.returncode), (b'value', b'', 7))
            script.chmod(0o600)
            self.assertEqual(self.run_tool(['--exec', str(script)]).returncode, 126)
            self.assertEqual(self.run_tool(['--exec', str(script) + '-missing']).returncode, 127)

    def test_bad_or_truncated_headers_return_error(self):
        for data in (b'@@3-2:3\tx\n', b'@@3-5:9\tx\n', b'@@3-5:3\tx\nonly one\n',
                     b'@@2\tdir/\nonly-one\n', b'@@2\tdir\na\nb\n',
                     b'@@2\tdir/\na/b\nc\n', b'@@2\tdir/\na\nb', b'@@65\tdir/\n'):
            self.assertEqual(self.run_tool(['--unpack'], data).returncode, 2)

    def test_search_sees_an_already_closed_pipe_on_its_first_write(self):
        import os
        with tempfile.TemporaryDirectory() as tmp:
            rg = pathlib.Path(tmp) / 'rg'
            rg.write_text("#!/bin/sh\ntrap '' PIPE\nprintf x 2>/dev/null || exit 23\n")
            rg.chmod(0o700)
            read_fd, write_fd = os.pipe()
            os.close(read_fd)
            with os.fdopen(write_fd, 'wb') as sink:
                p = subprocess.run([BINARY, '-n', 'target'], env={**os.environ, 'PATH': tmp},
                                   stdout=sink, stderr=subprocess.PIPE, timeout=5)
            self.assertEqual((p.returncode, p.stderr), (23, b''))

    @unittest.skipUnless(shutil.which('rg'), 'requires ripgrep')
    def test_closed_reader_preserves_ripgrep_search_status(self):
        import os
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / 'small').write_text('target\n')
            (root / 'large').write_text('target\n' * 20000)
            read_fd, write_fd = os.pipe()
            os.close(read_fd)

            def run(cmd, query):
                p = subprocess.run([cmd, *query], cwd=root, stdout=write_fd,
                                   stderr=subprocess.PIPE, timeout=10)
                return p.returncode, p.stderr

            try:
                for query in (['target', 'small'], ['-n', 'target', 'large'],
                              ['missing', 'small'], ['target', 'absent', 'small']):
                    self.assertEqual(run(BINARY, query), run('rg', query), query)
            finally:
                os.close(write_fd)

    @unittest.skipUnless(pathlib.Path('/dev/full').exists(), 'requires /dev/full')
    def test_output_errors_still_fail_with_an_unbounded_producer(self):
        with open('/dev/full', 'wb') as full:
            cmd = [BINARY, '--exec', 'yes', 'target']
            result = subprocess.run(cmd, stdout=full, stderr=subprocess.PIPE, timeout=5)
            self.assertEqual(result.returncode, 2)

    @unittest.skipUnless(shutil.which('rg'), 'requires ripgrep')
    def test_file_matches_no_match_diagnostics_and_pipeline_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            for filename in ['src-one', 'src-two']:
                (root / filename).write_text('before\n'*5 + 'target\n' + 'after\n'*5)
            for query in (['--sort', 'path', '-n', '-C3', 'target', '.'], ['-n', 'absent', '.'],
                          ['-n', 'target', 'missing']):
                argv = ['rg', *query]
                plain = subprocess.run(argv, capture_output=True, cwd=root)
                wrapped = self.run_tool(query, cwd=root)
                expanded = self.run_tool(['--unpack'], wrapped.stdout)
                self.assertEqual((wrapped.returncode, expanded.returncode, expanded.stdout, wrapped.stderr),
                                 (plain.returncode, 0, plain.stdout, plain.stderr))
            wrapped = self.run_tool(['--exec', 'sh', '-c', 'printf "stdout\\n"; printf "oops\\n" >&2; exit 9'])
            self.assertEqual((wrapped.returncode, wrapped.stdout, wrapped.stderr), (9, b'stdout\n', b'oops\n'))


if __name__ == '__main__':
    unittest.main()
