"""Exercise skipped prefixes and exact boundaries without the Python fallback."""
from contextlib import chdir, redirect_stderr, redirect_stdout
import base64
import io
import os
from pathlib import Path
import random
import re
import resource
import subprocess
import tempfile
import unittest

import cops

BUILD = Path(__file__).resolve().parents[1] / 'build'


@unittest.skipUnless((BUILD / 'cops').is_file(), 'make the native reader first')
class RangeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(chdir(tmp.name))
        self.env = dict(os.environ, PATH='')
        self.env['XDG_STATE_HOME'] = tmp.name
        self.env.pop('COPS_READ_SESSION', None)

    def compare(self, *words):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            status = cops.main(list(words))
        proc = subprocess.run([BUILD / 'cops', *words], capture_output=True, timeout=10, env=self.env)
        self.assertEqual((proc.returncode, proc.stdout, proc.stderr),
                         (status, out.getvalue().encode(), err.getvalue().encode()), words)

    def test_whole_file_and_single_line(self):
        Path('text').write_bytes('one\ntwo\r\n\nthree 🎶'.encode())
        for command in ('11', '511'):
            for args in [(), ('-n',), ('2',), ('3',), ('4', '-n'), ('5',)]:
                self.compare(command, 'text', *args)
        self.assertEqual(subprocess.check_output([BUILD / 'cops', '11', 'text', '2']), b'two\r\n')

    def test_last_lines_with_absolute_numbers_and_partial_last_line(self):
        for ending in (b'', b'\n'):
            Path('text').write_bytes(b'row\n' * 38000 + b'\r\n\n' + 'done 🎶'.encode() + ending)
            for args in [('-t1',), ('--tail=3', '-n'), ('-nt4',), ('-t', '5')]:
                for command in ('11', '511'):
                    self.compare(command, 'text', *args)
            self.assertEqual(subprocess.check_output([BUILD / 'cops', '11', '-nt2', 'text'], env=self.env),
                             '38002\t\n38003\tdone 🎶\n'.encode())
        for data in (b'', b'\n', b'\n\n', b'last'):
            Path('text').write_bytes(data)
            self.compare('511', '--tail', '99', 'text')
            self.compare('11', '-nt99', 'text')

    def test_last_lines_across_read_boundaries(self):
        for n in (8191, 8192, 8193, 73728, 73729):
            Path('text').write_bytes(b'bad\xff\x00\n' + b'\n' * n + b'x\nlast')
            self.compare('11', '-nt', '3', 'text')
            self.compare('511', 'text', '-t', str(n + 2))

    def test_positions_around_block_edges_and_last_partial_line(self):
        for n in (65535, 65536, 65537, 131072):
            with self.subTest(n=n):
                Path('text').write_bytes(b'\n' * n + 'one\ntwo\r\n\nthree 🎶\nlast'.encode())
                self.compare('11', 'text', str(n), str(n + 20), '-n')
                self.compare('511', 'text', str(n + 1), str(n + 4))
                self.compare('19', f'text:{n + 3}', '-C', '2')
                self.compare('519', f'text:{n * 2}')
                self.compare('24', 'text', str(n + 4) + '-', '1-3', str(n - 1))
                self.compare('524', 'text', '2-4', str(n) + '-', '-n', '3')
                self.compare('125', 'text')
                if (BUILD / 'cops-read').exists():
                    run = subprocess.run([BUILD / 'cops-read', 'text', '1-2', f'{n+2}-{n+4}'],
                                         env=self.env, capture_output=True, check=True, timeout=10)
                    self.assertEqual(run.stdout, '\n\ntwo\r\n\nthree 🎶\n'.encode())

    def test_skip_a_long_binary_line_and_separate_repeated_ranges(self):
        Path('text').write_bytes(b'\x00\xff' * 500000 + b'\n' + b'a\n' * 100000 + b'a')
        self.compare('11', 'text', '2', '3')
        self.compare('19', 'text:100000', '-C', '0')
        self.compare('519', 'text:2000000')
        self.compare('24', 'text', '2-4', '100000-')
        self.compare('524', 'text', '3-7', '6-9', '99997-100002')
        self.compare('625', 'text')
        Path('text').write_bytes(b'\n' * 100000)
        self.compare('519', 'text:2000000')

    def test_compact_numeric_options_stay_native(self):
        Path('text').write_bytes(b'a\nb\n' * 100000 + b'last\n')
        for flag in ('-C1', '-C=1', '--context=1', '-C0'):
            self.compare('19', 'text:200000', flag)
            self.compare('519', 'text', 'b', flag, '-n3')
        for flag in ('-n2', '-n=2', '--limit=2'):
            self.compare('24', 'text', '199999-', flag)
            self.compare('524', 'text', flag)
            self.compare('8', flag, 'git')

    def test_streamed_recovery_across_flushes_and_fallback_cleanup(self):
        line = 'α🎶' * 777 + '\r'
        lines = [line if i % 3 else '' for i in range(180)] + ['end', '']
        Path('text').write_bytes(('\n'.join(lines) + '\n').encode())
        for args in ([], ['-n']):
            proc = subprocess.run([BUILD / 'cops', '11', 'text', '1', '200', *args],
                                  env=self.env, capture_output=True, check=True)
            output = proc.stdout.decode()
            self.assertEqual(len(output), 6000)
            prefix, footer = output.rsplit('\n[Rendered output: ', 1)
            text = '\n'.join(f'{i}\t{s}' if args else s for i, s in enumerate(lines, 1))
            self.assertTrue(footer.startswith(f'{len(text)} characters.'))
            offset = int(re.search(r'tail -c\+(\d+)', footer)[1])
            artifact = Path(footer.rsplit('Full text: ', 1)[1].rstrip('\n'))
            self.assertEqual(artifact.read_bytes(), text.encode())
            self.assertEqual(prefix.encode() + artifact.read_bytes()[offset-1:], text.encode())
            self.assertEqual(artifact.stat().st_mode & 0o777, 0o600)
            artifact.unlink()
        with Path('text').open('ab') as stream:
            stream.write(b'\xff')
        proc = subprocess.run([BUILD / 'cops', '11', 'text', '1', '200'], env=self.env, capture_output=True)
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(proc.stdout, b'')
        self.assertEqual(list(Path('cops/output').iterdir()), [])

    def test_split_utf8_at_complete_and_incomplete_block_boundaries(self):
        # After the five-byte prefix, split a four-byte character across each
        # buffer boundary as initial reads grow from 4 to 64 KiB.
        edges = (4096, 12288, 28672, 61440, 126976)
        for size in (4093, 4094, 4095, 4096, 65535, 69631, 69632, 69633, 131072, *(n - 6 for n in edges)):
            with self.subTest(size=size):
                content = 'x' * size + '🎻' + ('ᚙ♭終' * 25000)
                Path('text').write_text('skip\n' + content + '\ninvalid later\n')
                for args, expected in (([], content), (['-n'], '2\t' + content)):
                    proc = subprocess.run([BUILD / 'cops', '11', 'text', '2', '2', *args],
                                          env=self.env, capture_output=True, check=True)
                    output = proc.stdout.decode()
                    artifact = Path(output.rsplit('Full text: ', 1)[1].strip())
                    self.assertEqual(artifact.read_bytes(), expected.encode())
                    self.assertIn(f'{len(expected)} characters.', output)
                    artifact.unlink()

    def test_json_read_escapes_across_many_output_buffer_resizes(self):
        lines = ['\t"🌲\\\r', 'a' * 65531 + '☕', '\x1f', 'end']
        Path('text').write_bytes(('\n'.join(lines * 36)).encode())
        self.compare('511', 'text')
        self.compare('511', 'text', '1', '50')
        self.compare('511', 'text', '3', '39')

    def test_large_json_late_failure_and_closed_pipe_do_not_replay_output(self):
        Path('text').write_bytes(b'{"x": 1}\n' * 130000)
        with subprocess.Popen([BUILD / 'cops', '511', 'text'], env=self.env,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
            proc.stdout.close()
            self.assertEqual(proc.wait(timeout=15), 0)
            self.assertEqual(proc.stderr.read(), b'')
        with Path('text').open('ab') as stream:
            stream.write(b'\xff')
        failed = subprocess.run([BUILD / 'cops', '511', 'text'], env=self.env, capture_output=True)
        self.assertNotEqual(failed.returncode, 0)
        self.assertEqual(failed.stdout, b'')

    def test_json_mixed_blocks_and_no_file_writes(self):
        noise = base64.b64encode(random.Random(415).randbytes(480000))
        Path('text').write_bytes(noise + b'\n' + b'"\t\r\n' * 18000 + noise + b'!')
        self.compare('511', 'text')
        command = [BUILD / 'cops', '511', 'text']
        expected = subprocess.check_output(command, env=self.env)
        limited = subprocess.check_output(command, env=self.env,
                                          preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0)))
        self.assertEqual(limited, expected)
