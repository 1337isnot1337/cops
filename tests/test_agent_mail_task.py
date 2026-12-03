"""Verify the live mail fixture through MCP and the installed C commands."""

from pathlib import Path
import json
import os
import subprocess
import tempfile
import unittest
from urllib.request import Request, ProxyHandler, build_opener

from benchmarks import agent_mail_task as task


ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / 'build/cops'
ANSWER = '{"assignment_id":431,"reply_id":433,"released_count":1}'


class AgentMailTaskTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.workspace = self.root / 'workspace'
        self.seed = 51
        self.assertEqual(task.build(task.TASK, self.workspace, self.seed), task.TASKS[task.TASK])

    def grade(self, context, answer=ANSWER):
        return task.grade_attempt(task.TASK, self.workspace, answer, seed=self.seed, context=context)

    def attempt(self, arm):
        return task.attempt(task.TASK, arm, self.workspace, self.root, self.seed)

    def test_direct_mcp_workflow_and_fresh_state(self):
        with self.attempt('direct') as context:
            self.assertFalse(self.grade(context)[0], 'a guessed final answer must fail without the mailbox actions')
            opener = build_opener(ProxyHandler({}))
            counter = 0

            def rpc(method, params=None, *, notification=False):
                nonlocal counter
                counter += 1
                request = {'jsonrpc': '2.0', 'method': method, 'params': params or {}}
                if not notification:
                    request['id'] = counter
                headers = {'Content-Type': 'application/json', 'Accept': 'application/json, text/event-stream'}
                with opener.open(Request(context['env']['COPS_MAIL_URL'], json.dumps(request).encode(), headers),
                                 timeout=4) as response:
                    if notification:
                        self.assertEqual(response.status, 202)
                        return None
                    message = json.load(response)
                    self.assertEqual(message['id'], counter)
                    return message['result']

            def tool(name, **args):
                response = rpc('tools/call', {'name': name, 'arguments': {'project_key': task.PROJECT, **args}})
                self.assertFalse(response.get('isError', False), response)
                return json.loads(response['content'][0]['text'])

            metadata = rpc('initialize', {'protocolVersion': '2025-06-18', 'capabilities': {},
                                          'clientInfo': {'name': 'verification', 'version': '1'}})
            self.assertEqual(metadata['protocolVersion'], '2025-06-18')
            rpc('notifications/initialized', notification=True)
            self.assertEqual({item['name'] for item in rpc('tools/list')['tools']},
                             {'fetch_inbox', 'mark_message_read', 'file_reservation_paths', 'reply_message',
                              'release_file_reservations'})
            inbox = tool('fetch_inbox', agent_name=task.AGENT, limit=1, unread_only=True,
                         include_bodies=True, mark_read=True)
            message = inbox[0]
            _, reason, _, reply, _ = message['body_md'].split('"')
            grants = tool('file_reservation_paths', agent_name=task.AGENT, paths=[task.FILE], reason=reason)
            sent = tool('reply_message', sender_name=task.AGENT, message_id=message['id'], body_md=reply)
            released = tool('release_file_reservations', agent_name=task.AGENT,
                            file_reservation_ids=[grants['granted'][0]['id']])
            answer = json.dumps({'assignment_id': message['id'], 'reply_id': sent['id'],
                                 'released_count': released['released']})
            self.assertEqual(self.grade(context, answer), (True, 'mailbox and final answer match'))
            self.assertFalse(self.grade(context, answer.replace('433', '434'))[0])
        with self.attempt('direct') as context:
            self.assertFalse(self.grade(context)[0])
            self.assertEqual(context.mailbox.events, [])

    def test_installed_numeric_workflow(self):
        if not BINARY.is_file():
            self.skipTest('build the native CLI first')
        ids = set(subprocess.check_output([BINARY, '--native-ids'], text=True).split())
        if not {'170', '171', '172', '175', '176', '178'} <= ids:
            self.skipTest('build with Jansson and libcurl first')
        installed = self.root / 'bin'
        subprocess.run([ROOT / 'cops.py', 'link', installed, '--native'], check=True, stdout=subprocess.DEVNULL)
        for combined_read in (True, False):
            with self.subTest(combined_read=combined_read), self.attempt('numeric') as context:
                def numeric(number, *args):
                    executable = installed / str(number)
                    self.assertTrue(executable.samefile(BINARY))
                    return subprocess.check_output([executable, *map(str, args)], env={**context['env'],
                                                   'PATH': os.defpath}, text=True, timeout=4)

                if combined_read:
                    header, _, body = numeric(178).partition('\n')
                    assignment = int(header.split('\t', 1)[0])
                else:
                    assignment = int(numeric(170, 1).split('\t', 1)[0])
                    body = numeric(171, assignment)
                _, reason, _, reply, _ = body.split('"')
                lease = int(numeric(175, task.FILE, '--reason', reason).split('\t', 1)[0])
                sent = int(numeric(172, assignment, reply))
                released = int(numeric(176, lease))
                answer = json.dumps({'assignment_id': assignment, 'reply_id': sent, 'released_count': released})
                self.assertTrue(self.grade(context, answer)[0])
                self.assertEqual(context.mailbox.read_ids, {assignment})


if __name__ == '__main__':
    unittest.main()
