from pathlib import Path
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'benchmarks'))
from context_pair import CLIP, measure, report
sys.path.pop(0)

# Stands in for cops-context. PACK and UNPACK are shell filters.
FORMATTER = """#!/bin/bash
set -o pipefail
case $1 in
    --unpack) UNPACK ;;
    --exec) shift; "$@" | PACK ;;
    *) rg "$@" | PACK ;;
esac
"""
CASES = [('numbered context', ['-n', '-C1'], ['-F', 'hit', 'src'], ''),
         ('files', ['-l'], ['-F', 'hit', 'src'], ''),
         ('plain', [], ['-F', 'absent', 'src'], ''),
         ('errors', ['-n'], ['(', 'src'], ''),
         ('errors', ['-n'], ['-F', 'hit', 'src', 'missing'], '')]
CLIPPED = ('clipped', ['-n'], ['-F', 'hit', 'src'], CLIP.replace('4001', '20'))


@unittest.skipUnless(shutil.which('rg') and shutil.which('bash'), 'requires ripgrep and Bash')
class ContextPair(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / 'src').mkdir()
        (self.root / 'src/a.c').write_text('before\nhit: one\nsrc/b.c:hit\nafter\n')
        (self.root / 'src/b.c').write_text('hit\n')

    def formatter(self, name, pack='cat', unpack='cat'):
        path = self.root / name
        path.write_text(FORMATTER.replace('UNPACK', unpack).replace('PACK', pack))
        path.chmod(0o755)
        return path

    def measure(self, after, cases):
        return measure(self.root, dict(before=self.formatter('old'), after=after), len, cases)

    def test_costs_regressions_and_checked_cases(self):
        # The longer format adds one line and still reads the older one.
        longer = self.formatter('new', "sed '1i@pad'", "sed '1{/^@pad$/d}'")
        rows, _ = self.measure(longer, [*CASES, CLIPPED])
        result = report(rows)
        self.assertEqual([row['matches'] for row in rows], [3, 2, 0, 0, 3, 1])
        self.assertEqual(result['checked'], dict(matches=9, unterminated=1, statuses={'0': 3, '1': 1, '2': 2}))
        total = result['all']
        self.assertEqual((total['longer'], total['same'], total['delta']), (4, 2, 20))
        self.assertEqual([row['delta'] for row in result['regressions']], [5] * 4)
        for name in ('raw', 'before', 'after'):
            self.assertEqual(total[name]['command'] + total[name]['output'], total[name]['total'])
        self.assertEqual(total['before']['output'], total['raw']['output'])

    def test_rejects_changed_bytes_and_status(self):
        for case, pack, message in ((CLIPPED, "sed '$a\\'", 'did not restore'),
                                    (CASES[0], "sed '$d'", 'did not restore'),
                                    (CASES[2], 'cat; true', 'exit status')):
            with self.subTest(pack=pack), self.assertRaisesRegex(ValueError, message):
                self.measure(self.formatter('new', pack), [case])


if __name__ == '__main__':
    unittest.main()
