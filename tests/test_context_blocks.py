import os
import pathlib
import select
import shutil
import signal
import subprocess
import tempfile
import unittest

BINARY = pathlib.Path(__file__).resolve().parents[1] / 'build/cops-context'


@unittest.skipUnless(BINARY.is_file(), 'build the optional context formatter')
class DiagnosticBlocks(unittest.TestCase):
    block = b''.join(b'  local hypotheses in the goal ' + bytes([97 + i]) + b'\n' for i in range(8))

    def run_mode(self, args, raw):
        return subprocess.run([BINARY, *args], input=raw, capture_output=True, timeout=4)

    def test_short_repeats_fill_only_gaps_between_long_references(self):
        a, b, x = (c * 49 + b'\n' for c in (b'a', b'b', b'x'))
        pair = a + b
        short = pair[1:] * 2
        self.assertEqual(self.run_mode(['--blocks'], short).stdout, short)
        self.assertEqual(self.run_mode(['--blocks'], pair * 2).stdout, b'@@=4\n' + pair + b'@@=1+2\n')

        # Matching the second x+a would consume the first line of a longer repeat.
        block = pair + b'c\nd\n'
        prefix = block + x + a + x
        raw = prefix + block + pair
        packed = self.run_mode(['--blocks'], raw)
        self.assertEqual(packed.stdout, b'@@=13\n' + prefix + b'@@=1+4\n@@=8+2\n')
        restored = self.run_mode(['--unpack'], packed.stdout)
        self.assertEqual((restored.returncode, restored.stdout), (0, raw))

    def test_nested_references_raw_bytes_and_boundaries(self):
        groups = [self.block + b'@@=23+11\n@@@\n' + self.block + b'\0\xff\r\n']
        raw = b''.join(groups * 710) + b'z' * 131071 + b'\n' + self.block * 3 + b'no final LF'
        packed = self.run_mode(['--blocks'], raw)
        self.assertEqual(packed.returncode, 0)
        self.assertIn(b'@@=', packed.stdout)
        self.assertLess(len(packed.stdout), len(raw))
        restored = self.run_mode(['--unpack'], packed.stdout)
        self.assertEqual((restored.returncode, restored.stdout, restored.stderr), (0, raw, b''))
        for data in (b'', b'@', b'@@=', b'a' * 65535 + b'@\n@@', b'x\n' * 1030):
            reply = self.run_mode(['--blocks'], data)
            self.assertEqual(self.run_mode(['--unpack'], reply.stdout).stdout, data)

    def test_isolated_long_diagnostics_and_repeated_progress(self):
        detail = b'@@warning: ' + b'cannot resolve the requested member of this type in module std.io ' * 2 + b'\r\n'
        raw = b'one\n' + detail + b'two\n' + detail + b'end\n'
        packed = self.run_mode(['--blocks'], raw)
        self.assertEqual(packed.stdout, b'@@=5\none\n@' + detail + b'two\n@@+2\nend\n')
        self.assertEqual(self.run_mode(['--unpack'], packed.stdout).stdout, raw)
        legacy = packed.stdout.replace(b'@@+2\n', b'@@=2+1\n')
        self.assertEqual(self.run_mode(['--unpack'], legacy).stdout, raw)
        repeated = b'waiting for a build slot\n' * 500
        packed = self.run_mode(['--blocks'], repeated)
        self.assertEqual(packed.stdout, b'@@=500\nwaiting for a build slot\n@@+1*499\n')
        self.assertEqual(self.run_mode(['--unpack'], packed.stdout).stdout, repeated)

    def test_runs_restore_literal_markers_and_end_before_changed_bytes(self):
        row = b'@@+1*18\twarning: still waiting for the build lock\0\xff\r\n'
        raw = b'begin\n' + row * 9 + row[:-2] + b'\n' + b'retry\n' * 20 + b'retry'
        packed = self.run_mode(['----'], raw)
        self.assertEqual(packed.stdout, b'@@=31\nbegin\n@' + row + b'@@+2*8\n@' + row[:-2] +
                         b'\nretry\n@@+12*19\nretry')
        self.assertEqual(self.run_mode(['--unpack'], packed.stdout).stdout, raw)
        # A new reference can point back into an expanded run.
        nested = b'@@=6\nx\n@@+1*2\n@@+3\n@@=3+2\n'
        self.assertEqual(self.run_mode(['--unpack'], nested).stdout, b'x\n' * 6)

    def test_run_boundaries_checked_before_expanding(self):
        for bad in (b'0', b'2', b'1*0', b'1*', b'1*2*2', b'1*4', b'1*4294967296', b'1*03'):
            result = self.run_mode(['--unpack'], b'@@=4\nfirst\n@@+' + bad + b'\n')
            self.assertEqual((result.returncode, result.stdout), (2, b'first\n'), bad)
        for length in (128, 129):
            row = b'x' * (length - 1) + b'\n'
            result = self.run_mode(['--unpack'], b'@@=512\n' + row + b'@@+1*511\n')
            self.assertEqual((result.returncode, result.stdout), (0, row * 512) if length == 128 else (2, row))

    def test_recurring_short_diagnostics_share_single_line_references(self):
        for detail in (b'ninja: build stopped: subcommand failed.\n',
                       b'    at Module._compile (node:internal/modules/cjs/loader:1256:14)\n',
                       b'E       AssertionError: assert 1 == 2\r\n'):
            with self.subTest(detail=detail):
                raw = b''.join(b'case %d\n' % i + detail for i in range(4))
                packed = self.run_mode(['--blocks'], raw)
                self.assertEqual(packed.returncode, 0)
                self.assertEqual(packed.stdout.count(detail), 1)
                self.assertEqual(packed.stdout.count(b'@@+2\n'), 3)
                restored = self.run_mode(['--unpack'], packed.stdout)
                self.assertEqual((restored.returncode, restored.stdout), (0, raw))

    def test_adjacent_short_warning_and_note_share_one_reference(self):
        pair = b'api.h:1:2: warning: missing value in call\napi.h:2:7: note: declared here in macro\n'
        raw = b''.join(b'unit %d\n' % i + pair for i in range(3))
        packed = self.run_mode(['----'], raw)
        self.assertEqual(packed.stdout, b'@@=9\nunit 0\n' + pair + b'unit 1\n@@=2+2\nunit 2\n@@=2+2\n')
        self.assertEqual(self.run_mode(['--unpack'], packed.stdout).stdout, raw)

    def test_short_diagnostics_preserve_larger_matches_and_skip_cheap_rows(self):
        detail = b'ninja: build stopped: subcommand failed.\n'
        block = detail + self.block
        raw = block + b'one\n' + block + b'two\n' + detail + b'three\n' + detail
        packed = self.run_mode(['--blocks'], raw)
        self.assertIn(b'@@=1+9\n', packed.stdout)
        self.assertEqual(self.run_mode(['--unpack'], packed.stdout).stdout, raw)
        for row in (b' ' * 60 + b'\n', b'-=' * 32 + b'\n', b' ' * 50 + b'OK\n',
                    b'This is a simple configuration...\n'):
            raw = detail + b''.join(b'case %d\n' % i + row for i in range(8)) + detail
            self.assertEqual(self.run_mode(['--blocks'], raw).stdout, raw)

    def test_single_dividers_and_similar_diagnostics_stay_literal(self):
        divider = b'=' * 128 + b'\n'
        warning = b'warning: ' + b'a long explanation ' * 7
        raw = divider + warning + b'1\n' + divider + warning + b'2\n'
        self.assertEqual(self.run_mode(['--blocks'], raw).stdout, raw)
        for row in (b' ' * 40 + b'\n', b'=' * 48 + b'\n', b'\t' * 30 + b'\n'):
            self.assertEqual(self.run_mode(['--blocks'], row * 4).stdout, row * 4)
        self.assertEqual(self.run_mode(['--blocks'], b'\n' * 128).stdout, b'\n' * 128)

    def test_bad_and_partial_frames_preserve_only_verified_prefix(self):
        for frame in (b'@@=513\n', b'@@=2\n@@=1+1\n', b'@@=4\na\n@@=1+3\n',
                      b'@@=2\na\n@@=1+1x\n', b'@@=2\na\n@@3\n', b'@@=3\na\n',
                      b'@@=2\n' + b'x' * 65535 + b'\n@@=1+1\n'):
            self.assertEqual(self.run_mode(['--unpack'], frame).returncode, 2)
        partial = self.run_mode(['--unpack'], b'@@=8\na\nb\n@@=1+2\nunfinished')
        self.assertEqual((partial.returncode, partial.stdout), (2, b'a\nb\na\nb\n'))

    def test_slow_incomplete_line_fallback_and_child_status(self):
        with subprocess.Popen([BINARY, '--blocks'], stdin=subprocess.PIPE, stdout=subprocess.PIPE) as child:
            child.stdin.write(b'@@=something')
            child.stdin.flush()
            self.assertTrue(select.select([child.stdout], [], [], 2)[0])
            self.assertEqual(os.read(child.stdout.fileno(), 64), b'@@@=something')
            child.stdin.write(b' else\n@')
            child.stdin.close()
            self.assertEqual(child.stdout.read(), b' else\n@')
            self.assertEqual(child.wait(timeout=2), 0)
        raw = self.block * 2
        original = self.run_mode(['--blocks'], raw)
        with tempfile.TemporaryDirectory() as directory:
            count = pathlib.Path(directory) / 'count'
            script = 'echo run >> "$1"; cat; echo diag >&2; exit 9'
            child = self.run_mode(['--blocks', 'sh', '-c', script, 'sh', str(count)], raw)
            self.assertEqual((child.returncode, child.stderr, child.stdout), (9, b'diag\n', original.stdout))
            self.assertEqual(count.read_text(), 'run\n')
        signaled = self.run_mode(['--blocks', 'sh', '-c', 'kill -TERM $$'], b'')
        self.assertEqual(signaled.returncode, 128 + signal.SIGTERM)

    def test_downstream_pipe_closure_reaches_child(self):
        r, w = os.pipe()
        os.close(r)
        try:
            cmd = ['/bin/sh', '-c', 'trap - PIPE; exec yes "a repeated compiler message"']
            proc = subprocess.run([BINARY, '--blocks', *cmd], stdout=w, stderr=subprocess.PIPE, timeout=3)
            self.assertEqual(proc.returncode, 128 + signal.SIGPIPE)
        finally:
            os.close(w)

    @unittest.skipUnless(shutil.which('rg'), 'requires ripgrep')
    def test_four_hyphens_select_blocks_only_as_first_argument(self):
        raw = self.block * 2
        packed = self.run_mode(['--blocks'], raw).stdout
        self.assertIn(b'@@=', packed)
        self.assertNotEqual(self.run_mode(['---'], raw).stdout, packed)
        with tempfile.TemporaryDirectory() as tmp:
            (pathlib.Path(tmp) / 'g').symlink_to(BINARY)
            env = dict(os.environ, PATH=tmp + os.pathsep + os.environ['PATH'])
            shells = (['sh', '-c'], ['bash', '--norc', '-c'], ['fish', '--no-config', '-c'])
            for shell, *opts in shells:
                if not shutil.which(shell):
                    continue
                for source in ('g ----', 'cat | g "----"', "g '----' cat"):
                    result = subprocess.run([shell, *opts, source], input=raw, env=env,
                                            cwd=tmp, capture_output=True, timeout=4)
                    self.assertEqual((result.returncode, result.stdout, result.stderr),
                                     (0, packed, b''), (shell, source))
        for args in (['--', '----'], ['-e', '----'], ['--', '--blocks'],
                     ['--fixed-strings', '----'], ['-----']):
            raw = b'----\n--blocks\n'
            rg = subprocess.run(['rg', *args], input=raw, capture_output=True)
            got = self.run_mode(args, raw)
            self.assertEqual((got.returncode, got.stdout, got.stderr),
                             (rg.returncode, rg.stdout, rg.stderr), args)
