"""PR summaries count each GitHub check conclusion once."""
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tests.portable_cli import run_cli
import cops_inspect


class CheckStateTests(unittest.TestCase):
    def inspect(self, *args, **check):
        reply = dict(number=7, url='https://example.invalid/o/r/pull/7', state='OPEN', isDraft=False,
                     headRefOid='abc', mergeStateStatus='BLOCKED', reviewDecision='', statusCheckRollup=[check])
        with patch.object(cops_inspect, 'run', return_value=SimpleNamespace(stdout=json.dumps(reply))):
            result = run_cli('.', 'pr', 'inspect', 'o/r', 7, '--brief', *args)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.decode()

    def test_stale_check_counts_as_failed(self):
        stale = dict(name='build', status='COMPLETED', conclusion='STALE')
        text = self.inspect(**stale)
        self.assertIn(' failed=1 ', text)
        self.assertIn('\nfailed\tbuild\n', text)
        self.assertNotIn('unknown', text)
        self.assertEqual(json.loads(self.inspect('--json', **stale))['check_totals']['failed'], 1)

    def test_new_conclusion_stays_unknown(self):
        self.assertIn('\nunknown\tbuild\n', self.inspect(name='build', status='COMPLETED', conclusion='SOMETHING_NEW'))


if __name__ == '__main__':
    unittest.main()
