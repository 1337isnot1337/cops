import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


BENCHMARKS = Path(__file__).resolve().parents[1] / 'benchmarks'
sys.path.insert(0, str(BENCHMARKS))
import pytest_lifecycle as trials


class ColdPytestLifecycleTests(unittest.TestCase):
    def test_registered_prompts_order_and_source_drift(self):
        previous_umask = os.umask(0o077)
        self.addCleanup(os.umask, previous_umask)
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            root = Path(tmp)
            fixture = root/'fixture'
            fixture.mkdir()
            (fixture/'source').write_text('payload')
            candidate = root/'candidate'
            candidate.mkdir()
            for name in trials.MODULES:
                (candidate/name).write_text('# dummy fixture\n')
            out = root/'output'
            flags = ['--out', str(out), '--candidate', str(candidate), '--fixture', str(fixture)]
            self.assertEqual(trials.main(['plan', *flags]), 0)
            plan = json.loads((out/'plan.json').read_text())
            expected = [p.read_text().strip() for p in sorted((trials.HERE/'dotenv_lifecycle').glob('*.txt'))]
            self.assertEqual(plan['prompts'], expected)
            self.assertEqual(plan['order'], ['1-plain','1-auto','2-auto','2-plain'])
            self.assertEqual(trials.main(['check', *flags]), 0)
            with patch.object(trials, 'measure', return_value='completed') as measure:
                self.assertEqual(trials.main(['run', *flags]), 0)
                self.assertEqual([call.args[0] for call in measure.call_args_list], plan['order'])
                with self.assertRaises(SystemExit):
                    trials.main(['run', *flags])
                self.assertEqual(measure.call_count, 4)
            (candidate/'cops_pytest_agent.py').write_text('# changed\n')
            with self.assertRaises(SystemExit):
                trials.main(['check', *flags])

    def test_observed_formats_count_only_unique_completed_pytest_items(self):
        try:
            from tree_sitter import Language, Parser
            import tree_sitter_bash
        except ImportError:
            self.skipTest('tree-sitter is optional for the reporting CLI')
        from report_pytest_lifecycle import trace_stats
        base = dict(threadId='sample', turnId='turn')
        events = [{'method':'thread/tokenUsage/updated',
                   'params':dict(base, tokenUsage={'last':{'inputTokens':123}})}]
        pairs = [('python -m pytest -q', '54 passed\n'),
                 ('pytest -q --tb=short', '... [100%]\n54 passed, 1 warning in 1.2s\n'),
                 ('pytest -q | head -1', '... [100%]\n'), ('pytest --version', 'pytest 9.2.0')]
        for i, (command, text) in enumerate(pairs):
            item = dict(id=str(i), type='commandExecution', command=command, aggregatedOutput=text)
            events += [dict(method='item/started', params=dict(base,item=item)),
                       dict(method='item/completed', params=dict(base,item=item))]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'events.jsonl'
            path.write_text(''.join(json.dumps(e)+'\n' for e in events))
            first, stats = trace_stats(path, 'sample', Parser(Language(tree_sitter_bash.language())))
        self.assertEqual(first, 123)
        self.assertEqual(dict(stats['turn']), dict(literal_pytest_commands=4, help_or_version=1,
                         with_quiet_flag=3, compact_status_lines=1, timed_ordinary_status_lines=1,
                         unclassified_outputs=1))


if __name__ == '__main__':
    unittest.main()
