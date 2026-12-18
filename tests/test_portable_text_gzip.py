"""Optional compressed text recovery is independent of JSON saves and QA logs."""
import gzip
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import cops

ROOT = Path(__file__).resolve().parents[1]
NATIVE = ROOT / 'build/cops'
PYTHON = [sys.executable, '-BS', ROOT / 'cops.py']


class TextGzipTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix='cops space ')))
        self.src = self.root / 'src'
        self.output = self.root / 'cops/output'
        self.env = dict(os.environ, PATH='', XDG_STATE_HOME=str(self.root), COPS_TEXT_GZIP='1',
                        COPS_OUTPUT_DAYS='')

    def invoke(self, command, *args, **options):
        return subprocess.run([*command, *args], cwd=self.root, env=self.env,
                              capture_output=True, timeout=15, **options)

    def recover(self, result, expected):
        self.assertEqual((result.returncode, result.stderr), (0, b''))
        text = result.stdout.decode()
        self.assertEqual(len(text), 6000)
        prefix, footer = text.rsplit('\n[Rendered output: ', 1)
        self.assertIn(f'{len(expected)} characters.', footer)
        if os.name != 'nt':
            self.assertIn('gzip -dc -- FILE | tail -c+', footer)
        offset = int(re.search(r'\+(\d{5})', footer)[1])
        path = Path(footer.rsplit('Full text: ', 1)[1].rstrip('\n'))
        self.assertEqual(path.parent, self.output)
        self.assertTrue(path.name.endswith('.txt.gz'))
        if os.name != 'nt':
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(self.output.stat().st_mode & 0o777, 0o700)
        body = gzip.decompress(path.read_bytes())
        self.assertEqual(body, expected.encode())
        self.assertEqual(prefix.encode() + body[offset - 1:], body)
        path.unlink()

    def check_cli(self, command):
        line = 'a🎻' * 3000
        self.src.write_bytes((line + '\n').encode())
        self.recover(self.invoke(command, '11', 'src', '1'), line)
        self.assertEqual(json.loads(self.invoke(command, '511', 'src').stdout)['lines'], [line])
        self.assertFalse(list(self.output.iterdir()))

        many = 'α🎻\t\r\n' * 20000 + 'last\n'
        self.src.write_bytes((many + '\n').encode())
        self.recover(self.invoke(command, '11', 'src'), many)

        if os.name == 'posix':
            import resource
            failed = self.invoke(command, '11', 'src',
                                 preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_FSIZE, (8, 8)))
            self.assertGreater(failed.returncode, 0)
            self.assertEqual(failed.stdout, b'')
            self.assertFalse(list(self.output.iterdir()))

        # Only explicit native saves additionally require an anonymous file.
        if command == [NATIVE]:
            try:
                os.close(os.open(self.root, os.O_WRONLY | os.O_TMPFILE, 0o600))
            except (AttributeError, OSError):
                return
        saved = self.root / 'saved.gz'
        self.recover(self.invoke(command, '11', 'src', '--save-gz', saved), many + f'\nSaved: {saved}')
        self.assertEqual(json.loads(gzip.decompress(saved.read_bytes()))['lines'], many.split('\n'))

    def test_python_recovery_without_external_tools(self):
        self.check_cli(PYTHON)

    def check_expiry(self, command):
        self.src.write_bytes(b'x' * 8000 + b'\n')

        def capture(days, writer=command):
            self.env['COPS_OUTPUT_DAYS'] = days
            run = self.invoke(writer, '11', 'src')
            self.assertEqual((run.returncode, run.stderr), (0, b''))
            path = Path(run.stdout.decode().split('Full text: ')[-1].strip())
            self.assertEqual(gzip.decompress(path.read_bytes()), b'x' * 8000)
            return path

        original = capture('')
        old = capture('7')
        recent = capture('7')
        saved = self.output / 'report.json.gz'
        with patch.dict(os.environ, self.env):
            qa = Path(cops.output_artifact('qa', 'qa-'))
            with cops.new_artifact('verify-', suffix='.log.gz') as (out, name):
                out.write(gzip.compress(b'log'))
            cops.save_json(saved, [1], compressed=True)
        expired = [old, qa, Path(name)]
        if command == [NATIVE]:
            expired.append(capture('7', PYTHON))
        protected = [original, saved, self.output / 'expiring-text-not-a-log.txt']
        protected[-1].write_text('mine')
        if os.name == 'posix':
            link = self.output / 'expiring-text-abcdefgh.txt'
            link.symlink_to(saved)
            protected.append(link)
            second = self.output / 'expiring-qa-abcdefgh.txt'
            os.link(original, second)
            protected.append(second)
        past = time.time() - 8 * 86400
        for path in expired + protected:
            os.utime(path, (past, past), follow_symlinks=not path.is_symlink())
        with patch.dict(os.environ, self.env), self.assertRaises(OSError):
            with cops.new_artifact():
                raise OSError('interrupted write')
        self.assertTrue(all(p.exists() for p in expired))
        for days in ('', '0', '-1', '1.5', '7days', '07', '30'):
            capture(days)
            self.assertTrue(all(p.exists() for p in expired + protected), days)
        capture('7')
        self.assertFalse(any(p.exists() for p in expired))
        self.assertTrue(all(p.exists() for p in [recent, *protected]))
        self.assertEqual(json.loads(gzip.decompress(saved.read_bytes())), [1])
        if command == [NATIVE]:
            os.utime(recent, (past, past))
            capture('7', PYTHON)
            self.assertFalse(recent.exists())

    def test_only_opted_in_recovery_files_expire(self):
        self.check_expiry(PYTHON)

    def test_cleanup_errors_do_not_hide_a_successful_capture(self):
        with patch.dict(os.environ, self.env, COPS_OUTPUT_DAYS='7'), patch('os.scandir', side_effect=OSError):
            capture = Path(cops.output_artifact('recovered'))
        self.assertEqual(gzip.decompress(capture.read_bytes()), b'recovered')

    @unittest.skipUnless(NATIVE.is_file() and shutil.which('pkg-config'), 'requires native CLI')
    def test_native_recovery_without_python(self):
        if subprocess.call(['pkg-config', '--atleast-version=1.2.9', 'zlib']):
            self.skipTest('requires native zlib')
        self.check_cli([NATIVE])
        self.check_expiry([NATIVE])

    def test_qa_is_always_plain_and_text_requires_opt_in(self):
        with patch.dict(os.environ, self.env):
            qa = Path(cops.output_artifact('qa\n', prefix='qa-'))
            self.assertEqual((qa.suffix, qa.read_bytes()), ('.txt', b'qa\n'))
            os.environ['COPS_TEXT_GZIP'] = '0'
            text = Path(cops.output_artifact('plain'))
            self.assertEqual((text.suffix, text.read_bytes()), ('.txt', b'plain'))

    def test_windows_recovery_hint_uses_decompressed_bytes(self):
        with patch.object(os, 'name', 'nt'):
            shown = cops.artifact_preview('🎻' * 7000, 7000, 'text-example.txt.gz')
        prefix, footer = shown.rsplit('\n[Rendered output: ', 1)
        self.assertIn(f'decompress FILE, start at byte +{len(prefix.encode()) + 1:05d} (1-based)', footer)

    def test_unavailable_compression_never_leaves_a_plain_capture(self):
        with patch.dict(os.environ, self.env), patch.dict(sys.modules, gzip=None):
            with self.assertRaisesRegex(cops.CopsError, 'zlib'):
                cops.output_artifact('unavailable')
        self.assertFalse(list(self.output.glob('*')))
