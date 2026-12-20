"""Recorded usage, including retries, without a network or a tokenizer."""
from contextlib import chdir, redirect_stderr, redirect_stdout
import gzip
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import cops


CLI = Path(__file__).resolve().parents[1] / 'cops.py'


def usage(incoming=90, cached=50, outgoing=10):
    return dict(input_tokens=incoming, cached_input_tokens=cached, output_tokens=outgoing)


def events(*rows):
    return b''.join(json.dumps(row).encode() + b'\n' for row in rows)


def turn(*counts):
    return events(dict(type='turn.started'), dict(type='turn.completed', usage=usage(*counts)))


def snapshot(*counts):
    return dict(type='event_msg', payload=dict(type='token_count', info=dict(total_token_usage=usage(*counts))))


def assistant(key, generated=4):
    return dict(type='assistant', message=dict(id=key, content='TRANSCRIPT_CANARY_72a4', usage=dict(
        input_tokens=7, cache_read_input_tokens=30, cache_creation_input_tokens=9, output_tokens=generated)))


def claude_result(key, generated, cost):
    model = dict(inputTokens=7, cacheReadInputTokens=30, cacheCreationInputTokens=9,
                 outputTokens=generated, costUSD=cost)
    return dict(type='result', subtype='success', session_id='session', uuid=key, num_turns=1,
                result='TRANSCRIPT_CANARY_72a4', usage=assistant(key, generated)['message']['usage'],
                modelUsage={'model': model}, total_cost_usd=cost)


def gemini_result(session, **overrides):
    tokens = dict(input=38, prompt=110, cached=72, candidates=6, thoughts=8, tool=3, total=127)
    tokens.update(overrides)
    model = dict(tokens=tokens, roles={'primary': dict(tokens=tokens)})
    return dict(session_id=session, response='TRANSCRIPT_CANARY_72a4',
                stats=dict(models={'TRANSCRIPT_CANARY_72a4': model}, tools=dict(totalCalls=2)))


def agy_events(session):
    first = dict(input_tokens=100, output_tokens=15, thinking_tokens=9, cache_read_tokens=0, total_tokens=115)
    last = dict(input_tokens=10, output_tokens=5, thinking_tokens=2, cache_read_tokens=80, total_tokens=15)
    tool = dict(step_index=1, step_type='tool', conversation_id=session, tool_name='TRANSCRIPT_CANARY_72a4')
    result = dict(status='SUCCESS', conversation_id=session, response='TRANSCRIPT_CANARY_72a4',
                  usage={k: first[k] + last[k] for k in first})
    return [dict(event='init', conversation_id=session),
            dict(event='step_update', step_update=dict(step_index=0, step_type='agent_response', state='DONE',
                                                       conversation_id=session, usage=first)),
            dict(event='step_update', step_update=dict(tool, state='ACTIVE')),
            dict(event='step_update', step_update=dict(tool, state='DONE')),
            dict(event='step_update', step_update=dict(step_index=2, step_type='agent_response', state='DONE',
                                                       conversation_id=session, usage=last)),
            dict(event='result', result=result)]


class TokenTotalsTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def invoke(self, *args, data=b'', error=False, status=0, isolated=False):
        if isolated:
            proc = subprocess.run([sys.executable, '-IS', CLI, *args], input=data, cwd=self.path, timeout=10,
                                  capture_output=True, env=dict(os.environ, PATH=''))
            code, out, err = proc.returncode, proc.stdout.decode(), proc.stderr.decode()
        else:
            # Duplicate detection uses fstat, so stdin needs a real file descriptor.
            stdout, stderr = io.StringIO(), io.StringIO()
            with (chdir(self.path), patch.dict(os.environ, PATH=''),
                  tempfile.TemporaryFile(mode='w+', encoding='utf-8') as stream,
                  patch.object(sys, 'stdin', stream), patch.object(sys, 'argv', [str(CLI), *map(str, args)]),
                  redirect_stdout(stdout), redirect_stderr(stderr)):
                stream.buffer.write(data)
                stream.seek(0)
                try:
                    code = cops.main()
                except SystemExit as exc:
                    code = exc.code
            out, err = stdout.getvalue(), stderr.getvalue()
        self.assertNotIn('TRANSCRIPT_CANARY_72a4', out + err)
        self.assertNotIn('Traceback', err)
        self.assertEqual(code, 2 if error else status, err)
        if error:
            self.assertEqual(out, '')
            self.assertTrue(err)
        else:
            self.assertFalse(err)
        return out.splitlines()

    def test_gemini_counts_each_model_once_and_prices_thoughts_as_output(self):
        report = gemini_result('TRANSCRIPT_CANARY_72a4')
        report['stats']['models']['second'] = dict(tokens=dict(
            input=40, prompt=50, cached=10, candidates=7, thoughts=0, tool=0, total=57))
        (self.path / 'full.gz').write_bytes(gzip.compress(json.dumps(report, indent=2).encode()))
        self.assertEqual(self.invoke('56', '-d', 'full.gz', isolated=True),
                         ['163 in 82 cached 21 out 184 total 102 without cache',
                          '81 plain 82 read 0 write 21 out 2 tool calls 3 tool input 8 thoughts'])
        out = json.loads(self.invoke('556', '-dp', '-w.05,5', 'full.gz', '::', '-',
                                     data=events(gemini_result('other')), isolated=True)[0])
        before = out['before']
        self.assertEqual(before['format'], 'gemini-cli')
        self.assertEqual(before['tool_input_tokens'], 3)
        self.assertEqual(before['thought_tokens'], 8)
        self.assertEqual(before['weighted_tokens'], 190.1)
        self.assertEqual(out['pairs']['weighted_tokens']['lower'], 1)

    def test_gemini_tool_counts_separate_reads_and_shell_calls_across_files(self):
        stats = gemini_result('first')
        stats['stats']['tools'] = dict(totalCalls=8, byName={
            'read_file': {'count': 4}, 'run_shell_command': {'count': 2},
            'TRANSCRIPT_CANARY_72a4': {'count': 2}})
        (self.path / 'a').write_bytes(events(stats))
        (self.path / 'b').write_bytes(events(gemini_result('totals-only')))
        data = events(gemini_result('after'))
        row = json.loads(self.invoke('556', '-d', 'a', 'b', '::', '-', data=data)[0])
        self.assertEqual(row['before']['tool_calls'], 10)
        self.assertEqual(row['before']['tool_counts'], {'read_file': 4, 'run_shell_command': 2, 'other': 4})
        self.assertEqual(row['after']['tool_counts'], {'other': 2})
        self.assertNotIn('tool_counts', json.loads(self.invoke('556', 'a')[0]))
        for bad in (True, -1, 9):
            stats['stats']['tools']['byName']['read_file']['count'] = bad
            self.invoke('556', '-d', '-', data=events(stats), error=True)

    def test_antigravity_only_completed_tools_contribute_to_the_breakdown(self):
        rows = agy_events('first')
        for update in rows[2:4]:
            update['step_update']['tool_name'] = 'read_file'
        rows.insert(3, rows[2])
        rows.insert(-1, dict(event='step_update', step_update=dict(
            step_index=3, step_type='tool', conversation_id='first', state='DONE', tool_name='run_command')))
        (self.path / 'a').write_bytes(events(*rows))
        row = json.loads(self.invoke('556', '-d', 'a', '-', data=events(*agy_events('second')))[0])
        self.assertEqual(row['tool_counts'], {'read_file': 1, 'run_command': 1, 'other': 1})
        self.assertEqual(row['tool_calls'], 3)
        self.assertEqual(row['total_tokens'], 420)

    def test_gemini_rejects_overlaps_inconsistent_counters_and_incomplete_comparisons(self):
        good = gemini_result('a')
        (self.path / 'a').write_bytes(events(good))
        self.invoke('56', 'a', '::', '-', data=events(good), error=True)
        self.invoke('56', '-', data=events(good, gemini_result('b')), error=True)
        for change in (dict(total=120), dict(input=39), dict(cached=111), dict(candidates=True),
                       dict(tool=-1), dict(thoughts=2**63)):
            self.invoke('56', '-', data=events(gemini_result('b', **change)), error=True)
        failed = dict(gemini_result('b'), error={'message': 'TRANSCRIPT_CANARY_72a4'})
        self.assertIn('incomplete 1', self.invoke('56', '-', data=events(failed))[0])
        self.invoke('56', 'a', '::', '-', data=events(failed), error=True)
        self.invoke('56', '--usd', 'a', error=True)
        stream = events(dict(type='init', session_id='b', model='TRANSCRIPT_CANARY_72a4'),
                        dict(type='result', status='success', stats=dict(total_tokens=127)))
        self.invoke('56', '-', data=stream, error=True)

    def test_antigravity_total_excludes_cache_reads_and_already_includes_thoughts(self):
        stream = agy_events('TRANSCRIPT_CANARY_72a4')
        self.assertEqual(self.invoke('56', '-d', '-', data=events(*stream)),
                         ['190 in 80 cached 20 out 210 total 130 without cache',
                          '110 plain 80 read 0 write 20 out 1 tool calls 11 thoughts'])
        (self.path / 'a').write_bytes(events(*stream))
        self.assertEqual(json.loads(self.invoke('556', '-d', '-',
                                                data=events(*stream[:2], *stream[4:]))[0])['tool_calls'], 0)
        after = agy_events('b')
        for row in [after[4]['step_update'], after[5]['result']]:
            row['usage']['cache_read_tokens'] = 30
        result = json.loads(self.invoke('556', '-dp', '-w.05,5', 'a', '::', '-', data=events(*after))[0])
        self.assertEqual(result['before']['format'], 'antigravity-cli')
        self.assertEqual(result['before']['reported_total_tokens'], 130)
        self.assertEqual(result['before']['thought_tokens'], 11)
        self.assertEqual(result['before']['weighted_tokens'], 214)
        self.assertEqual(result['pairs']['uncached_plus_output']['equal'], 1)
        self.assertEqual(result['pairs']['total_tokens']['lower'], 1)
        self.invoke('56', 'a', '::', '-', data=events(*stream), error=True)

    def test_antigravity_requires_matching_steps_and_final_usage(self):
        rows = agy_events('a')
        for bad in (rows[:-1], rows[1:], rows + rows[-1:], rows[:3] + rows[4:],
                    rows[:1] + agy_events('b')[1:], rows[:2] + rows[1:], rows[:1] + rows[2:]):
            self.invoke('56', '-', data=events(*bad), error=True)
        for key, value in [('total_tokens', 210), ('thinking_tokens', 22), ('cache_read_tokens', 40),
                           ('input_tokens', True), ('output_tokens', -1)]:
            rows = agy_events('a')
            rows[-1]['result']['usage'][key] = value
            self.invoke('56', '-', data=events(*rows), error=True)
        (self.path / 'a').write_bytes(events(*agy_events('a')))
        failed = agy_events('b')
        failed[-1]['result']['status'] = 'ERROR'
        self.assertIn('incomplete 1', self.invoke('56', '-', data=events(*failed))[0])
        self.invoke('56', 'a', '::', '-', data=events(*failed), error=True)

    def test_complete_turns_include_all_supplementary_runs(self):
        (self.path / 'one.gz').write_bytes(gzip.compress(turn() + turn()))
        (self.path / 'two').write_bytes(turn(65, 55, 35))
        args = ('one.gz', 'two', '::', '-')
        data = turn(115, 30, 35)
        self.assertEqual(self.invoke('56', *args, data=data),
                         ['300→150 total -50.00%', '145→120 without cache -17.24%'])
        obj = json.loads(self.invoke('556', *args, data=data)[0])
        self.assertEqual(obj['before']['input_tokens'], 245)
        self.assertEqual(obj['before']['cached_input_tokens'], 155)
        self.assertEqual(obj['after']['output_tokens'], 35)
        self.assertEqual(obj['saved_percent']['total_tokens'], 50)

    def test_paired_logs_can_disagree_with_the_total(self):
        for name, data in [('a', turn(900, 850, 100)), ('b', turn(80, 20, 20)), ('c', turn(45, 5, 5)),
                           ('x', turn(400, 200, 100)), ('y', turn(100, 80, 10))]:
            (self.path / name).write_bytes(data)
        # One large decrease outweighs two increases. The last pair ties without hits.
        args = ('a', 'b', 'c', '::', 'x', 'y', '-')
        data = turn(55, 15, 5)
        base = self.invoke('56', *args, data=data)
        lines = self.invoke('56', '-p', *args, data=data)
        self.assertEqual(lines[:-1], base)
        self.assertEqual(lines[-1], '1/3 lower total, 1/3 lower without cache (1 tie)')
        obj = json.loads(self.invoke('556', '--paired', '-w0,5', '-m0', *args, data=data, status=1)[0])
        self.assertEqual(obj['pairs']['total_tokens'], dict(lower=1, equal=0, higher=2))
        self.assertEqual(obj['pairs']['uncached_plus_output'], dict(lower=1, equal=1, higher=1))
        self.assertEqual(obj['pairs']['weighted_tokens'], dict(lower=1, equal=1, higher=1))
        self.assertNotIn('leave_one_out', obj['pairs'])
        self.assertNotIn('median_saved_percent', obj['pairs'])
        detailed = self.invoke('56', '-dp', '-w0,5', *args, data=data)
        summary = next(line for line in detailed if 'lower total' in line)
        self.assertIn('1/3 lower total, median +10.00%', summary)
        self.assertIn('1/3 lower weighted (1 tie), median +0.00%', summary)
        detail = json.loads(self.invoke('556', '-dp', '-w0,5', *args, data=data)[0])
        self.assertEqual(detail['pairs']['median_saved_percent'], dict(
            total_tokens=-10, uncached_plus_output=0, weighted_tokens=0))
        ranges = detail['pairs']['leave_one_out']
        self.assertEqual(ranges['total_tokens']['min'], dict(omitted_pair=1, saved_percent=-2000 / 150))
        self.assertEqual(ranges['total_tokens']['max'], dict(omitted_pair=2, saved_percent=49000 / 1050))
        self.assertEqual(ranges['uncached_plus_output']['max'], dict(omitted_pair=1, saved_percent=40))
        self.assertEqual(ranges['weighted_tokens']['min'], dict(omitted_pair=2, saved_percent=-15000 / 615))
        self.assertEqual(obj['pairs']['count'], 3)
        self.assertGreater(obj['saved_percent']['total_tokens'], 0)
        self.assertFalse(obj['meets_minimum'])
        self.invoke('56', '-p', 'a', 'b', error=True)
        self.invoke('56', '-p', 'a', 'b', '::', 'x', error=True)

    def test_paired_claude_prices_and_shared_messages(self):
        (self.path / 'a').write_bytes(events(claude_result('one', 4, .1), claude_result('two', 4, .2)))
        (self.path / 'b').write_bytes(events(claude_result('three', 4, .4)))
        (self.path / 'x').write_bytes(events(claude_result('four', 4, .3)))
        args = ('a', 'b', '::', 'x', '-')
        data = events(claude_result('five', 9, .2))
        obj = json.loads(self.invoke('556', '-p', '--usd', *args, data=data)[0])
        self.assertEqual(obj['pairs']['reported_cost_usd'], dict(lower=1, equal=1, higher=0))
        self.assertEqual(obj['pairs']['total_tokens'], dict(lower=1, equal=0, higher=1))
        self.assertEqual(self.invoke('56', '-p', '--usd', *args, data=data)[-1], '1/2 lower USD (1 tie)')
        self.assertIn('1/2 lower USD (1 tie), median -25.00%', self.invoke('56', '-dp', '--usd', *args, data=data)[-1])
        detail = json.loads(self.invoke('556', '-dp', '--usd', *args, data=data)[0])
        costs = detail['pairs']['leave_one_out']['reported_cost_usd']
        self.assertEqual(detail['pairs']['median_saved_percent']['reported_cost_usd'], 25)
        self.assertEqual(costs['min'], dict(omitted_pair=2, saved_percent=0))
        self.assertEqual(costs['max'], dict(omitted_pair=1, saved_percent=50))
        for name in ('a', 'b'):
            (self.path / name).write_bytes(events(assistant('shared'), assistant(name)))
        self.invoke('56', *args, data=data)
        self.invoke('56', '-p', *args, data=data, error=True)

    def test_leave_one_out_requires_two_pairs_and_nonzero_remaining_baselines(self):
        (self.path / 'a').write_bytes(turn(110, 110, 0))
        (self.path / 'b').write_bytes(turn())
        (self.path / 'x').write_bytes(turn())
        data = turn(45, 5, 5)
        one = json.loads(self.invoke('556', '-dp', 'a', '::', '-', data=data)[0])
        self.assertNotIn('leave_one_out', one['pairs'])
        self.assertNotIn('median_saved_percent', one['pairs'])
        many = json.loads(self.invoke('556', '-dp', 'a', 'b', '::', 'x', '-', data=data)[0])
        self.assertIsNone(many['pairs']['median_saved_percent']['uncached_plus_output'])
        text = self.invoke('56', '-dp', 'a', 'b', '::', 'x', '-', data=data)
        self.assertIn('median n/a', text[-1])
        ranges = many['pairs']['leave_one_out']
        self.assertIsNone(ranges['uncached_plus_output'])
        self.assertEqual(ranges['total_tokens']['max'], dict(omitted_pair=1, saved_percent=50))

    def test_rollout_snapshots_are_cumulative(self):
        data = events(dict(type='session_meta', payload=dict(id='thread')),
                      dict(type='event_msg', payload=dict(type='token_count', info=None)),
                      snapshot(60, 45), snapshot(60, 45), snapshot(100, 80, 12),
                      dict(type='response_item', payload=dict(text='TRANSCRIPT_CANARY_72a4')))
        self.assertEqual(self.invoke('56', '-', data=data),
                         ['100 in 80 cached 12 out 112 total 32 without cache'])
        self.invoke('56', '-', data=events(snapshot(), snapshot(100, 49, 12)), error=True)
        self.invoke('56', '-', data=events(snapshot(100, 0), snapshot(101, 100)), error=True)

    def test_codex_cache_writes_and_distinct_usage_updates(self):
        def row(incoming, cached, writes):
            event = snapshot(incoming, cached)
            event['payload']['info']['total_token_usage']['cache_write_input_tokens'] = writes
            return event

        first, last = row(60, 45, 5), row(90, 50, 8)
        data = events(first, first, last, last)
        usage = json.loads(self.invoke('556', '-d', '-w.1,5,2', '-', data=data)[0])
        self.assertEqual((usage['plain_input_tokens'], usage['cache_creation_input_tokens']), (32, 8))
        self.assertEqual((usage['total_tokens'], usage['uncached_plus_output'], usage['weighted_tokens']),
                         (100, 50, 103))
        self.assertEqual(usage['usage_updates'], 2)
        self.assertIn('2 usage updates', self.invoke('56', '-d', '-', data=data)[1])
        self.assertEqual(self.invoke('56', '-', data=data), self.invoke('56', '-', data=events(snapshot())))
        for bad in [row(90, 50, n) for n in (41, -1, True, '1', 4)] + [row(65, 50, 6)]:
            self.invoke('56', '-', data=events(first, bad), error=True)

    def test_first_update_is_counted_once_per_codex_file(self):
        cold, warm = snapshot(80, 0, 4), snapshot(80, 64, 4)
        (self.path / 'a').write_bytes(events(cold, cold, snapshot(180, 80, 11)))
        data = events(warm, warm, snapshot(150, 104, 9))
        row = json.loads(self.invoke('556', '-d', 'a', '-', data=data)[0])
        self.assertEqual(row['usage_updates'], 4)
        self.assertEqual(row['first_update'], dict(input_tokens=160, cached_input_tokens=64,
                         cache_creation_input_tokens=0, output_tokens=8, uncached_plus_output=104))
        self.assertEqual(row['uncached_plus_output'] - row['first_update']['uncached_plus_output'], 62)
        self.assertNotIn('first_update', json.loads(self.invoke('556', '-', data=data)[0]))
        self.assertNotIn('first_update', json.loads(self.invoke('556', '-d', '-', data=turn())[0]))

    def test_sessions_require_valid_ids_and_flag_incomplete_usage(self):
        def meta(key):
            return dict(type='session_meta', payload=dict(id=key))

        for key in (None, False, '', '   '):
            self.invoke('56', '-', data=events(meta('fork'), meta(key), snapshot()), error=True)
        (self.path / 'original').write_bytes(events(meta('a'), snapshot()))
        self.invoke('56', 'original', '-', data=events(meta('a'), snapshot()), error=True)
        for flag in ('turn_aborted', 'error', 'task_started'):
            data = events(snapshot(), dict(type='event_msg', payload=dict(type=flag)))
            self.assertIn('incomplete', self.invoke('56', '-', data=data)[0])
            self.invoke('56', 'original', '::', '-', data=data, error=True)

    def test_saved_codex_final_answer_needs_a_new_usage_snapshot(self):
        def notice(tag, **fields):
            return dict(type='event_msg', payload=dict(type=tag, **fields))

        start, end = notice('task_started'), notice('task_complete')
        answer = dict(type='response_item', payload=dict(type='message', role='assistant', phase='final_answer'))
        first, last = snapshot(), snapshot(180, 100, 20)
        last['payload']['info']['total_token_usage'].update(reasoning_output_tokens=4, total_tokens=200)
        base = events(start, answer, first, end)
        (self.path / 'full').write_bytes(events(last))
        for suffix in ([start, answer, end], [start, first, notice('task_complete', last_agent_message='answer')],
                       [start, notice('agent_message', phase='final_answer'), end, first],
                       [start, answer, end, first, start, answer, last, end]):
            data = base + events(*suffix)
            self.assertEqual(json.loads(self.invoke('556', '-d', '-', data=data)[0])['incomplete'], 1)
            self.invoke('56', 'full', '::', '-', data=data, error=True)
        for suffix in ([start, last, answer, end], [start, answer, end, first, last]):
            data = base + events(*suffix)
            self.assertIn('200→200 total', self.invoke('56', '-', '::', 'full', data=data)[0])
        self.invoke('56', '-', '::', 'full', data=events(first, answer))
        self.invoke('56', '-', '::', 'full', data=base + events(start, end))

    def test_savings_threshold_uses_unrounded_total_cost(self):
        (self.path / 'before').write_bytes(turn(9000, 8800, 1000))
        args = ('556', '-m40', 'before', '::', '-')
        for gross, expected in ((6000, True), (6001, False)):
            row = self.invoke(*args, data=turn(gross - 1, 0, 1), status=int(not expected))
            self.assertIs(json.loads(row[0])['meets_minimum'], expected)
        self.invoke('56', '-m40', 'before', error=True)
        self.invoke('56', '-m101', 'before', '::', '-', data=turn(), error=True)

    def test_one_claude_message_can_span_many_records(self):
        (self.path / 'a').write_bytes(events(assistant('m'), assistant('m'), assistant('n')))
        data = events(assistant('m'), assistant('p', 6))
        result = json.loads(self.invoke('tokens', '--json', 'a', '-', data=data)[0])
        self.assertEqual([result[k] for k in ('input_tokens', 'cached_input_tokens', 'output_tokens',
                                             'total_tokens', 'uncached_plus_output')], [138, 90, 14, 152, 62])
        self.invoke('56', 'a', '-', data=events(assistant('m', 6)), error=True)

    def test_app_server_counts_usage_once_and_checks_turns(self):
        def notice(method, **params):
            return dict(method=method, params=dict(threadId='demo', **params))

        def turn_rows(key, n):
            def usage_row(m):
                return dict(inputTokens=90*m, cachedInputTokens=50*m, cacheWriteInputTokens=3*m,
                            outputTokens=10*m, totalTokens=100*m)
            return [
                notice('turn/started', turn=dict(id=key, status='inProgress')),
                notice('item/completed', turnId=key, item=dict(type='commandExecution', id='a',
                                                              command='bash -c "29 TRANSCRIPT_CANARY_72a4"')),
                notice('item/completed', turnId=key, item=dict(type='fileChange', id='b')),
                notice('thread/tokenUsage/updated', turnId=key, tokenUsage=dict(total=usage_row(n), last=usage_row(1))),
                notice('turn/completed', turn=dict(id=key, status='completed', error=None)),
            ]

        start = [dict(id=0, result={}), dict(method='thread/started', params=dict(thread=dict(id='demo')))]
        first, second = turn_rows('one', 1), turn_rows('two', 2)
        data = events(*start, *first[:-1], first[-2], first[-1], *second)
        (self.path / 'run.gz').write_bytes(gzip.compress(data))
        row = json.loads(self.invoke('556', '-d', 'run.gz')[0])
        self.assertEqual((row['format'], row['total_tokens'], row['uncached_plus_output']), ('codex-app', 200, 100))
        self.assertEqual((row['plain_input_tokens'], row['cache_creation_input_tokens']), (74, 6))
        self.assertEqual(row['usage_updates'], 2)
        self.assertEqual(row['first_update'], dict(input_tokens=90, cached_input_tokens=50,
                         cache_creation_input_tokens=3, output_tokens=10, uncached_plus_output=50))
        self.assertEqual((row['tool_calls'], row['command_executions'], row['file_change_items']), (4, 2, 2))
        self.assertNotIn('exec_tool_calls', row)
        self.assertEqual(row['numeric_commands'], {'29': 2})
        # An asynchronous command may finish during a later turn or after the last.
        pending = notice('item/started', turnId='one', item=dict(type='commandExecution', id='c',
                         command='53 TRANSCRIPT_CANARY_72a4', status='inProgress'))
        done = notice('item/completed', turnId='one', item=dict(pending['params']['item'], status='failed',
                                                              exitCode=130))
        early = [*start, first[0], pending, *first[1:]]
        for rows in [[*early, second[0], done, *second[1:]], [*early, *second, done]]:
            row = json.loads(self.invoke('556', '-d', '-', data=events(*rows))[0])
            self.assertEqual((row['command_executions'], row['tool_calls'], row['late_commands']), (3, 5, 1))
            self.assertEqual(row['numeric_commands'], {'29': 2, '53': 1})
            self.assertEqual(row['total_tokens'], 200)
        unfinished = json.loads(self.invoke('556', '-d', '-', data=events(*early))[0])
        self.assertEqual((unfinished['unfinished_commands'], unfinished['command_executions']), (1, 1))
        changed = notice('item/completed', turnId='one', item=dict(done['params']['item'], command='8 other'))
        for rows in [[*start, *first, done], [*early, done, done], [*early, changed], [*early, pending]]:
            self.invoke('56', '-', data=events(*rows), error=True)
        retry = notice('error', willRetry=True)
        self.invoke('56', '-', data=events(*start, first[0], retry, *first[1:]))
        for other in [data, events(dict(type='session_meta', payload=dict(id='demo')), snapshot()),
                      events(dict(type='thread.started', thread_id='demo')) + turn()]:
            for names in [('run.gz', '::', '-'), ('-', '::', 'run.gz')]:
                self.invoke('56', *names, data=other, error=True)
        conflict = json.loads(json.dumps(first[-2]))
        conflict['params']['tokenUsage']['last']['cacheWriteInputTokens'] = 2
        final = notice('item/completed', turnId='one', item=dict(type='agentMessage', phase='final_answer'))
        self.invoke('56', '-', data=events(*start, *first[:3], final, *first[3:]))
        for rows in [first[:-1], first[:3] + first[-1:], second, first + first,
                     [*first[:-1], final, first[-1]],
                     [*first[:-1], conflict, first[-1]], [*first, notice('error', willRetry=False)],
                     [*first[:-1], notice('turn/completed', turn=dict(id='one', status='failed'))],
                     [first[0], dict(first[1], params=dict(first[1]['params'], threadId='wrong')), *first[2:]],
                     [*first, *second[:3], first[-2], second[-1]], [*first, snapshot()]]:
            self.invoke('56', '-', data=events(*start, *rows), error=True)

    def test_claude_stream_uses_final_counts_and_per_result_cost(self):
        init = dict(type='system', subtype='init', session_id='session')
        early = dict(assistant('m', 1), parent_tool_use_id=None, session_id='session')
        early['message']['content'] = [dict(type='tool_use', id='call')]
        first, second = claude_result('a', 21, .04), claude_result('b', 22, .05)
        second['model_usage_since_last_result'] = second['modelUsage']
        second['modelUsage'] = {'model': dict(inputTokens=14, cacheReadInputTokens=60,
                                              cacheCreationInputTokens=18, outputTokens=43, costUSD=.09)}
        second['total_cost_usd'] = .09
        start = events(init, early, early, first)
        end = events(init, dict(assistant('n', 1), session_id='session'), second)
        (self.path / 'first.gz').write_bytes(gzip.compress(start))
        row = json.loads(self.invoke('556', '-d', 'first.gz', '-', data=end)[0])
        self.assertEqual((row['format'], row['num_turns'], row['tool_calls']), ('claude-cli', 2, 1))
        self.assertEqual((row['total_tokens'], row['output_tokens']), (135, 43))
        self.assertAlmostEqual(row['reported_cost_usd'], .09)
        self.assertIn('2 turns 0.09 USD', self.invoke('56', '-d', '-', data=start + end)[1])
        del second['model_usage_since_last_result']
        self.assertIsNone(json.loads(self.invoke('556', '-d', '-', data=events(second))[0])['reported_cost_usd'])
        self.assertIn('n/a USD', self.invoke('56', '-d', 'first.gz', '-', data=events(second))[1])

    def test_claude_write_durations_come_from_each_final_result(self):
        def result(key, short, long):
            row = claude_result(key, 4, .1)
            row['usage']['cache_creation'] = dict(ephemeral_5m_input_tokens=short, ephemeral_1h_input_tokens=long)
            return row

        (self.path / 'first.gz').write_bytes(gzip.compress(events(result('first', 3, 6))))
        data = events(result('second', 0, 9), claude_result('old', 4, .1), result('low', 1, 7),
                      result('high', 2, 8), result('bool', True, 8), result('negative', -1, 10))
        row = json.loads(self.invoke('556', '-d', 'first.gz', '-', data=data)[0])
        self.assertEqual(row['cache_creation_input_tokens'], 63)
        self.assertEqual(row['cache_creation'], dict(ephemeral_5m_input_tokens=3, ephemeral_1h_input_tokens=15,
                                                    unclassified_input_tokens=45))
        self.assertEqual(row['reported_cost_usd'], .7)
        self.assertNotIn('cache_creation', json.loads(self.invoke('556', '-', data=data)[0]))

    def test_claude_thoughts_are_part_of_output_and_need_complete_counts(self):
        first, second = claude_result('a', 4, .1), claude_result('b', 7, .2)
        first['usage']['output_tokens_details'] = dict(thinking_tokens=4)
        second['usage']['output_tokens_details'] = dict(thinking_tokens=2)
        (self.path / 'first').write_bytes(events(first))
        both = events(first, second)
        row = json.loads(self.invoke('556', '-d', '-', data=both)[0])
        self.assertEqual((row['total_tokens'], row['output_tokens'], row['thought_tokens']), (103, 11, 6))
        self.assertEqual(row['reported_cost_usd'], .3)
        self.assertIn('4→2 thoughts', self.invoke('56', '-d', 'first', '::', '-', data=events(second))[2])
        for detail in (None, {}, dict(thinking_tokens=-1), dict(thinking_tokens=True), dict(thinking_tokens=8)):
            second['usage']['output_tokens_details'] = detail
            row = json.loads(self.invoke('556', '-d', 'first', '-', data=events(second))[0])
            self.assertNotIn('thought_tokens', row)
            self.assertEqual(row['output_tokens'], 11)
        second['usage']['output_tokens_details'] = dict(thinking_tokens=0)
        self.assertEqual(json.loads(self.invoke('556', '-d', '-', data=events(second))[0])['thought_tokens'], 0)

    def test_claude_cumulative_usage_cannot_pass_a_token_comparison(self):
        first, resumed = claude_result('a', 21, .04), claude_result('b', 22, .05)
        resumed['model_usage_since_last_result'] = resumed['modelUsage']
        resumed['modelUsage'] = {'model': dict(inputTokens=14, cacheReadInputTokens=60,
                                               cacheCreationInputTokens=18, outputTokens=43, costUSD=.09)}
        resumed['total_cost_usd'] = .09
        (self.path / 'first').write_bytes(events(first))
        self.invoke('56', 'first', '::', '-', data=events(resumed))
        resumed['usage'] = {k: v + first['usage'][k] for k, v in resumed['usage'].items()}
        row = json.loads(self.invoke('556', '-d', 'first', '-', data=events(resumed))[0])
        self.assertEqual((row['total_tokens'], row['incomplete']), (202, 1))
        self.assertIsNone(row['reported_cost_usd'])
        self.invoke('56', 'first', '::', '-', data=events(resumed), error=True)
        self.invoke('56', '-', '::', 'first', data=events(resumed), error=True)
        # A helper can be listed with zero usage in only one table.
        resumed['model_usage_since_last_result']['idle'] = dict(
            inputTokens=0, cacheReadInputTokens=0, cacheCreationInputTokens=0, outputTokens=0, costUSD=0)
        self.invoke('56', 'first', '::', '-', data=events(resumed), error=True)
        self.invoke('56', '-', '::', 'first', data=events(resumed), error=True)
        other = dict(resumed, session_id='another')
        self.invoke('56', 'first', '::', '-', data=events(other))
        del resumed['modelUsage']
        self.invoke('56', 'first', '::', '-', data=events(resumed))

    def test_claude_new_helper_missing_from_increment(self):
        # 50 tokens in the earlier result, 60 more on the main model and 7 on a new helper.
        first = claude_result('first', 4, .02)
        resumed = claude_result('resumed', 14, .03)
        resumed['model_usage_since_last_result'] = resumed['modelUsage']
        resumed['modelUsage'] = dict(
            model=dict(inputTokens=14, cacheReadInputTokens=60, cacheCreationInputTokens=18,
                       outputTokens=18, costUSD=.05),
            helper=dict(inputTokens=4, cacheReadInputTokens=2, cacheCreationInputTokens=0,
                        outputTokens=1, costUSD=.01))
        resumed['total_cost_usd'] = .06
        (self.path / 'first').write_bytes(events(first))
        for cumulative in (False, True):
            past = first['usage'] if cumulative else {}
            resumed['usage'] = {k: v + past.get(k, 0) for k, v in dict(
                input_tokens=11, cache_read_input_tokens=32, cache_creation_input_tokens=9, output_tokens=15).items()}
            row = json.loads(self.invoke('556', '-d', 'first', '-', data=events(resumed))[0])
            self.assertEqual((row['total_tokens'], row['incomplete']), (167, 1) if cumulative else (117, 0))
            self.invoke('56', 'first', '::', '-', data=events(resumed), error=cumulative)
            self.invoke('56', '-', '::', 'first', data=events(resumed), error=cumulative)

    def test_claude_secondary_model_and_sparse_counts(self):
        result = claude_result('a', 21, .04)
        helper = dict(inputTokens=4, cacheReadInputTokens=2, cacheCreationInputTokens=0,
                      outputTokens=1, costUSD=.01)
        main = dict(inputTokens=3, cacheReadInputTokens=28, cacheCreationInputTokens=9,
                    outputTokens=20, costUSD=.03)
        result['model_usage_since_last_result'] = dict(main=main, helper=helper)
        row = json.loads(self.invoke('556', '-d', '-', data=events(result))[0])
        self.assertEqual((row['total_tokens'], row['incomplete'], row['reported_cost_usd']), (67, 0, .04))
        prior = claude_result('p', 10, .02)
        for recent in (dict(main=main), dict(main=main, helper={'inputTokens': 4}),
                       dict(main=main, helper=dict(helper, outputTokens=2))):
            result.update(modelUsage=dict(main=main, helper=helper), model_usage_since_last_result=recent)
            row = json.loads(self.invoke('556', '-d', '-', data=events(prior, result))[0])
            self.assertEqual((row['total_tokens'], row['incomplete']), (123, 0))
            self.assertIsNone(row['reported_cost_usd'])
        # An omitted helper alone cannot establish overlap after a reset,
        # even if its counters happen to match the prior invocation.
        previous = claude_result('previous', 1, .01)
        previous.update(modelUsage=dict(helper=helper), usage=dict(
            input_tokens=4, cache_read_input_tokens=2, cache_creation_input_tokens=0, output_tokens=1))
        result.update(model_usage_since_last_result=dict(main=main))
        row = json.loads(self.invoke('556', '-d', '-', data=events(previous, result))[0])
        self.assertEqual((row['total_tokens'], row['incomplete']), (74, 0))
        # Explicit zero counters identify the idle model across a switch.
        idle = dict.fromkeys(helper, 0)
        result.update(model_usage_since_last_result=dict(main=main, helper=idle))
        (self.path / 'previous').write_bytes(events(previous))
        self.invoke('56', 'previous', '::', '-', data=events(result), error=True)
        self.invoke('56', '-', '::', 'previous', data=events(result), error=True)
        no_work = dict(previous, uuid='noop', model_usage_since_last_result=dict(helper=idle))
        row = json.loads(self.invoke('556', '-d', '-', data=events(previous, no_work))[0])
        self.assertEqual((row['total_tokens'], row['incomplete']), (14, 1))
        # Simulate omitted auxiliary work on the same model after a counter reset.
        result.update(modelUsage=prior['modelUsage'], usage=prior['usage'],
                      model_usage_since_last_result={'model': dict(helper)})
        row = json.loads(self.invoke('556', '-d', '-', data=events(prior, result))[0])
        self.assertEqual((row['total_tokens'], row['incomplete']), (112, 0))
        self.assertIsNone(row['reported_cost_usd'])

    def test_claude_permission_denials_are_separate_from_recorded_calls(self):
        first, second = claude_result('a', 21, .04), claude_result('b', 22, .05)
        first['permission_denials'] = [dict(tool_name='Bash', tool_input={'command': 'TRANSCRIPT_CANARY_72a4'}),
                                      dict(tool_name='TRANSCRIPT_CANARY_72a4')]
        second['permission_denials'] = [dict(tool_name='Bash')]
        (self.path / 'a').write_bytes(events(first))
        row = json.loads(self.invoke('556', '-d', 'a', '-', data=events(second))[0])
        self.assertEqual(row['permission_denials'], 3)
        self.assertEqual(row['denied_tool_counts'], {'Bash': 2, 'other': 1})
        self.assertEqual((row['tool_calls'], row['result_only_runs']), (0, 2))
        self.assertIn('3 denied', self.invoke('56', '-d', 'a', '-', data=events(second))[1])
        del second['permission_denials']
        self.assertIn('2→n/a denied', self.invoke('56', '-d', 'a', '::', '-', data=events(second))[2])
        second['permission_denials'] = []
        row = json.loads(self.invoke('556', '-d', 'a', '::', '-', data=events(second))[0])
        self.assertEqual(row['before']['permission_denials'], 2)
        self.assertEqual(row['after']['permission_denials'], 0)
        self.assertEqual(row['after']['denied_tool_counts'], {})
        self.assertIn('2→0 denied', self.invoke('56', '-d', 'a', '::', '-', data=events(second))[2])
        self.assertNotIn('denied', self.invoke('56', '-d', '-', data=events(second))[1])
        for incomplete in ({}, {'permission_denials': [False]}, {'permission_denials': 'private'}):
            data = events(first, dict(claude_result('c', 22, .05), **incomplete))
            row = json.loads(self.invoke('556', '-d', '-', data=data)[0])
            self.assertIsNone(row['permission_denials'])
            self.assertIsNone(row['denied_tool_counts'])
            self.assertEqual(row['output_tokens'], 43)
        self.assertNotIn('permission_denials', json.loads(self.invoke('556', '-', data=events(first))[0]))

    def test_claude_result_only_comparison_and_incomplete_streams(self):
        first, second = claude_result('a', 21, .04), claude_result('b', 22, .05)
        (self.path / 'first').write_bytes(events(first))
        row = json.loads(self.invoke('556', '-m0', '-w.1,5,1.25', 'first', '::', '-',
                                     data=events(second), status=1)[0])
        self.assertEqual(row['before']['result_only_runs'], 1)
        self.assertEqual(row['before']['weighted_tokens'], 126.25)
        self.assertEqual(row['after']['reported_cost_usd'], .05)
        self.assertAlmostEqual(row['saved_percent']['reported_cost_usd'], -25)
        init = dict(type='system', subtype='init', session_id='session')
        early = dict(assistant('m', 1), session_id='session', parent_tool_use_id=None)
        for partial in (events(init, early), events(early), events(init, dict(second, session_id='other'))):
            self.invoke('56', '-', data=partial, error=True)
        self.invoke('56', 'first', '-', data=events(first), error=True)
        self.invoke('56', 'first', '-', data=events(assistant('m')), error=True)
        partial_event = dict(type='stream_event', session_id='session', event=dict(type='message_start'))
        for partial in (events(second, init), events(second, early), events(dict(second, is_error=True)),
                        events(second, partial_event), events(dict(second, api_error_status=500)),
                        events(dict(second, subtype='error_max_turns'))):
            self.assertIn('incomplete', self.invoke('56', '-', data=partial)[0])
            self.invoke('56', 'first', '::', '-', data=partial, error=True)

    def test_claude_estimate_needs_costs_on_both_sides_and_a_nonzero_baseline(self):
        for cost in (0, .05):
            first = claude_result('old', 17, cost)
            second = claude_result('new', 17, .03)
            if cost:
                del second['modelUsage']
            (self.path / 'first').write_bytes(events(first))
            row = json.loads(self.invoke('556', '-d', 'first', '::', '-', data=events(second))[0])
            self.assertIsNone(row['saved_percent']['reported_cost_usd'])
            self.assertIn('USD n/a', self.invoke('56', '-d', 'first', '::', '-', data=events(second))[-1])

    def test_usd_can_fail_when_a_claude_run_uses_fewer_tokens(self):
        data = CLI.parent / 'benchmarks/claude-networkx'
        for name in ('helpers', 'reporter'):
            rows = (data / (name + '.jsonl')).read_bytes().splitlines(keepends=True)
            (self.path / name).write_bytes(b''.join(r for r in rows if json.loads(r)['session_id'] == name + '-2'))
        pair = ('-m0', 'helpers', '::', 'reporter')
        self.assertIn('1977483→1712096 total -13.42%', self.invoke('56', *pair))
        self.assertEqual(self.invoke('56', '--usd', *pair, status=1),
                         ['0.9358846→0.9761525 USD +4.30%', 'fail 0% USD'])
        obj = json.loads(self.invoke('556', '--usd', '-d', *pair, status=1)[0])
        self.assertEqual(obj['minimum_metric'], 'reported_cost_usd')
        self.assertFalse(obj['meets_minimum'])
        self.assertGreater(obj['saved_percent']['total_tokens'], 0)
        self.assertLess(obj['saved_percent']['reported_cost_usd'], 0)

    def test_usd_requires_complete_prices_and_checks_the_unrounded_sum(self):
        (self.path / 'a').write_bytes(events(claude_result('a', 9, .5)))
        pair = ('--usd', '-m40', 'a', '::', '-')
        for cost, expected in ((.2, True), (.200001, False)):
            data = events(claude_result('b', 6, .1), claude_result('c', 7, cost))
            row = json.loads(self.invoke('556', *pair, data=data, status=int(not expected))[0])
            self.assertIs(row['meets_minimum'], expected)
        self.assertEqual(self.invoke('56', '--usd', 'a'), ['0.5 USD'])
        no_cost = claude_result('missing', 10, .01)
        del no_cost['modelUsage']
        bad = claude_result('bad', 10, .01)
        bad['modelUsage']['model']['outputTokens'] += 1
        for data in (turn(), events(no_cost), events(claude_result('ok', 2, .01), bad)):
            self.invoke('56', *pair, data=data, error=True)
        self.invoke('56', '--usd', '-w.1,5', 'a', error=True)

    def test_usd_zero_baseline_and_incomplete_attempts(self):
        (self.path / 'free.gz').write_bytes(gzip.compress(events(claude_result('one', 12, 0))))
        pair = ('--usd', 'free.gz', '::', '-')
        free = claude_result('two', 8, 0)
        self.assertEqual(self.invoke('56', '-m0', *pair, data=events(free)), ['0→0 USD n/a', 'pass 0% USD'])
        self.invoke('56', '-m1', *pair, data=events(free), status=1)
        self.invoke('56', '-m0', *pair, data=events(claude_result('paid', 8, .01)), status=1)
        self.invoke('56', *pair, data=events(dict(free, is_error=True)), error=True)

    def test_replay_resumed_claude_sessions_including_multiple_results_in_one_stage(self):
        data = CLI.parent / 'benchmarks/claude-networkx'
        stock = data / 'stock.jsonl'
        for label, tokens, cost, percent in [('reporter', 3631875, 2.0239149, '4.14'),
                                              ('helpers', 3497199, 1.7679847, '16.26')]:
            args = ('-d', stock, '::', data / (label + '.jsonl'))
            row = json.loads(self.invoke('556', *args)[0])
            before, after = row['before'], row['after']
            self.assertEqual((before['total_tokens'], before['tool_calls']), (4332142, 74))
            self.assertEqual((after['total_tokens'], after['tool_calls']), (tokens, 65))
            self.assertEqual(before['tool_counts'], {'Bash': 66, 'Read': 6, 'Grep': 2})
            tools = {'Bash': 61, 'Read': 3, 'Grep': 1} if label == 'reporter' else {'Bash': 64, 'Read': 1}
            self.assertEqual(after['tool_counts'], tools)
            self.assertEqual(after['commands_with_text'], 0)
            self.assertIsNone(after['numeric_commands'])
            self.assertAlmostEqual(before['reported_cost_usd'], 2.1112951)
            self.assertAlmostEqual(after['reported_cost_usd'], cost)
            self.assertEqual(round(row['saved_percent']['reported_cost_usd'], 2), float(percent))
            self.assertIn(f'USD -{percent}%', self.invoke('56', *args)[-1])

    def test_verbose_json_counts_the_final_result_and_deduplicates_tools(self):
        init = dict(type='system', subtype='init', session_id='session')
        early = dict(assistant('m', 1), parent_tool_use_id=None, session_id='session')
        early['message']['content'] = [dict(type='tool_use', id='call')]
        cli_result = claude_result('run', 21, .04)
        record = [init, early, early, cli_result]
        (self.path / 'verbose.gz').write_bytes(gzip.compress(events(record)))
        stream = json.loads(self.invoke('556', '-d', '-', data=events(*record))[0])
        array = json.loads(self.invoke('556', '-d', 'verbose.gz')[0])
        self.assertEqual(array, stream)
        pretty = json.dumps(record, indent=2).encode()
        self.assertEqual(json.loads(self.invoke('556', '-d', '-', data=pretty)[0]), array)
        self.assertEqual((array['output_tokens'], array['tool_calls'], array['result_only_runs']), (21, 1, 0))
        self.assertAlmostEqual(array['reported_cost_usd'], .04)
        mixed = events(record, claude_result('next', 22, .05))
        row = json.loads(self.invoke('556', '-d', '-', data=mixed)[0])
        self.assertEqual((row['output_tokens'], row['tool_calls'], row['result_only_runs']), (43, 1, 1))
        self.assertIn('1 result-only', self.invoke('56', '-d', '-', data=mixed)[1])
        for bad in (record[:-1], [init, early, dict(cli_result, session_id='other')],
                    [init, None, cli_result], [init, [early], cli_result], [init, cli_result, cli_result]):
            self.invoke('56', '-', data=events(bad), error=True)
        self.invoke('56', '-', data=events(record, record), error=True)
        self.invoke('56', '-', data=events(record)[:-3], error=True)

    def test_increment_disagreement_locates_first_result_without_exposing_model_names(self):
        (self.path / 'ok').write_bytes(events(claude_result('first', 9, .02)))
        a = claude_result('second', 6663, .05)
        b = claude_result('third', 45, .03)
        for row, output in ((a, 6695), (b, 13)):
            model = row['modelUsage']['model']
            row['model_usage_since_last_result'] = {'TRANSCRIPT_CANARY_72a4': dict(model, outputTokens=output)}
        data = b'\n' + events(a, b)
        row = json.loads(self.invoke('556', '-d', 'ok', '-', data=data)[0])
        self.assertEqual((row['output_tokens'], row['incomplete'], row['reported_cost_usd']), (6717, 0, None))
        self.assertEqual(row['model_mismatches'], 2)
        self.assertEqual(row['first_model_mismatch'], dict(input=2, line=2, delta=dict(output_tokens=32)))
        proc = subprocess.run([sys.executable, '-IS', CLI, '56', '--usd', 'ok', '::', '-'], input=data,
                              cwd=self.path, capture_output=True, timeout=10)
        self.assertEqual((proc.returncode, proc.stdout), (2, b''))
        self.assertIn(b'after input 1, line 2', proc.stderr)
        self.assertIn(b'output_tokens +32', proc.stderr)
        self.assertNotIn(b'TRANSCRIPT_CANARY_72a4', proc.stderr)

    def test_increment_differences_exclude_cumulative_model_usage(self):
        result = claude_result('resume', 8, .05)
        model = result['modelUsage']['model']
        model.update(inputTokens=5, cacheReadInputTokens=35, cacheCreationInputTokens=6)
        row = json.loads(self.invoke('556', '-d', '-', data=events(result))[0])
        self.assertIsNone(row['reported_cost_usd'])
        self.assertNotIn('first_model_mismatch', row)
        result['model_usage_since_last_result'] = result['modelUsage']
        row = json.loads(self.invoke('556', '-d', '-', data=events(result))[0])
        self.assertEqual(row['first_model_mismatch']['delta'],
                         dict(input_tokens=-2, cache_read_input_tokens=5, cache_creation_input_tokens=-3))

    def test_empty_increment_never_borrows_cumulative_cost(self):
        (self.path / 'before').write_bytes(events(claude_result('first', 20, .08)))
        result = claude_result('second', 21, .04)
        for recent in (None, {}, [], False):
            with self.subTest(recent=recent):
                data = events(dict(result, model_usage_since_last_result=recent))
                row = json.loads(self.invoke('556', '-d', '-', data=data)[0])
                self.assertEqual((row['total_tokens'], row['incomplete']), (67, 0))
                self.assertIsNone(row['reported_cost_usd'])
                self.invoke('56', '-p', '--usd', 'before', '::', '-', data=data, error=True)

    def test_claude_cost_requires_matching_model_counts(self):
        result = claude_result('a', 21, .04)
        del result['num_turns']
        result['modelUsage'] = dict(
            a=dict(inputTokens=4, cacheReadInputTokens=12, cacheCreationInputTokens=4, outputTokens=8, costUSD=.01),
            b=dict(inputTokens=3, cacheReadInputTokens=18, cacheCreationInputTokens=5, outputTokens=13, costUSD=.03))
        row = json.loads(self.invoke('556', '-d', '-', data=events(result))[0])
        self.assertAlmostEqual(row['reported_cost_usd'], .04)
        self.assertIsNone(row['num_turns'])
        model = result['modelUsage']['a']
        for bad in (dict(costUSD=True), dict(costUSD=-1), dict(costUSD=float('inf')), dict(outputTokens=9)):
            result['modelUsage']['a'] = dict(model, **bad)
            row = json.loads(self.invoke('556', '-d', '-', data=events(result))[0])
            self.assertIsNone(row['reported_cost_usd'])
            self.assertEqual(row['total_tokens'], 67)

    def test_no_savings_estimate_with_a_zero_denominator(self):
        (self.path / 'all').write_bytes(turn(90, 90, 0))
        result = json.loads(self.invoke('556', 'all', '::', '-', data=turn())[0])
        self.assertIsNone(result['saved_percent']['uncached_plus_output'])
        self.assertLess(result['saved_percent']['total_tokens'], 0)
        free = turn(90, 90, 0)
        row = json.loads(self.invoke('556', '-w0,5', '-m40', 'all', '::', '-', data=free, status=1)[0])
        self.assertIsNone(row['saved_percent']['weighted_tokens'])
        self.assertFalse(row['meets_minimum'])
        self.invoke('56', '-w0,5', '-m0', 'all', '::', '-', data=free)

    def test_diagnose_cache_savings_and_more_generated_output(self):
        (self.path / 'shell').write_bytes(turn(2525890, 2216416, 85463))
        data = turn(736609, 496480, 113803)
        args = ('-w.025,5', '-m0', 'shell', '::', '-')
        lines = self.invoke('56', *args, data=data, status=1)
        self.assertIn('2611353→850412 total -67.43%', lines)
        self.assertIn('weighted +3.71%', '\n'.join(lines))
        row = json.loads(self.invoke('556', *args, data=data, status=1)[0])
        self.assertFalse(row['meets_minimum'])
        self.assertEqual(row['before']['weighted_tokens'], 309474 + 2216416 * .025 + 85463 * 5)
        self.assertNotIn('read_break_even', row)
        detail = json.loads(self.invoke('556', '-d', *args, data=data, status=1)[0])
        self.assertEqual(detail['read_break_even'], dict(weight=72355 / 1719936, cheaper_above='after'))
        text = '\n'.join(self.invoke('56', '-d', *args, data=data, status=1))
        self.assertIn('0.0420684', text)
        self.assertIn('second group', text)
        for weight, status in [('.0420684', 1), ('.0420685', 0)]:
            self.invoke('56', '-d', '-w' + weight + ',5', '-m0', 'shell', '::', '-', data=data, status=status)
        for bad in ('5', '-1,2', '1,nan', '1,2,3,4', '1e1000,2'):
            self.invoke('56', '-w' + bad, '-', data=data, error=True)

    def test_read_break_even_includes_writes_and_does_not_guess_a_price(self):
        # Twenty extra reads displace four writes. Each write costs 1.25.
        first, second = assistant('one'), assistant('two')
        second['message']['usage'].update(cache_read_input_tokens=50, cache_creation_input_tokens=5)
        (self.path / 'first').write_bytes(events(first))
        args = ('-d', '-w.25,5,1.25', 'first', '::', '-')
        row = json.loads(self.invoke('556', '-m0', *args, data=events(second))[0])
        self.assertEqual(row['read_break_even'], dict(weight=.25, cheaper_above='before'))
        self.assertTrue(row['meets_minimum'])
        self.invoke('556', '-m1', *args, data=events(second), status=1)
        for reads, writes in [(30, 6), (30, 9), (50, 10), (10, 4)]:
            second['message']['usage'].update(cache_read_input_tokens=reads, cache_creation_input_tokens=writes)
            row = json.loads(self.invoke('556', *args, data=events(second))[0])
            self.assertIsNone(row['read_break_even'])
        second['message']['usage'].update(cache_read_input_tokens=50, cache_creation_input_tokens=9)
        row = json.loads(self.invoke('556', *args, data=events(second))[0])
        self.assertEqual(row['read_break_even'], dict(weight=0, cheaper_above='before'))

    def test_details_count_model_tool_calls_once(self):
        data = events(snapshot(), dict(type='response_item', payload=dict(type='function_call', call_id='a')),
                      dict(type='response_item', payload=dict(type='custom_tool_call', call_id='b')),
                      dict(type='response_item', payload=dict(type='function_call_output', call_id='a')),
                      dict(type='event_msg', payload=dict(type='item_completed', item=dict(type='CommandExecution'))))
        self.assertEqual(json.loads(self.invoke('556', '-d', '-', data=data)[0])['tool_calls'], 2)
        item = dict(type='tool_call', tool='exec', id='id')
        data = events(dict(type='turn.started'), dict(type='item.started', item=item),
                      dict(type='item.completed', item=item), dict(type='turn.completed', usage=usage()))
        self.assertEqual(json.loads(self.invoke('556', '-d', '-', data=data)[0])['tool_calls'], 1)

    def test_codex_counts_direct_items_and_wrappers_without_double_counting(self):
        def item(phase, kind, key, **extra):
            return dict(type='item.' + phase, item=dict(type=kind, id=key, **extra))

        rows = [dict(type='turn.started'),
                item('started', 'command_execution', 'direct'),
                item('started', 'tool_call', 'wrapper', tool='exec'),
                item('completed', 'command_execution', 'direct'),
                item('started', 'command_execution', 'wrapped'),
                item('started', 'file_change', 'edit'),
                item('completed', 'file_change', 'edit'),
                item('completed', 'tool_call', 'wrapper', tool='exec'),
                item('completed', 'command_execution', 'wrapped'),
                item('completed', 'file_change', 'standalone'),
                item('completed', 'tool_call', 'failed', tool='apply_patch'),
                dict(type='turn.completed', usage=usage())]
        data = events(*rows)
        row = json.loads(self.invoke('556', '-d', '-', data=data)[0])
        self.assertEqual((row['tool_calls'], row['command_executions'], row['file_change_items']), (4, 2, 2))
        self.assertEqual(row['exec_tool_calls'], 1)
        brief = json.loads(self.invoke('556', '-', data=data)[0])
        self.assertNotIn('command_executions', brief)
        self.assertNotIn('exec_tool_calls', brief)
        self.assertIn('4 tool calls', self.invoke('56', '-d', '-', data=data)[1])

    def test_exec_command_can_outlive_turn_but_not_invocation(self):
        wrapper = dict(type='tool_call', id='tool', tool='exec')
        command = dict(type='command_execution', id='cmd')
        start = dict(type='turn.started')
        end = dict(type='turn.completed', usage=usage())
        first = events(dict(type='thread.started', thread_id='one'), start,
                       dict(type='item.started', item=wrapper),
                       dict(type='item.started', item=dict(command, command='21 TRANSCRIPT_CANARY_72a4')),
                       dict(type='item.completed', item=wrapper), end)
        second = events(start, dict(type='item.completed', item=command), end)
        row = json.loads(self.invoke('556', '-d', '-', data=first + second)[0])
        self.assertEqual((row['tool_calls'], row['command_executions']), (1, 1))
        self.assertEqual(row['numeric_commands'], {'21': 1})
        for thread in ('one', 'two'):
            # A fresh invocation can reuse item IDs, even when resuming the same thread.
            data = first + events(dict(type='thread.started', thread_id=thread)) + second
            row = json.loads(self.invoke('556', '-d', '-', data=data)[0])
            self.assertEqual((row['tool_calls'], row['exec_tool_calls'], row['command_executions']), (2, 1, 1))
            self.assertIsNone(row['numeric_commands'])

    def test_claude_tool_mix_uses_ids_and_keeps_unknown_names_and_operands_private(self):
        def tool(key, name, command=None):
            return dict(type='tool_use', id=key, name=name, input={'command': command})

        early = assistant('m')
        early['message']['content'] = [tool('a', 'Bash'), tool('b', 'Read')]
        full = assistant('m')
        full['message']['content'] = [
            tool('a', 'Bash', '8 TRANSCRIPT_CANARY_72a4'), tool('b', 'Read'), tool('c', 'Bash', 'cops 8 rg'),
            tool('d', 'Bash', 'echo "8 rg"'), tool('e', 'Bash', '9999 arg'), tool('f', 'Grep'),
            tool('g', 'TRANSCRIPT_CANARY_72a4', '29 private'), tool('h', 'Bash', '29 -r0 x src'),
        ]
        data = events(early, full, early, full)
        row = json.loads(self.invoke('556', '-d', '-', data=data)[0])
        self.assertEqual(row['tool_calls'], 8)
        self.assertEqual(row['tool_counts'], {'Bash': 5, 'Read': 1, 'Grep': 1, 'other': 1})
        self.assertEqual(row['commands_with_text'], 5)
        self.assertEqual(row['numeric_commands'], {'8': 2, '29': 1})
        self.assertNotIn('tool_counts', json.loads(self.invoke('556', '-', data=data)[0]))

    def test_numeric_commands_after_literal_shell_assignments(self):
        commands = ["/usr/bin/bash -c 'PYTHONPATH=src 53 python -m pytest -q; git status'",
                    'A= B=TRANSCRIPT_CANARY_72a4 cops 114 -C0 x:1', '53 PYTHONPATH=src python',
                    'PATH=src; 53 later', 'NAME="string 53 fake"', 'A=1\n53 later', 'echo A=1 53']
        row = assistant('m')
        row['message']['content'] = [dict(type='tool_use', id=str(i), name='Bash', input={'command': command})
                                     for i, command in enumerate(commands)]
        data = json.loads(self.invoke('556', '-d', '-', data=events(row))[0])
        self.assertEqual(data['numeric_commands'], {'53': 2, '114': 1})
        self.assertEqual(data['commands_with_text'], len(commands))

    def test_codex_numeric_commands_include_completed_actions_inside_wrappers(self):
        def item(phase, key, **fields):
            return dict(type='item.' + phase, item=dict(type='command_execution', id=key, **fields))

        wrapper = dict(type='tool_call', tool='exec', id='tool')
        data = events(dict(type='turn.started'), dict(type='item.started', item=wrapper),
                      item('started', 'a', command="/usr/bin/bash -lc '508 TRANSCRIPT_CANARY_72a4'"),
                      item('completed', 'bare', command='/usr/bin/bash -c 33'),
                      item('completed', 'b', command='command 114 -C0 x:1'),
                      item('completed', 'c', command='echo 8'), item('completed', 'd', command='999 x'),
                      dict(type='item.completed', item=wrapper), item('completed', 'a'),
                      item('completed', 'no-command'), dict(type='turn.completed', usage=usage()))
        row = json.loads(self.invoke('556', '-d', '-', data=data)[0])
        self.assertEqual((row['tool_calls'], row['command_executions'], row['commands_with_text']), (2, 6, 5))
        self.assertEqual(row['numeric_commands'], {'508': 1, '114': 1, '33': 1})
        self.assertNotIn('tool_counts', row)

    def test_codex_session_counts_completed_commands_separately_from_tool_calls(self):
        def action(command, kind='item_completed'):
            return dict(type='event_msg', payload=dict(type=kind, item=dict(type='CommandExecution', command=command)))

        data = events(snapshot(), dict(type='response_item', payload=dict(type='custom_tool_call', name='exec')),
                      action(['/usr/bin/bash', '-c', '8 rg'], 'item_started'),
                      action(['/usr/bin/bash', '-c', '8 rg']), action(['8', 'grep']),
                      action(['cat', 'TRANSCRIPT_CANARY_72a4']), action(['sh', '-lc', 'cops 33']), action(None),
                      dict(type='event_msg', payload=dict(type='item_completed', item=dict(
                          type='FileChange', changes=['a', 'b']))))
        row = json.loads(self.invoke('556', '-d', '-', data=data)[0])
        self.assertEqual((row['tool_calls'], row['commands_with_text']), (1, 4))
        self.assertEqual((row['command_executions'], row['file_change_items']), (5, 1))
        self.assertEqual(row['numeric_commands'], {'8': 2, '33': 1})

    def test_claude_cache_writes_and_repeated_tool_blocks(self):
        first, second = assistant('m'), assistant('m')
        for row, key in [(first, 'tool1'), (second, 'tool2')]:
            row['message']['content'] = [dict(type='tool_use', id=key, input='TRANSCRIPT_CANARY_72a4')]
        (self.path / 'a').write_bytes(events(first, second))
        data = events(first, assistant('n'))
        row = json.loads(self.invoke('556', '-d', '-w.1,5,1.25', 'a', '-', data=data)[0])
        self.assertEqual(row['tool_calls'], 2)
        self.assertEqual(row['plain_input_tokens'], 14)
        self.assertEqual(row['cache_creation_input_tokens'], 18)
        self.assertEqual(row['weighted_tokens'], 82.5)
        second['message']['usage'].update(input_tokens=8, cache_creation_input_tokens=8)
        self.invoke('56', '-d', 'a', '-', data=events(second), error=True)

    def test_errors_never_leak_log_lines_or_report_partial_totals(self):
        for data in (b'', b'TRANSCRIPT_CANARY_72a4', b'[]', turn() + b'{"TRANSCRIPT_CANARY_72a4":',
                     turn() + events(dict(type='turn.started')), events(dict(type='turn.failed')),
                     turn() + events(dict(type='thread.started')),
                     events(dict(type='turn.completed', usage=usage())), turn() + events(snapshot()),
                     turn(10, 11), turn(10, False), turn(1, 0, -1), turn(0, 0, 0),
                     events(dict(type='assistant', message=dict(id='TRANSCRIPT_CANARY_72a4'))),
                     events(dict(type='response_item', payload='TRANSCRIPT_CANARY_72a4')),
                     turn().replace(b'"input_tokens":', b'"input_tokens":2,"input_tokens":')):
            self.invoke('56', '-', data=data, error=True)

    def test_duplicate_inputs_and_save_collisions(self):
        path = self.path / 'run'
        path.write_bytes(turn())
        for args in (('run', './run'), ('run', '::', './run'), ('run', '::'), ('::', 'run'), ('-', '::', '-'),
                     ('run', '::', 'run', '::', 'run'), ('run', '--save', 'run')):
            self.invoke('56', *args, data=turn(), error=True)
        self.assertEqual(path.read_bytes(), turn())
        self.invoke('56', 'run', '--save-gz', 'total.gz')
        result = json.loads(gzip.decompress((self.path / 'total.gz').read_bytes()))
        self.assertEqual(result['total_tokens'], 100)

    def test_comparison_rejects_reused_records_even_when_repacked(self):
        for data in (events(assistant('TRANSCRIPT_CANARY_72a4')),
                     events(claude_result('TRANSCRIPT_CANARY_72a4', 4, .1)),
                     events(dict(type='thread.started', thread_id='TRANSCRIPT_CANARY_72a4')) + turn(),
                     events(dict(type='session_meta', payload=dict(id='TRANSCRIPT_CANARY_72a4')), snapshot())):
            (self.path / 'original.gz').write_bytes(gzip.compress(data))
            self.invoke('556', 'original.gz', '::', '-', data=data, error=True)

    def test_codex_exec_copies_inside_a_batch_and_independent_resumes(self):
        start = events(dict(type='thread.started', thread_id='TRANSCRIPT_CANARY_72a4'))
        original = start + turn()
        other = events(dict(type='thread.started', thread_id='different')) + turn()
        (self.path / 'run').write_bytes(original)
        self.invoke('56', '-', data=original + other + original, error=True)
        self.invoke('56', 'run', '-', data=original, error=True)
        self.invoke('556', '-m0', 'run', '::', '-', data=other + original.strip().replace(b'\n', b'\r\n'), error=True)
        packed = b'\n'.join(json.dumps(json.loads(line), sort_keys=True, separators=(',', ':')).encode()
                            for line in original.splitlines())
        self.invoke('56', 'run', '::', '-', data=packed, error=True)
        different = start + events(dict(type='turn.started'), dict(type='item.completed', item=dict(id='a')),
                                   dict(type='turn.completed', usage=usage()))
        for fresh in (other, different, start + turn(80, 50, 10)):
            self.invoke('556', '-m0', 'run', '::', '-', data=fresh)
        self.assertIn('200 total', self.invoke('56', '-', data=original + different)[0])

    def test_claude_session_and_cli_export_share_assistant_events(self):
        sid = 'TRANSCRIPT_CANARY_72a4'
        event = dict(assistant('m'), uuid='shared')
        saved = events(dict(event, sessionId=sid))
        export = [dict(event, session_id=sid, parent_tool_use_id=None),
                  dict(claude_result('run', 7, .04), session_id=sid)]
        (self.path / 'saved.gz').write_bytes(gzip.compress(saved))
        for pair in [('saved.gz', '::', '-'), ('-', '::', 'saved.gz')]:
            self.invoke('56', *pair, data=events(*export), error=True)
            self.invoke('556', '-d', *pair, data=json.dumps(export).encode(), error=True)
        # A later resume can share a session ID without sharing messages.
        export[0] = dict(assistant('next'), uuid='new', session_id=sid, parent_tool_use_id=None)
        self.invoke('56', 'saved.gz', '::', '-', data=events(*export))

    def test_claude_result_only_matches_the_saved_cumulative_counters(self):
        first, second = claude_result('a', 4, .04), claude_result('b', 4, .04)
        first['duration_api_ms'] = 100
        second.update(duration_api_ms=210, modelUsage={'model': {
            k: 2 * v for k, v in first['modelUsage']['model'].items()}})

        def state(result):
            return dict(type='cost-state', sessionId='session', totalAPIDuration=result['duration_api_ms'],
                        modelUsage=result['modelUsage'])

        (self.path / 'result').write_bytes(events(second))
        earlier = events(dict(assistant('m'), sessionId='session'), state(first))
        saved = earlier + events(dict(assistant('n'), sessionId='session'), state(second))
        self.invoke('56', '-', '::', 'result', data=saved, error=True)
        self.invoke('556', 'result', '::', '-', data=saved, error=True)
        # One export can omit a model with no token usage.
        idle = dict.fromkeys(second['modelUsage']['model'], 0)
        extra = dict(state(second), modelUsage=dict(second['modelUsage'], helper=idle))
        for pair in [('result', '::', '-'), ('-', '::', 'result')]:
            self.invoke('556', '-d', *pair, data=earlier + events(extra), error=True)
        idle['outputTokens'] = 1
        self.invoke('56', 'result', '::', '-', data=earlier + events(extra))
        self.invoke('56', 'result', '::', '-', data=earlier)
        self.invoke('56', 'result', '::', '-', data=events(first))
        for changed in (dict(sessionId='another'), dict(totalAPIDuration=99),
                        dict(modelUsage={'other': second['modelUsage']['model']}),
                        dict(modelUsage=first['modelUsage']), dict(modelUsage={'model': None})):
            self.invoke('56', 'result', '::', '-', data=earlier + events(dict(state(second), **changed)))

    def test_codex_session_and_its_exec_export_cannot_be_compared(self):
        thread = 'TRANSCRIPT_CANARY_72a4'
        session = events(dict(type='session_meta', payload=dict(id=thread)), snapshot())
        (self.path / 'export').write_bytes(events(dict(type='thread.started', thread_id=thread)) + turn())
        self.invoke('56', 'export', '::', '-', data=session, error=True)
        self.invoke('56', '-', '::', 'export', data=session, error=True)
        self.invoke('56', 'export', '::', '-', data=events(dict(type='session_meta', payload=dict(id='b')), snapshot()))
