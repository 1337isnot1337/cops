import json
from pathlib import Path
import subprocess
import sys
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / 'tools' / 'codex_reply.py'
CHILD = r"""
import sys
assert sys.stdin.buffer.read() == b'\xfftask\r\n\x00'
assert sys.argv[1] == 'one arg & $literal'
sys.stderr.buffer.write(b'child stderr\n')
sys.stderr.buffer.flush()
sys.stdout.buffer.write(sys.argv[2].encode())
sys.exit(int(sys.argv[3]))
"""
START = {'type': 'turn.started'}
WARNING = {'type': 'item.completed', 'item': {'type': 'error', 'severity': 'warning', 'message': 'private'}}
ANSWER = '  ```diff\r\n+café 🎹\n```'
FINAL = {'type': 'item.completed', 'item': {'type': 'agent_message', 'phase': 'final_answer', 'text': ANSWER}}
USAGE = dict(input_tokens=101, cached_input_tokens=80, output_tokens=11)
DONE = {'type': 'turn.completed', 'usage': USAGE}


class CodexReplyTests(unittest.TestCase):
    def invoke(self, *events, status=0):
        lines = ''.join((e if isinstance(e, str) else json.dumps(e)) + '\n' for e in events)
        return subprocess.run([sys.executable, '-IBS', SCRIPT, sys.executable, '-IBS', '-c', CHILD,
                               'one arg & $literal', lines, str(status)], input=b'\xfftask\r\n\x00',
                              capture_output=True, timeout=10)

    def test_only_final_text_and_numeric_usage(self):
        comment = dict(FINAL, item=dict(FINAL['item'], phase='commentary', text='private'))
        p = self.invoke({'type': 'thread.started'}, WARNING, START, comment, FINAL, DONE)
        self.assertEqual((p.returncode, p.stdout), (0, ANSWER.encode()))
        self.assertEqual(p.stderr.splitlines(),
                         [b'child stderr', b'tokens input=101 cached_input=80 output=11 gross=112'])

    def test_single_message_without_phases(self):
        item = dict(FINAL, item={'type': 'agent_message', 'text': ANSWER})
        p = self.invoke({'type': 'thread.started'}, START, item, DONE)
        self.assertEqual((p.returncode, p.stdout), (0, ANSWER.encode()))

    def test_no_reply_on_ambiguous_or_failed_turn(self):
        done = [START, FINAL, DONE]
        no_phase = dict(FINAL, item={'type': 'agent_message', 'text': 'private'})
        duplicate = '{"type":"turn.failed","type":"turn.started"}'
        comment = dict(FINAL, item=dict(FINAL['item'], phase='commentary'))
        error = dict(WARNING, item=dict(WARNING['item'], severity='error'))
        for events in ([FINAL, DONE], [START, no_phase, no_phase, DONE], [START, comment, no_phase, DONE],
                       [{'type': 'thread.started'}, error, *done],
                       [{'type': 'thread.started'}, dict(error, item={'type': 'error'}), *done],
                       [START, no_phase, FINAL, DONE], [START, FINAL], [START, FINAL, FINAL, DONE],
                       [duplicate, FINAL, DONE], [START, FINAL, dict(DONE, status='failed')],
                       [START, FINAL, WARNING, DONE], [START, FINAL, {'type': 'turn.failed'}],
                       done * 2, done + ['private'], done + [{'type': 'error', 'message': 'private'}]):
            with self.subTest(events=events):
                p = self.invoke(*events)
                self.assertNotEqual(p.returncode, 0)
                self.assertEqual(p.stdout, b'')
                self.assertNotIn(b'private', p.stderr)
        p = self.invoke(*done, status=7)
        self.assertEqual((p.returncode, p.stdout), (7, b''))

    def test_invalid_usage(self):
        for usage in ({}, dict.fromkeys(USAGE, 0), dict(USAGE, cached_input_tokens=102), dict(USAGE, output_tokens=-1),
                      dict(USAGE, output_tokens=True), dict(USAGE, output_tokens='private')):
            with self.subTest(usage=usage):
                p = self.invoke(START, FINAL, dict(DONE, usage=usage))
                self.assertNotEqual(p.returncode, 0)
                self.assertEqual(p.stdout, b'')
                self.assertNotIn(b'private', p.stderr)
