"""Check filesystem scan parity, including invocation without a Python executable."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / 'build/cops'


@unittest.skipUnless(BINARY.is_file(), 'build the native CLI with make')
class NativeFsScanTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        base = Path(tmp.name)
        cls.python_bin = base / 'python'
        cls.native_bin = base / 'native'
        for dest, flags in ((cls.python_bin, []), (cls.native_bin, ['--native'])):
            subprocess.run([ROOT / 'cops.py', 'link', dest, *flags], check=True, stdout=subprocess.DEVNULL)
        cls.deps = base / 'deps'
        cls.deps.mkdir()
        for command in ('rg', 'ls'):
            (cls.deps / command).symlink_to(shutil.which(command))

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cwd = Path(tmp.name)

    def compare(self, *args, native_only=True, command_dir=None):
        def invoke(links, path):
            if command_dir:
                path = str(command_dir) + os.pathsep + path
            return subprocess.run([links / args[0], *args[1:]], cwd=self.cwd, capture_output=True,
                                  env={**os.environ, 'PATH': path})

        expected = invoke(self.python_bin, os.environ['PATH'])
        actual = invoke(self.native_bin, str(self.deps) if native_only else os.environ['PATH'])
        self.assertEqual((actual.returncode, actual.stdout, actual.stderr),
                         (expected.returncode, expected.stdout, expected.stderr), args)
        return actual

    def test_count_respects_rg_filters_and_counts_nul_delimited_names(self):
        self.assertEqual(self.compare('120').stdout, b'0\n')
        subprocess.run(['git', 'init', '--quiet'], cwd=self.cwd, check=True)
        (self.cwd / '.gitignore').write_text('*.tmp\n')
        (self.cwd / '.ignore').write_text('ignored\n')
        nested = self.cwd / 'with space'
        nested.mkdir()
        for name in ('-x', 'bad.tmp', 'ignored', '.secret', 'line\nbreak', 'ß', os.fsdecode(b'\xff')):
            (nested / name).touch()
        (nested / 'link').symlink_to('-x')
        (self.cwd / 'alias').symlink_to(nested)
        self.assertEqual(json.loads(self.compare('620').stdout), {'count': 4})
        for args in [('c', 'fs', 'count', 'with space///', '--json'), ('c', '120', 'alias')]:
            with self.subTest(args=args):
                self.compare(*args)

    def test_latest_sorting_symlinks_and_escaping(self):
        self.assertEqual(self.compare('121').stdout, b'')
        self.assertEqual(self.compare('621').stdout, b'{"names":[]}\n')
        visible = self.cwd / 'sample dir'
        visible.mkdir()
        for name in ('alpha', 'beta', '"quote"', '0\nline', 'tab\t', '\x7f', '.hidden'):
            (visible / name).touch()
        (visible / 'subdir').mkdir()
        (visible / 'broken').symlink_to('missing')
        (self.cwd / 'alias').symlink_to(visible)
        for entry in visible.iterdir():
            # One group ties to the nanosecond. The others differ within one second.
            ns = 1_700_000_000_000_000_000 + {'broken': 3, 'subdir': 2, '.hidden': 4}.get(entry.name, 0)
            os.utime(entry, ns=(ns, ns), follow_symlinks=False)
        latest = self.compare('621', 'alias///')
        self.assertEqual(json.loads(latest.stdout)['names'][:2], ['broken', 'subdir'])
        self.assertEqual(len(json.loads(latest.stdout)['names']), 5)
        for args in [('121', 'sample dir', '20'), ('c', 'fs', 'latest', 'alias', '--json', '20'),
                     ('c', '621', 'sample dir', '1')]:
            with self.subTest(args=args):
                self.compare(*args)

    def test_unicode_and_non_utf8_listing(self):
        for name in ('café', 'no\u00a0break', 'a\u200db'):
            (self.cwd / name).touch()
        self.compare('621', '.', '20')
        self.compare('121', '.', '20')
        (self.cwd / os.fsdecode(b'\xff')).touch()
        for cmd in ('121', '621'):
            self.compare(cmd, '.', '20', native_only=False)

    def test_missing_directory_and_argument_handling(self):
        (self.cwd / 'file').touch()
        (self.cwd / 'dangling').symlink_to('missing')
        for name in ('missing', 'file', 'dangling'):
            for cmd in ('120', '621'):
                self.assertEqual(self.compare(cmd, name).returncode, 2)
        (self.cwd / '-dir').mkdir()
        self.assertEqual(self.compare('620', '--', '-dir').returncode, 0)
        (self.cwd / '--json').mkdir()
        self.assertEqual(self.compare('120', '--', '--json').stdout, b'0\n')
        self.assertEqual(self.compare('621', '.', '0', native_only=False).returncode, 2)
        saved = self.cwd / 'out.json'
        self.compare('620', './-dir', '--save', str(saved), native_only=False)
        self.assertEqual(json.loads(saved.read_bytes()), {'count': 0})

    def test_child_status_and_warning_handling(self):
        command_dir = self.cwd / 'tools'
        command_dir.mkdir()
        for cmd, name, status, message, expected in [
            ('620', 'rg', 0, 'read error', 2),
            ('620', 'rg', 1, '  ', 0),
            ('620', 'rg', 2, '', 2),
            ('621', 'ls', 0, 'warning', 0),
            ('621', 'ls', 2, 'cannot read', 2),
        ]:
            with self.subTest(cmd=cmd, status=status, message=message):
                program = command_dir / name
                program.write_text(f"#!/bin/sh\nprintf 'item\\0'\nprintf '%s\\n' '{message}' >&2\nexit {status}\n")
                program.chmod(0o755)
                self.assertEqual(self.compare(cmd, command_dir=command_dir).returncode, expected)
