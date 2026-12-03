import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

from benchmarks import warm_commands


class TestWarmCommands(unittest.TestCase):
    def setUp(self):
        if not (importlib.util.find_spec('tree_sitter') and importlib.util.find_spec('tree_sitter_bash')):
            self.skipTest('optional Bash parser dependencies')
        from tree_sitter import Language, Parser
        import tree_sitter_bash
        self.parser = Parser(Language(tree_sitter_bash.language()))

    def test_explicit_command_positions(self):
        cases = [
            ('/bin/bash -lc "cat a | wc -c; echo done"', 3),
            ('for f in *.txt; do echo "$f" | wc -c; done; fn() { ls; }; fn', 4),
            ('a=10; >out; [[ -f x ]]; [ -f x ]; export x=1; unset x', 3),
            ('cat <<\'PY\'\nprint("$(id); wc")\nPY', 1),
            ('cat <<EOF\n$(id)\nEOF', 2),
            ('n=$((1+2)); # echo', 0),
            ('echo a &&', None),
        ]
        for script, expected in cases:
            with self.subTest(script=script):
                self.assertEqual(warm_commands.simple_commands(script, self.parser), expected)

    def test_sustained_phases_deduplication_and_meter_reconciliation(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            arms = ['treatment', 'control']
            (root / 'plan.json').write_text(json.dumps(dict(arms=arms, practice_seed=42)))
            for arm in arms:
                path = root / arm
                path.mkdir()
                meter = path / 'dispatch-meter'
                meter.mkdir()
                treatment = arm == 'treatment'
                if treatment:
                    (meter / 'count').write_bytes(b'xxxx')
                    (meter / 'operations').write_text('8 0\n123 0\n123 1\ncops 0\n')
                row = dict(
                    arm=arm, status='completed',
                    practice=dict(turn_id='p', tool_calls=1, shell_calls=1, dispatches=int(treatment)),
                    scored=dict(turn_id='s', tool_calls=2, shell_calls=1, dispatches=3 if treatment else 0),
                )
                (path / 'row.json').write_text(json.dumps(row))

                def completed(turn, item_id, kind, command):
                    return dict(method='item/completed', params=dict(
                        threadId='private-thread', turnId=turn,
                        item=dict(id=item_id, type=kind, command=command)))

                practice = completed('p', '1', 'commandExecution', '8 files')
                scored = completed('s', '2', 'commandExecution',
                                   '; '.join(['echo x'] * 24) if treatment else 'echo x &&')
                edit = completed('s', '3', 'fileChange', None)
                def usage(turn, tokens):
                    return dict(method='thread/tokenUsage/updated', params=dict(
                        turnId=turn, threadId='private-thread', tokenUsage=dict(total=dict(inputTokens=tokens))))

                events = (practice, usage('p', 100), practice, scored, edit, usage('s', 100), usage('s', 200))
                (path / 'events.jsonl').write_text(
                    ''.join(json.dumps(e) + '\n' for e in events))
            report = warm_commands.report(root, self.parser)
            treatment, control = report['attempts']
            self.assertTrue(treatment['scored_at_least_24'])
            self.assertEqual(treatment['practice']['numeric_dispatches'], 1)
            result = treatment['scored']
            self.assertEqual([result[k] for k in ('turns_with_tools', 'usage_windows_with_completed_tools', 'tool_calls', 'shell_calls',
                                                  'simple_commands', 'cops_dispatches', 'numeric_dispatches')],
                             [1, 1, 2, 1, 24, 3, 2])
            self.assertIsNone(control['scored_at_least_24'])
            self.assertEqual(control['scored']['unparsed_shell_calls'], 1)
            self.assertNotIn('private-thread', json.dumps(report))
            self.assertNotIn('echo x', json.dumps(report))
            for arm in arms:
                path = root / arm / 'row.json'
                row = json.loads(path.read_text())
                row['thread_id'] = 'private-thread'
                row['turns'] = [dict(row.pop(name), stage=name + '1') for name in ('practice', 'scored')]
                path.write_text(json.dumps(row))
            lifecycle = warm_commands.report(root, self.parser)
            self.assertEqual(lifecycle['by_arm'], report['by_arm'])
            stages = lifecycle['attempts'][0]['stages']
            self.assertEqual(stages['scored1']['provider_requests'], 1)
            self.assertEqual(stages['practice1']['simple_commands'], 1)
            (root / 'treatment' / 'dispatch-meter' / 'count').write_bytes(b'x')
            with self.assertRaisesRegex(ValueError, 'operations log'):
                warm_commands.report(root, self.parser)
