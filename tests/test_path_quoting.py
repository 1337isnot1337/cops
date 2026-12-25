"""File lists, Git changes, reviews and source windows show an awkward name the same way."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import unittest

from tests.git_fixture import GitFixture

ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / 'build/cops'
# A quoted name is valid JSON. Characters that could move the cursor or reorder a line are escaped.
SHOWN = {
    'plain.txt': 'plain.txt', 'é.txt': 'é.txt', 'in"side.txt': 'in"side.txt', ' lead.txt': ' lead.txt', 'trail ': 'trail ',
    '"q".txt': r'"\"q\".txt"', r'"a\tb.txt"': r'"\"a\\tb.txt\""', 'é\t.txt': r'"é\t.txt"', 'del\x7f': r'"del\u007f"',
    'é\x9b31m.txt': r'"é\u009b31m.txt"', '\u202egnp.txt': r'"\u202egnp.txt"', 'end\u2028.txt': r'"end\u2028.txt"',
}


@unittest.skipUnless(shutil.which('rg'), 'needs ripgrep')
class PathQuotingTests(GitFixture):
    files = {name: b'one\ntwo\n' for name in SHOWN}
    commit = 'names'

    def outputs(self, *args):
        programs = [[sys.executable, ROOT / 'cops.py']] + ([[BINARY]] if BINARY.is_file() else [])
        for program in programs:
            result = subprocess.run([*program, *args], cwd=self.root, env=self.env, capture_output=True, timeout=30)
            self.assertEqual((result.returncode, result.stderr), (0, b''))
            yield result.stdout.decode().split('\n')[:-1]

    def test_expected_forms_are_unambiguous(self):
        self.assertEqual(len(set(SHOWN.values())), len(SHOWN))
        for name, shown in SHOWN.items():
            self.assertTrue(shown.isprintable())
            self.assertEqual(json.loads(shown) if shown.startswith('"') else shown, name)

    def test_file_lists_and_revisions(self):
        for args in (['21', '.*'], ['10', '-f', 'one', '--', *SHOWN], ['39']):
            for lines in self.outputs(*args):
                self.assertCountEqual(lines, SHOWN.values())

    def test_changes_and_reviews(self):
        for name in SHOWN:
            (self.root / name).write_bytes(b'one\n')
        for lines in self.outputs('32'):
            self.assertCountEqual(lines, SHOWN.values())
        for lines in self.outputs('51'):
            self.assertCountEqual(lines[2:], ['M +0 -1 ' + shown for shown in SHOWN.values()])
        for lines in self.outputs('51', '-s'):
            self.assertCountEqual(lines, [' M ' + shown for shown in SHOWN.values()])

    def test_source_windows(self):
        for lines in self.outputs('114', *[name + ':2' for name in SHOWN]):
            self.assertEqual(lines, [line for shown in SHOWN.values() for line in (shown, '@@1-2', 'one', 'two')])


if __name__ == '__main__':
    unittest.main()
