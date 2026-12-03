import io
import json
from pathlib import Path
from queue import Queue
import sys
import tempfile
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'benchmarks'))
from attempt_usage import attempt_record, recover_usage
from report_wheel_tuple import arm_report
from warm_session import Session
from wheel_tuple_summary import counts, extra_output, summarize_group


def event(method, **params):
    return {'method': method, 'params': params}


def meter(thread, i, c, o):
    totals = dict(inputTokens=i, cachedInputTokens=c, outputTokens=o)
    return event('thread/tokenUsage/updated', threadId=thread, turnId='t',
                 tokenUsage=dict(last=totals, total=totals))


def terminal(status):
    return event('turn/completed', threadId='owner', turn=dict(id='t', status=status))


class AttemptUsageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'attempt'
        self.path.mkdir()

    def stream(self, *records, tail=b''):
        path = self.path / 'events.jsonl'
        path.write_bytes(b''.join(json.dumps(r).encode() + b'\n' for r in records) + tail)

    def test_marked_attempt_recovers_cumulative_floor_once_despite_torn_tail(self):
        self.stream(event('thread/started', thread={'id':'owner'}), meter('owner', 100, 68, 3),
                    meter('other', 900, 800, 10), meter('owner', 130, 80, 7),
                    meter('owner', 130, 80, 7), tail=b'{"method":')
        row = arm_report(self.path, self.path, self.path, None)
        self.assertEqual(row['status'], 'interrupted_without_final_row')
        u = row['provider_usage']
        self.assertEqual(u['known'], dict(input_tokens=130, cached_input_tokens=80,
                         uncached_input_tokens=50, output_tokens=7, total_tokens=137))
        self.assertTrue(u['torn_tail'])
        self.assertEqual(u['malformed_records'], 1)
        self.assertFalse(u['exact'])
        self.assertIsNone(u['upper_bound_tokens'])
        self.assertEqual(extra_output(self.path, None), {})
        group = counts(row)
        group['complete_releases'] = 1
        group['total'] += 1000
        summary = summarize_group(group)
        self.assertEqual(summary['assignments'], 1)
        self.assertEqual(summary['tokens_per_success_lower_bound'], 1137)
        self.assertIsNone(summary['tokens_per_success'])

    def test_provider_reported_terminal_failure_preserves_usage_and_exit(self):
        for status in ('failed','interrupted'):
            with self.subTest(status=status):
                receipt = meter('owner', 83, 60, 9)
                self.stream(receipt, terminal(status))
                queue = Queue()
                for record in ({'id': 1, 'result': {'turn': {'id': 't'}}}, receipt, terminal(status)):
                    queue.put(record)
                session = Session(SimpleNamespace(stdin=io.StringIO()), queue, self.path)
                session.thread = 'owner'
                phase, _ = session.turn('test', 3)
                phase.update(stage='scored1')
                row = dict(status=status, turns=[phase], thread_id='owner')
                (self.path/'row.json').write_text(json.dumps(row))
                (self.path/'process-exit.json').write_text('{"exit_code":-9,"cleanup_requested":true}')
                arm = arm_report(self.path, self.path, self.path, None)
                u = arm['provider_usage']
                self.assertEqual((u['lower_bound_tokens'], u['upper_bound_tokens'], u['terminal_status']), (92, None, status))
                self.assertEqual((u['exit_code'], u['cleanup_requested']), (-9, True))
                self.assertEqual(counts(arm)['total'], 92)
                self.assertFalse(arm['correct'])

    def test_uncertain_owner_and_never_started_have_no_observed_cost(self):
        self.stream(event('thread/started', thread={'id':'one'}), event('thread/started', thread={'id':'two'}),
                    meter('one', 10, 4, 2))
        previous = recover_usage(self.path)
        self.assertIsNone(previous['known'])
        self.assertIsNone(previous['upper_bound_tokens'])
        missing = self.path / 'never-started'
        row = arm_report(missing, missing, missing, None)
        self.assertEqual(row['status'], 'not_started')
        self.assertEqual(counts(row)['assignments'], 0)
        self.assertEqual(counts(row)['planned_assignments'], 1)

    def test_sole_meter_in_dedicated_stream_and_duplicate_phase(self):
        self.stream(meter('owner', 35, 30, 4))
        self.assertEqual(recover_usage(self.path)['lower_bound_tokens'], 39)
        phase = dict(turn_id='t', inputTokens=35, cachedInputTokens=30, outputTokens=4)
        row = dict(status='completed', turns=[phase, phase])
        result = recover_usage(self.path, row)
        self.assertEqual(result['lower_bound_tokens'], 39)
        self.assertIsNone(result['upper_bound_tokens'])
        self.assertEqual(result['invalid_usage_records'], 1)

    def test_complete_phase_totals_and_cumulative_receipts_are_not_added(self):
        phases = [dict(inputTokens=i, cachedInputTokens=c, outputTokens=o) for i,c,o in ((100,70,4),(52,30,6))]
        row = dict(status='completed', turns=phases, thread_id='owner')
        self.stream(meter('owner', 100, 70, 4), meter('owner', 152, 100, 10), terminal('completed'))
        u = recover_usage(self.path, row)
        self.assertTrue(u['exact'])
        self.assertEqual((u['known']['total_tokens'], u['upper_bound_tokens']), (162,162))
        self.stream(meter('owner', 155, 100, 10), terminal('completed'))
        u = recover_usage(self.path, row)
        self.assertEqual(u['lower_bound_tokens'], 165)
        self.assertIsNone(u['upper_bound_tokens'])

    def test_malformed_final_file_and_regressing_usage_preserve_valid_prefix(self):
        phase = dict(inputTokens=25, cachedInputTokens=15, outputTokens=1)
        (self.path/'progress.json').write_text(json.dumps(dict(thread_id='owner', turns=[phase], status='starting')))
        (self.path/'row.json').write_text('{')
        self.stream(meter('owner', 50, 30, 2), [], meter('owner', 7, 5, 1), meter('owner', 12, 20, 0))
        self.assertEqual(attempt_record(self.path)['status'], 'invalid_final_row')
        u = recover_usage(self.path)
        self.assertEqual((u['lower_bound_tokens'], u['malformed_records'], u['invalid_usage_records']), (52,1,2))
        self.assertFalse(u['exact'])


if __name__ == '__main__':
    unittest.main()
