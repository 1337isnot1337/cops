import contextlib
import io
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

BENCH = Path(__file__).resolve().parents[1] / 'benchmarks'
sys.path.insert(0, str(BENCH))
import compare_lifecycle as compare


class LifecycleComparison(unittest.TestCase):
    def test_offline_plan_drift_routing_and_submission_protection(self):
        with TemporaryDirectory() as temp, patch.dict(os.environ):
            root = Path(temp)
            for name in ('old', 'new'):
                runtime = root / name
                (runtime / 'build').mkdir(parents=True)
                (runtime / 'build/cops').write_bytes(b'fixture executable')
                (runtime / 'cops.py').write_text(name)
                modules = runtime if name == 'old' else runtime / 'src'
                modules.mkdir(exist_ok=True)
                (modules / 'cops_codes.py').write_text(name)
            fixture = root / 'fixture'
            fixture.mkdir()
            (fixture / 'source').write_text('original')
            out = root / 'result'
            order = ['plain', 'practiced', 'baseline', 'candidate']
            options = ['--fixture', str(fixture), '--old', str(root / 'old'), '--candidate', str(root / 'new'),
                       '--out', str(out), '--order', *order]
            calls = []

            def measure(kind, args, plan):
                name = args.out.name
                calls.append((name, kind, args.practice_scenario, os.environ.get('COPS_BENCH_SOURCE')))
                directory = args.out / kind
                directory.mkdir(parents=True)
                (directory / 'row.json').write_text('{"status":"completed"}')
                self.assertEqual(plan['fixture_sha256'], compare.lifecycle.fixture_hash(fixture))
                self.assertEqual(len(plan['briefs']), 3)
                self.assertTrue(plan['briefs'][0].endswith(compare.FIRST))
                self.assertTrue(all(p.endswith(compare.LATER) for p in plan['briefs'][1:]))

            old_mask = os.umask(0o077)
            self.addCleanup(os.umask, old_mask)
            with patch.object(compare.lifecycle, 'measure', side_effect=measure), \
                    contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(compare.main(['plan', *options]), 0)
                self.assertEqual(compare.main(['check', *options]), 0)
                self.assertEqual(calls, [])
                plan = json.loads((out / 'plan.json').read_text())
                self.assertEqual(plan['order'], order)
                self.assertEqual(plan['briefs']['practiced'], plan['briefs']['candidate'])
                self.assertEqual(len({tuple(b[1:]) for b in plan['briefs'].values()}), 1)
                for relative in ('old/cops.py', 'old/cops_codes.py', 'new/src/cops_codes.py'):
                    module = root / relative
                    original = module.read_text()
                    module.write_text('changed')
                    with self.assertRaises(SystemExit):
                        compare.main(['run', *options])
                    self.assertFalse((out / 'submissions').exists())
                    module.write_text(original)
                self.assertEqual(compare.main(['run', *options]), 0)
                for mode in ('plan', 'run'):
                    with self.assertRaises(SystemExit):
                        compare.main([mode, *options])
            self.assertEqual(calls, [('plain', 'control', 'inventory', None),
                                     ('practiced', 'treatment', 'symbols', str(root / 'new')),
                                     ('baseline', 'treatment', 'inventory', str(root / 'old')),
                                     ('candidate', 'treatment', 'inventory', str(root / 'new'))])
