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
    def test_direct_paths_preserve_names_filters_and_gitignore(self):
        import os
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            directory = root / 'deeply-shared-directory'
            directory.mkdir()
            for name in (b' alpha.py', b'@@header.py', b'normal.py', b'.hidden.py',
                         b'raw-\xff.py', b'two\n@@physical.py', b'tab\tname.py', b'other.txt'):
                (directory / os.fsdecode(name)).touch()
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
