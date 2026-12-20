"""Lossless metadata frames in the opt-in GNU ls formatter."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


BIN = Path(__file__).resolve().parents[1] / 'build/cops-context'
PREFIX = b'-rw-r--r--  1 owner group '
MARK = b'@@L'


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
