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

    def test_bad_or_truncated_headers_return_error(self):
        for data in (b'@@3-2:3\tx\n', b'@@3-5:9\tx\n', b'@@3-5:3\tx\nonly one\n'):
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
