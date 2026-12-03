import os
from pathlib import Path
import shutil
import signal
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / 'build/cops-context'
NAMES = ('Paths', 'Blocks', 'Decode')


@unittest.skipUnless(BINARY.is_file() and shutil.which('make'), 'build the native formatter first')
class FilterNames(unittest.TestCase):
    def install(self, directory):
        return subprocess.run(['make', '-s', 'install-filters', 'BINDIR=' + str(directory)],
                              cwd=ROOT, capture_output=True, timeout=10)

    def test_occupied_names_are_checked_before_installing_any(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            link = root / 'Decode'
            for kind in ('file', 'foreign', 'dangling', 'directory'):
                if kind == 'file':
                    link.write_bytes(b'keep')
                elif kind == 'directory':
                    link.mkdir()
                else:
                    link.symlink_to('/bin/sh' if kind == 'foreign' else root / 'missing')
                self.assertNotEqual(self.install(root).returncode, 0)
                self.assertEqual(list(root.iterdir()), [link])
                if kind == 'file':
                    self.assertEqual(link.read_bytes(), b'keep')
                if kind == 'directory':
                    link.rmdir()
                else:
                    link.unlink()

    def test_installed_names_stdin_child_args_recovery_and_exit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for _ in range(2):
                self.assertEqual(self.install(root).returncode, 0)
            self.assertEqual(set(p.name for p in root.iterdir()), set(NAMES))
            self.assertTrue(all((root / name).samefile(BINARY) for name in NAMES))
            env = dict(os.environ, PATH=str(root) + os.pathsep + os.environ['PATH'])

            def run(argv, data=b''):
                return subprocess.run(argv, input=data, capture_output=True, env=env, timeout=4)

            rows = [b'long/shared/directory/context-%02d.py\n' % i for i in range(18)]
            raw = b''.join(rows + rows) + b'@@=not-a-header\n\x00\xffpartial'
            script = 'test "$1" = --unpack || exit 3; cat; printf diagnostic >&2; exit 19'
            args = ['sh', '-c', script, '_', '--unpack']
            for name, mode in [('Paths', '---'), ('Blocks', '----')]:
                original = run([BINARY, mode], raw)
                self.assertNotEqual(original.stdout, raw)
                for command, status, err in (([name], 0, b''), ([name, *args], 19, b'diagnostic')):
                    packed = run(command, raw)
                    self.assertEqual((packed.stdout, packed.returncode, packed.stderr),
                                     (original.stdout, status, err))
                    decoded = run(['Decode'], packed.stdout)
                    self.assertEqual((decoded.stdout, decoded.returncode, decoded.stderr),
                                     (raw, 0, b''))
                self.assertEqual(run([name, 'sh', '-c', 'kill -TERM $$']).returncode,
                                 128 + signal.SIGTERM)
                self.assertEqual(run([name, 'no-such-child-cops-filter']).returncode, 127)
                # A dash-prefixed child name is passed through as an executable.
                self.assertEqual(run([name, '--unpack']).returncode, 127)
            self.assertEqual(run(['Decode'], b'@@=3\nprefix\n').returncode, 2)
            self.assertEqual(run(['Decode', '--unpack'], raw).returncode, 2)

            for name in NAMES:
                # Supplying malformed stdin verifies help returns without decoding it.
                help_result = run([name, '--help'], b'@@=2\n')
                self.assertEqual((help_result.returncode, help_result.stderr), (0, b''))
                self.assertTrue(help_result.stdout.startswith(name.encode() + b' '))
                self.assertEqual(len(help_result.stdout.splitlines()), 1)
            for name in NAMES[:2]:
                forwarded = run([name, 'sh', '-c', 'printf %s "$1"', '_', '--help'])
                self.assertEqual((forwarded.returncode, forwarded.stdout), (0, b'--help'))
