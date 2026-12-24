"""Skip ordinary error words cheaply without losing a build diagnostic."""
import gzip
import io
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import cops  # Adds src to the import path.
from cops_verify import SOURCE_ERROR, first_diagnostic


ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / 'build/cops'
NOISE = (b'cc -Wall -Werror -O2 -c src/a.c -o a.o\ncc -Werror=format src/error.c\n'
         b'tests/test_errors.py::test_error_page PASSED\nBuild: 0 errors, 0 warnings\n')
# Every ending SOURCE_ERROR accepts after "rror", with colors on either side.
ERRORS = [
    b'a.c:2:4: error: name', b'a.c:2: fatal error:\tname', b'a.ts(3,2): error TS2304: name',
    b'a.rs:1:4: error[E0425]: name', b'a.ts:3:2 - x:1: error\x1b[0m\x1b[90m TS2304: \x1b[0mname',
    b'a.ts:3:2: error \x1b[90mTS2304: \x1b[0mname', b'a.c:2:4: \x1b[31merror\x1b[0m: name',
    b'ld.gold: error: cannot find a.so', b'ld.lld: error: undefined symbol: f',
    b'ld.lld: error: unable to find library -lf', b'a.go:3:1: syntax error: unexpected name',
    b'a.py:7: AssertionError', b'a.py:7: AssertionError\r', b'a.py:7: \x1b[31mAssertionError\x1b[0m',
    b'a.py:7: pkg.ValueError: name', b'cc -Werror a.c:2: error: name',
]


class DiagnosticFilterTests(unittest.TestCase):
    def test_ordinary_error_words_never_reach_the_location_regex(self):
        compiled, searches = re.compile, []

        def record(pattern, *args):
            result = compiled(pattern, *args)
            if pattern != SOURCE_ERROR.encode():
                return result
            return Mock(search=lambda row: searches.append(row) or result.search(row))

        with patch('re.compile', record):
            found = first_diagnostic(io.BytesIO(NOISE * 50 + b'a.c:2: error: name\n' + NOISE))
        self.assertEqual(found, ('a.c:2: error: name',))
        self.assertEqual(searches, [b'a.c:2: error: name'])

    def test_every_error_ending_survives_ordinary_error_words(self):
        for line in ERRORS:
            shown = re.sub(rb'\x1b\[[0-9;]*m', b'', line).rstrip(b'\r').decode()
            for data in (NOISE + line + b'\n' + NOISE, NOISE + line):
                with self.subTest(data=data):
                    self.assertEqual(first_diagnostic(io.BytesIO(data)), (shown,))

    def test_paired_errors_survive_ordinary_error_words(self):
        rust = b'\x1b[1merror\x1b[0m: bad name\n  --> a.rs:1:2\n'
        cmake = b'CMake Error at a.cmake:1 (file):\n  missing -Werror file\n\n'
        self.assertEqual(first_diagnostic(io.BytesIO(NOISE + rust + NOISE)), ('error: bad name', '  --> a.rs:1:2'))
        self.assertEqual(first_diagnostic(io.BytesIO(NOISE + cmake + NOISE)),
                         ('CMake Error at a.cmake:1 (file):', '  missing -Werror file', '  missing -Werror file'))


@unittest.skipUnless(BINARY.is_file(), 'build the native CLI with make')
class NativeDiagnosticFilterTests(unittest.TestCase):
    def setUp(self):
        if b'53' not in subprocess.check_output([BINARY, '--native-ids']).split():
            self.skipTest('native verification requires zlib')
        temp = tempfile.TemporaryDirectory(prefix='cops verify ')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def check(self, data, shown):
        (self.root / 'data').write_bytes(data)
        env = dict(os.environ, XDG_STATE_HOME=str(self.root / 'state'))
        script = "import sys; sys.stdout.buffer.write(open('data', 'rb').read()); sys.exit(3)"
        child = subprocess.run([BINARY, '53', sys.executable, '-IS', '-c', script], cwd=self.root, env=env,
                               stdin=subprocess.DEVNULL, capture_output=True, timeout=20)
        self.assertEqual((child.returncode, child.stderr), (3, b''))
        *lines, path = child.stdout.splitlines()
        self.assertEqual(lines, [b'exit 3', *shown, b'...', *[b'note'] * 8])
        self.assertEqual(gzip.decompress(Path(os.fsdecode(path)).read_bytes()), data)

    def test_every_error_ending_survives_ordinary_error_words(self):
        for line in ERRORS:
            with self.subTest(line=line):
                shown = re.sub(rb'\x1b\[[0-9;]*m', b'', line).rstrip(b'\r')
                self.check(NOISE + line + b'\n' + NOISE + b'note\n' * 10, [shown])

    def test_ordinary_error_words_add_no_diagnostic(self):
        self.check(NOISE * 400 + b'note\n' * 10, [])

    def test_error_split_between_reads(self):
        line = b'a.c:2: error: name'
        for size in (4096, 16384, 65536):
            for cut in range(line.index(b'error'), line.index(b'name') + 1):
                with self.subTest(size=size, cut=cut):
                    prefix = (NOISE * (size // len(NOISE)))[:size - cut - 1]
                    prefix = prefix.ljust(size - cut - 1, b'x') + b'\n'
                    self.check(prefix + line + b'\n' + b'note\n' * 10, [line])


if __name__ == '__main__':
    unittest.main()
