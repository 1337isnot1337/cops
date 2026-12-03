import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

from benchmarks import agent_commands as metrics


def event(stage, ident, **fields):
    return {'type': 'item.' + stage,
            'item': {'type': 'command_execution', 'id': ident, **fields}}


class TestAgentCommands(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.trace = self.root / 'stdout.jsonl'

    def parser(self):
        if not (importlib.util.find_spec('tree_sitter_bash') and importlib.util.find_spec('tree_sitter')):
            self.skipTest('optional Bash parser dependencies')
        from tree_sitter import Language, Parser
        import tree_sitter_bash
        return Parser(Language(tree_sitter_bash.language()))

    def write_events(self, *events):
        self.trace.write_text(''.join(json.dumps(e) + '\n' for e in events))

    def test_lifecycle_snapshots_do_not_duplicate_commands_or_outputs(self):
        self.write_events(event('started', 'X', command='rg --files', aggregated_output=''),
                          event('updated', 'X', aggregated_output='first'),
                          event('completed', 'X', aggregated_output='complete', exit_code=0),
                          event('completed', 'X', aggregated_output='complete', exit_code=0),
                          event('updated', 'X', aggregated_output='stale'),
                          event('started', 'Y', command='git status'),
                          {'type': 'item.completed', 'item': {'type': 'agent_message', 'text': 'private'}},
                          event('completed', '', aggregated_output='unkeyed'))
        with self.trace.open('ab') as out:
            out.write(b'{truncated')
        items, issues = metrics.shell_items(self.trace)
        first, pending = items
        self.assertEqual((first['command'], first['aggregated_output'], first['end']),
                         ('rg --files', 'complete', 2))
        self.assertNotIn('end', pending)
        self.assertEqual(issues, {'malformed_events': 1, 'unkeyed_shell_events': 1})

    def test_classifies_command_positions_without_matching_arguments_or_heredoc(self):
        parser = self.parser()
        for script, expected in [
                ('/bin/bash -lc "cd /work && 8 crash"', ('cops_only', True)),
                ('530 HEAD:f 1 2 | cat', ('mixed', False)),
                ('python3 - <<\'PY\'\nprint("cops q files; 530 f")\nPY', ('no_visible_cops', False)),
                ('echo "cops"; var=530; "$var" file', ('unknown', False)),
                ('env LANG=C command -- c repo history', ('cops_only', False)),
                ('rg --files | head', ('no_visible_cops', True)),
                ('printf "%s" "cops --help"', ('no_visible_cops', False))]:
            with self.subTest(script=script):
                self.assertEqual(metrics.classify(metrics.unwrapped(script), parser)[:2], expected)

    def test_totals_retry_order_missing_rows_and_private_field_filtering(self):
        parser = self.parser()
        class Length:
            name = 'test-encoding'
            def encode_ordinary(self, value):
                return list(value)
        plan = {'pairs': [{'pair': 1, 'task': 'crash_trace', 'arms': ['treatment', 'control']}]}
        (self.root / 'plan.json').write_text(json.dumps(plan))
        run = self.root / 'pairs' / '00001' / '1'
        run.mkdir(parents=True)
        row = dict(pair=1, position=1, task='crash_trace', arm='treatment', cops_commands=1, command_count=5,
                   private='fixture-private-content')
        (run / 'row.json').write_text(json.dumps(row))
        self.trace = run / 'stdout.jsonl'
        self.assertTrue(metrics.classify('ls; 8 KEYWORDS', parser)[2])
        self.assertFalse(metrics.classify("echo '8 KEYWORDS'", parser)[2])
        self.write_events(event('started', 'secret-a', command='rg --files'),
                          event('started', 'secret-b', command='rg --files'),
                          event('completed', 'secret-a', exit_code=1, aggregated_output='x'),
                          event('completed', 'secret-b', exit_code=2, aggregated_output='é'),
                          event('completed', 'secret-c', command='rg --files', exit_code=0,
                                aggregated_output='fixture-private-content'),
                          event('completed', 'secret-d', command='8 git', exit_code=0, aggregated_output=''),
                          event('started', 'secret-e', command='git status'))
        report = metrics.cohort(self.root, parser, Length())
        arm = report['by_arm']['treatment']['counts']
        self.assertEqual((arm['shell_calls'], arm['failed_calls'], arm['unknown_status_calls']), (5, 2, 1))
        self.assertEqual((arm['repeat_discovery_calls'], arm['exact_retries'], arm['calls_after_failure']),
                         (2, 1, 1))
        self.assertEqual((arm['cops_execs'], arm['unmeasured_outputs'], arm['logged_output_tokens']),
                         (1, 1, 2 + len('fixture-private-content')))
        self.assertEqual(arm['logged_output_bytes'], arm['logged_output_tokens'] + 1)
        self.assertEqual(arm['runs_with_runner_count'], 1)
        self.assertEqual(arm['shell_count_disagreements'], 0)
        self.assertEqual(arm['discovery_output_tokens'], arm['logged_output_tokens'])
        self.assertEqual(report['by_arm']['control']['counts']['recorded_runs'], 0)
        rendered = json.dumps(report)
        for private in ['secret-', 'fixture-private-content', 'rg --files', 'git status']:
            self.assertNotIn(private, rendered)
        self.assertEqual(report['complete_pairs']['n'], 0)
        other = run.parent / '2'
        other.mkdir()
        for directory, arm, pos in ((run, 'treatment', 1), (other, 'control', 2)):
            (directory / 'row.json').write_text(json.dumps(dict(row, arm=arm, position=pos, command_count=1)))
            self.trace = directory / 'stdout.jsonl'
            self.write_events(event('completed', 'id', command='ls', exit_code=2, aggregated_output=''),
                              {'type': 'turn.completed'})
        paired = metrics.cohort(self.root, parser, Length())['complete_pairs']
        self.assertEqual(paired['n'], 1)
        self.assertEqual(paired['by_arm']['control']['counts']['failed_calls'], 1)
        (other / 'row.json').write_text(json.dumps(dict(row, arm='control', position=2, command_count=None,
                                                        status='interrupted', cops_commands=None)))
        report = metrics.cohort(self.root, parser, Length())
        self.assertEqual(report['complete_pairs']['n'], 0)
        self.assertEqual(report['by_arm']['control']['counts']['interrupted_runs'], 1)
        self.assertEqual(report['by_arm']['control']['counts']['runs_with_exec_marker'], 0)
        plan['pairs'][0]['task'] = 'fixture-private-content'
        (self.root / 'plan.json').write_text(json.dumps(plan))
        with self.assertRaisesRegex(ValueError, '^unexpected cohort plan$'):
            metrics.cohort(self.root, parser, Length())
