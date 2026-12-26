"""Lossless metadata frames in the opt-in GNU ls formatter."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


BIN = Path(__file__).resolve().parents[1] / 'build/cops-context'
PREFIX = b'-rw-r--r--  1 owner group '
MARK = b'@@L'
STAMP = b' Dec 25 18:19'


@unittest.skipUnless(BIN.is_file(), 'build cops-context')
class LongListingTests(unittest.TestCase):
    def run_filter(self, mode, data=b'', *cmd):
        return subprocess.run([BIN, mode, *cmd], input=data, capture_output=True, timeout=5)

    def roundtrip(self, data):
        encoded = self.run_filter('--ls', data)
        self.assertEqual((encoded.returncode, encoded.stderr), (0, b''))
        recovered = self.run_filter('--unpack', encoded.stdout)
        self.assertEqual((recovered.returncode, recovered.stdout, recovered.stderr), (0, data, b''))
        return encoded.stdout

    def test_invalid_timestamp_frames_fail_before_writing_any_rows(self):
        header = MARK + b'2\t' + PREFIX + b'*'
        for stamp, row in [(b' Dec 25 18:1', b'23 b'), (b' Dec 25 18:60', b'23 b'),
                           (b' Dec  0 18:19', b'23 b'), (b' Xxx 25 18:19', b'23 b'),
                           (b' Feb  1  19x9', b'23 b'), (b' Feb  1 12026', b'23 b'),
                           (STAMP, b'   b'), (STAMP, b' 12x b'), (STAMP, b'12')]:
            with self.subTest(stamp=stamp, row=row):
                result = self.run_filter('--unpack', header + stamp + b'\n 1 a\n' + row)
                self.assertEqual((result.returncode, result.stdout), (2, b''))

    def test_timestamp_limit_counts_every_restored_copy(self):
        data = (PREFIX + b'1' + STAMP + b' a\n' + PREFIX + b'2' + STAMP + b' b').ljust(65536, b'x')
        encoded = self.roundtrip(data)
        self.assertIn(b'*' + STAMP, encoded)
        result = self.run_filter('--unpack', encoded + b'x')
        self.assertEqual((result.returncode, result.stdout), (2, b''))

    def test_common_timestamp_keeps_size_padding_and_opaque_names(self):
        rows = [(b'    0', b' .hidden\n'), (b'12288', b'  @@L2\t\x00\xff\r\n'), (b'  103', b' last')]
        for stamp in (STAMP, b' Jan  1 00:00', b' Dec 31  2025'):
            data = b''.join(PREFIX + size + stamp + name for size, name in rows)
            header = MARK + b'3\t' + PREFIX
            encoded = self.roundtrip(data)
            self.assertEqual(encoded, header + b'*' + stamp + b'\n' +
                             b''.join(size + name for size, name in rows))
            legacy = header + b'\n' + b''.join(size + stamp + name for size, name in rows)
            self.assertLess(len(encoded), len(legacy))
            self.assertEqual(self.run_filter('--unpack', legacy).stdout, data)

    def test_short_or_expensive_stamp_runs_keep_one_header(self):
        for prefix, count in ((PREFIX, 2), (PREFIX[:-1] + b'x' * 100 + b' ', 8)):
            rows = [b'  1' + stamp + b' a\n' for stamp in (STAMP, b' Dec 25 18:20')
                    for _ in range(count)]
            data = b''.join(prefix + row for row in rows)
            self.assertEqual(self.roundtrip(data), MARK + str(len(rows)).encode() +
                             b'\t' + prefix + b'\n' + b''.join(rows))

    def test_mixed_timestamp_runs_share_each_date(self):
        data = expected = b''
        for start, stamp in ((0, STAMP), (8, b' Jan  1  2025')):
            expected += MARK + b'8\t' + PREFIX + b'*' + stamp + b'\n'
            for i in range(start, start + 8):
                size = f'{i:4}'.encode()
                name = f' file-{i}\n'.encode()
                data += PREFIX + size + stamp + name
                expected += size + name
        self.assertEqual(self.roundtrip(data), expected)

    def test_interior_stamp_run_keeps_opaque_names_and_unusual_neighbors(self):
        before = PREFIX + b'1.5K' + STAMP + b' first\n'
        after = PREFIX + b'@@L2\tlast'
        name = b'  @@L2\t\x00\xff\r\n'
        data = before + (PREFIX + b' 12' + STAMP + name) * 8 + after
        self.assertEqual(self.roundtrip(data), before + MARK + b'8\t' + PREFIX +
                         b'*' + STAMP + b'\n' + (b' 12' + name) * 8 + after)

        invalid = b' 12 Dec 25 18:60' + name
        data = before + (PREFIX + invalid) * 8 + after
        self.assertEqual(self.roundtrip(data), MARK + b'10\t' + PREFIX + b'\n' +
                         before[len(PREFIX):] + invalid * 8 + after[len(PREFIX):])

    def test_mixed_or_unusual_fields_keep_prefix_only(self):
        first = b'   8' + STAMP + b' a\n'
        for second in (b'1234 Dec 25 18:20 b\n', b'1.5K' + STAMP + b' b\n',
                       b'1234' + STAMP + b'X b\n', b'1234' + STAMP + b' '):
            self.assertEqual(self.roundtrip(PREFIX + first + PREFIX + second),
                             MARK + b'2\t' + PREFIX + b'\n' + first + second)

    def test_prefix_runs_keep_opaque_suffixes_and_other_frames_literal(self):
        body = b'@@3\tbad\n' + PREFIX + b'10 Jan 1 11:00 a\n' + PREFIX + b'@@\x00\xff\r\n'
        body += b'@@L4\tliteral\n' + PREFIX + b'a\n' + PREFIX + b'b'
        encoded = self.roundtrip(body)
        self.assertEqual(encoded.count(b'@@L2\t' + PREFIX), 2)
        self.assertIn(b'@@@3\tbad\n', encoded)
        self.assertIn(b'@@@L4\tliteral\n', encoded)
        self.assertEqual(self.roundtrip(b'-rw-r----- 1 a b \n@@\n'), b'-rw-r----- 1 a b \n@@@\n')

    def test_bounded_groups_and_unterminated_prefix_only(self):
        data = (PREFIX + b'a\n') * 65 + b'@@' + b'z' * 70000 + b'\n' + PREFIX * 2
        self.assertIn(MARK + b'64\t', self.roundtrip(data))
        for n in (65535, 65536, 65537, 200000):
            with self.subTest(n=n):
                self.roundtrip((PREFIX + b'a\n') * 2 + b'@@' + b'x' * (n-2))
        self.roundtrip(PREFIX + b'a\n' + PREFIX)
        self.roundtrip(PREFIX + b'a\n' + PREFIX + b'b\n' + b'\x00' * 100)

    def test_malformed_frames_leave_existing_filename_checks_intact(self):
        cases = [b'@@L1\t' + PREFIX + b'\na\n', b'@@L65\t' + PREFIX + b'\n',
                 b'@@L2\tbad prefix\na\nb\n', b'@@L2\t' + PREFIX + b'\nfirst\n',
                 b'@@L2\t' + PREFIX + b'\na\n' + b'x' * 65536,
                 b'@@2\tmissing-slash\na\nb\n', b'@@L2\t' + b'A'*70000 + b'\na\nb\n']
        for raw in cases:
            with self.subTest(sample=raw[:10]):
                result = self.run_filter('--unpack', raw)
                self.assertEqual((result.returncode, result.stdout), (2, b''))

    def test_real_ls_preserves_hidden_symlink_metadata_status_and_stderr(self):
        with tempfile.TemporaryDirectory() as tmp:
            # ls -a includes "..", so both directories need stable metadata.
            root = Path(tmp) / 'listing'
            root.mkdir()
            (root / '.hidden').touch()
            for name in ['same-mode', 'another', 'with spaces', 'special\nname']:
                (root / name).touch()
            (root / 'link').symlink_to('.hidden')
            os.mkfifo(root / 'pipe')
            for cmd in (['ls', '-la', str(root)], ['ls', '-la', str(root/'link')], ['ls', '-la', str(root/'absent')]):
                plain = subprocess.run(cmd, capture_output=True)
                child = self.run_filter('--ls', b'', *cmd)
                self.assertEqual((child.returncode, child.stderr), (plain.returncode, plain.stderr))
                raw = self.run_filter('--unpack', child.stdout)
                self.assertEqual((raw.returncode, raw.stdout, raw.stderr), (0, plain.stdout, b''))
        result = self.run_filter('--ls', b'', 'sh', '-c', 'printf data; printf diagnostic >&2; exit 7')
        self.assertEqual((result.returncode, result.stdout, result.stderr), (7, b'data', b'diagnostic'))
