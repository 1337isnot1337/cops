import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / 'build/cops-context'
NAMES = ('Paths', 'Blocks', 'Decode', 'List')


@unittest.skipUnless(BINARY.is_file() and shutil.which('make'), 'build the native formatter first')
@unittest.skipUnless(sys.platform.startswith('linux'), 'install-filters requires Linux')
class FilterNames(unittest.TestCase):
    def install(self, directory):
        return subprocess.run(['make', '-s', 'install-filters', 'BINDIR=' + str(directory)],
                              cwd=ROOT, capture_output=True, timeout=10)

    def test_occupied_names_are_checked_before_installing_any(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            link = root / 'List'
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

            for name in ('Paths', 'Blocks', 'Decode'):
                # Supplying malformed stdin verifies help returns without decoding it.
                help_result = run([name, '--help'], b'@@=2\n')
                self.assertEqual((help_result.returncode, help_result.stderr), (0, b''))
                self.assertTrue(help_result.stdout.startswith(name.encode() + b' '))
                self.assertEqual(len(help_result.stdout.splitlines()), 1)
            for name in NAMES[:2]:
                forwarded = run([name, 'sh', '-c', 'printf %s "$1"', '_', '--help'])
                self.assertEqual((forwarded.returncode, forwarded.stdout), (0, b'--help'))

    def test_list_forwards_all_arguments_to_one_external_ls(self):
        # ls -la includes "..". Keep its metadata stable between both reads.
        with tempfile.TemporaryDirectory() as parent, tempfile.TemporaryDirectory(dir=parent) as tmp:
            root = Path(tmp)
            self.assertEqual(self.install(root).returncode, 0)
            env = dict(os.environ, PATH=tmp + os.pathsep + os.environ['PATH'])
            plain = shutil.which('ls', path=env['PATH'])
            self.assertNotEqual(Path(plain).parent, root)
            def run(argv, data=b''):
                return subprocess.run(argv, cwd=root, env=env, input=data, capture_output=True)

            for flags in ([], ['--help'], ['--bad-option'], ['-la', '--', '.']):
                with self.subTest(flags=flags):
                    baseline = run(['ls', *flags])
                    packed = run(['List', *flags])
                    self.assertEqual((packed.returncode, packed.stderr),
                                     (baseline.returncode, baseline.stderr))
                    restored = run(['Decode'], packed.stdout)
                    self.assertEqual((restored.returncode, restored.stdout), (0, baseline.stdout))

            # A PATH sentinel records calls and argv, including arguments that also name g modes.
            fake = root / 'ls'
            fake.write_text('#!/bin/sh\nprintf x >>count\nprintf "%s\\0" "$@"\n'
                            'printf diagnostic >&2\nexit 13\n')
            fake.chmod(0o755)
            flags = ['--help', '--unpack', '--', '-a', 'two words', 'line\nbreak', '']
            result = run(['List', *flags])
            self.assertEqual((root / 'count').read_bytes(), b'x')
            self.assertEqual((result.returncode, result.stderr, result.stdout),
                             (13, b'diagnostic', b'\0'.join(os.fsencode(v) for v in flags) + b'\0'))
            fake.write_text('#!/bin/sh\nkill -TERM $$\n')
            self.assertEqual(run(['List']).returncode, 128 + signal.SIGTERM)
            fake.unlink()
            env['PATH'] = tmp
            self.assertEqual(run(['List']).returncode, 127)

    def test_list_is_an_external_command_in_bash_and_fish(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bindir = root / 'bin'
            tree = root / 'tree'
            tree.mkdir()
            self.assertEqual(self.install(bindir).returncode, 0)
            for name in ('.hidden', '--option', 'name with spaces', 'new\nline', 'tab\there', '@@'):
                (tree / name).touch()
            os.symlink('.hidden', tree / 'link')
            env = dict(os.environ, HOME=tmp, XDG_CONFIG_HOME=tmp,
                       PATH=str(bindir) + os.pathsep + os.environ['PATH'], LC_ALL='C')
            for shell, opts, masked in (
                ('bash', ['--noprofile', '--norc'], 'List() { echo collision; };'),
                ('fish', ['--no-config'], 'function List; echo collision; end;'),
            ):
                if not shutil.which(shell):
                    continue
                with self.subTest(shell=shell):
                    def run(line):
                        return subprocess.run([shell, *opts, '-c', line], cwd=root,
                                              env=env, capture_output=True, timeout=5)
                    self.assertEqual(run(masked + ' List').stdout, b'collision\n')
                    baseline = run('command ls -la tree')
                    actual = run(masked + ' command List -la tree | Decode')
                    self.assertEqual((actual.stdout, actual.stderr, actual.returncode),
                                     (baseline.stdout, baseline.stderr, baseline.returncode))
