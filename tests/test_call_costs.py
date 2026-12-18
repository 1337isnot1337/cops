import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'benchmarks'))
from call_costs import count_calls


def item(key, action='tool_call', *, done=False, tool='exec'):
    data = dict(id=key, type=action)
    if action == 'tool_call':
        data['tool'] = tool
    return dict(type='item.completed' if done else 'item.started', item=data)


class CallCostsTests(unittest.TestCase):
    def test_grouped_edits_and_commands_count_each_wrapper_once(self):
        row = count_calls([
            item(1), item(2, 'file_change'), item(2, 'file_change', done=True),
            item(3, 'file_change'), item(1, done=True),
            item(4), item(5, 'command_execution'), item(6, 'file_change'), item(4, done=True),
            item(7), item(5, 'command_execution', done=True), item(7, done=True),
            item(8), item(9, 'command_execution'), item(10, 'command_execution'), item(8, done=True),
            item(11, tool='wait'), item(11, tool='wait', done=True), item(12)])
        self.assertEqual((row['edit_only'], row['shell_only'], row['other']), (1, 1, 2))
        self.assertEqual((row['other_mixed'], row['other_pending']), (1, 1))
        self.assertEqual(row['exec_tool_calls'], 4)

    def test_overlap_missing_start_and_turn_boundary(self):
        row = count_calls([
            item(1), item(2), item(3, 'command_execution'), item(1, done=True), item(2, done=True),
            dict(type='turn.completed'), item(4, done=True), item(5), item(5, done=True)])
        self.assertEqual(row['other_ambiguous'], 3)
        self.assertEqual(row['other_empty'], 1)
        self.assertEqual(row['other'], row['exec_tool_calls'])

    def test_cli_includes_partial_arms_and_hides_task_and_item_data(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as root:
            folder = Path(root) / 'secret-task' / 'cops'
            folder.mkdir(parents=True)
            rows = [item('secret-id'), item('secret-id', done=True)]
            (folder / 'events.jsonl').write_text('\n'.join(map(json.dumps, rows)))
            result = subprocess.run([sys.executable, '-B', ROOT / 'benchmarks/call_costs.py', root],
                                    text=True, capture_output=True, check=True)
            self.assertNotIn('secret', result.stdout)
            self.assertNotIn(root, result.stdout)
            self.assertEqual(result.stderr, '')
            data = json.loads(result.stdout)
            self.assertEqual(data['cops']['exec_tool_calls'], 1)
            self.assertEqual(data['shell']['exec_tool_calls'], 0)
            self.assertEqual(data['shell']['without_exit'], 1)


if __name__ == '__main__':
    unittest.main()
