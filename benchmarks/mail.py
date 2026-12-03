"""Compare visible Agent Mail interaction tokens using synthetic mail and leases.

Run with Python and tiktoken. The built-in replay models the numeric CLI output.
Use --checkout to install numeric links privately and verify the replay against
the actual CLI and a temporary loopback fixture server.
"""

import argparse
from copy import deepcopy
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
from threading import Thread
from urllib.parse import quote

import tiktoken

from interactions import compact


PROJECT = '/projects/example-tools'
WORKER = 'codex.0123456789abcdef'
LEAD = 'codex.abcdef0123456789'
ASSIGNMENT = 431
LEASE = 207
FILE = 'src/parser.c'
STAMP = '2026-01-15T14:05:00Z'
BINDING = {'url': 'http://127.0.0.1:8765/mcp', 'project': PROJECT, 'agent': WORKER}

PRIMERS = {
    'mcp': f'Use Agent Mail project {PROJECT} and agent {WORKER}. Read explicit IDs through resources, then mark them read.',
    'numeric': ('Agent Mail uses the configured project and agent. '
                '170 inbox, 171 ID read, 172 ID BODY reply, 173 TO SUBJECT BODY send, '
                '175 PATH reserve, 176 ID release, 178 consume one unread message.'),
}

TASKS = {
    'empty': ('Check for unread Agent Mail.', 'No unread messages.'),
    'inbox': ('List unread assignment IDs and subjects.', '431 Review parser fixtures; 432 Verify release notes'),
    'read_id': ('Read the complete body of Agent Mail message 431.',
                'Review the boundary cases in the parser.\nFiles: src/parser.c'),
    'next': ('Consume one unread Agent Mail assignment and return its ID and complete body.',
             '431\nReview the boundary cases in the parser.\nFiles: src/parser.c'),
    'reply': ('Reply to message 431 with "I can review this." and give the reply ID.', '433'),
    'send': (f'Send {LEAD} a message, subject "Check complete", body "The fixture passed.". Give its ID.', '433'),
    'reserve': ('Reserve src/parser.c and give the lease ID.', '207'),
    'release': ('Release lease 207 and give the number of released leases.', '1'),
    'coordinate': ('Find the parser assignment, reserve its file, reply "I can review this.", then release the lease. '
                   'Give the assignment ID, reply ID, and number of leases released.', '431 433 1'),
}


def message(number, subject, body, sender=LEAD):
    return {'id': number, 'project_id': 7, 'sender_id': 8, 'thread_id': 'fixture-review',
            'topic': 'reviews', 'subject': subject, 'importance': 'normal', 'ack_required': False,
            'from': sender, 'created_ts': STAMP, 'read_ts': None, 'kind': 'to', 'attachments': [],
            'body_md': body, 'to': [WORKER], 'cc': [], 'bcc': []}


def resource_uri(number):
    return f'resource://message/{number}?project={quote(PROJECT, safe="")}'


class Fixture:
    def __init__(self, task):
        self.inbox = [] if task == 'empty' else [
            message(ASSIGNMENT, 'Review parser fixtures', TASKS['read_id'][1]),
            message(432, 'Verify release notes', 'Check how the release notes describe the fixture.'),
        ]
        self.leases = {LEASE: FILE} if task == 'release' else {}
        self.messages = []
        self.requests = []

    def call(self, tool, args):
        self.requests.append(tool)
        if tool == 'resources/read':
            assert args['uri'] == resource_uri(ASSIGNMENT)
            row = read_message(self.inbox, ASSIGNMENT)
            return deepcopy({key: row[key] for key in ('id', 'from', 'to', 'cc', 'bcc', 'subject', 'body_md')})
        assert args['project_key'] == PROJECT
        if tool == 'fetch_inbox':
            assert args['agent_name'] == WORKER and args['unread_only'] is True
            include_bodies = args.get('include_bodies', False)
            mark_read = args['mark_read']
            rows = [row for row in self.inbox if row['read_ts'] is None]
            rows = rows[:args.get('limit', 20)]
            if mark_read:
                assert args['limit'] == 1 and include_bodies is True
                for row in rows:
                    row['read_ts'] = STAMP
            rows = deepcopy(rows)
            if not include_bodies:
                for row in rows:
                    del row['body_md']
            for row in rows:
                for key in ('to', 'cc', 'bcc'):
                    del row[key]
                if row['read_ts'] is None:
                    del row['read_ts']
            return rows
        if tool == 'send_message' or tool == 'reply_message':
            assert args['sender_name'] == WORKER
            reply = tool == 'reply_message'
            message_id = 433 + len(self.messages)
            self.messages.append(dict(args))
            if reply:
                assert args['message_id'] == ASSIGNMENT and args['body_md'] == 'I can review this.'
                result = message(message_id, 'Re: Review parser fixtures', args['body_md'], WORKER)
                result.update(reply_to=ASSIGNMENT, to=[LEAD], cc=[], bcc=[])
            else:
                assert args['to'] == [LEAD] and args['subject'] == 'Check complete'
                assert args['body_md'] == 'The fixture passed.'
                result = message(message_id, args['subject'], args['body_md'], WORKER)
                result.update(to=[LEAD], cc=[], bcc=[])
            del result['kind'], result['read_ts']
            delivery = {'project': PROJECT, 'payload': result}
            details = {'deliveries': [delivery], 'count': 1, 'verified_sender': False}
            return {**result, **details} if reply else {**details, 'attachments': []}
        assert args['agent_name'] == WORKER
        if tool == 'mark_message_read':
            row = read_message(self.inbox, args['message_id'])
            row['read_ts'] = STAMP
            return {'message_id': row['id'], 'read': True}
        if tool == 'file_reservation_paths':
            assert not self.leases and args['paths'] == [FILE]
            assert args['exclusive'] is True and args['ttl_seconds'] == 3600
            self.leases[LEASE] = FILE
            return {'granted': [{'id': LEASE, 'path_pattern': FILE, 'exclusive': True,
                                 'reason': args.get('reason'), 'expires_ts': '2026-01-15T15:05:00Z'}],
                    'conflicts': []}
        if tool == 'release_file_reservations':
            ids = args['file_reservation_ids']
            assert ids == [LEASE] and self.leases.pop(LEASE) == FILE
            return {'released': len(ids), 'released_at': STAMP, 'released_ids': ids}
        raise ValueError(f'unexpected fixture tool {tool}')


def sent_id(value):
    return value['deliveries'][0]['payload']['id']


def read_message(rows, number):
    return next(row for row in rows if row['id'] == number)


def resource_result(args, value):
    return {'contents': [{'uri': args['uri'], 'mimeType': 'text/plain', 'text': compact(value)}]}


def text_result(value):
    return {'content': [{'type': 'text', 'text': compact(value)}]}


def terminated(text):
    return text if not text or text.endswith('\n') else text + '\n'


def numeric_text(code, value):
    if code in (170, 178):
        return ''.join(f"{row['id']}\t{row['from']}\t{row['subject']}" +
                       ('\tACK' if row['ack_required'] else '') + '\n' +
                       (terminated(row['body_md']) if code == 178 else '') for row in value)
    if code == 171:
        return terminated(value['body_md'])
    if code in (172, 173):
        return f'{sent_id(value)}\n'
    if code == 175:
        return ''.join(f"{row['id']}\t{row['path_pattern']}\n" for row in value['granted'])
    if code == 176:
        return f"{value['released']}\n"
    raise ValueError(f'unexpected fixture code {code}')


def replay(task, variant, invoke_numeric=None):
    fixture = Fixture(task)
    numeric = variant == 'numeric'
    wrapped = variant == 'mcp-wrapped'
    messages = []
    identity = {'project_key': PROJECT, 'agent_name': WORKER}
    sender = {'project_key': PROJECT, 'sender_name': WORKER}

    def call(code, operands, tool, args):
        call_id = f't{1 + len(messages) // 2}'
        if numeric:
            command = shlex.join(map(str, [code, *operands]))
            name, params = 'shell', {'cmd': command}
            if invoke_numeric:
                result = invoke_numeric(command, fixture)
            else:
                value = fixture.call(tool, args)
                if code == 171:
                    fixture.call('mark_message_read', {**identity, 'message_id': operands[0]})
                result = {'exit': 0, 'stdout': numeric_text(code, value), 'stderr': ''}
            assert result['exit'] == 0 and not result['stderr'], result
            value = result['stdout']
        else:
            params = args
            value = fixture.call(tool, args)
            if tool == 'resources/read':
                name = 'read_mcp_resource' if wrapped else tool
                params = {'server': 'agent_mail', **args} if wrapped else args
                result = resource_result(args, value) if wrapped else value
            else:
                name = ('mcp__agent_mail__' if wrapped else '') + tool
                result = text_result(value) if wrapped else value
        messages.extend([
            {'role': 'assistant', 'tool_calls': [{'id': call_id, 'type': 'function',
                                                  'function': {'name': name, 'arguments': compact(params)}}]},
            {'role': 'tool', 'tool_call_id': call_id, 'content': compact(result)},
        ])
        return value

    def inbox():
        value = call(170, [], 'fetch_inbox', {**identity, 'unread_only': True, 'mark_read': False})
        if numeric:
            fields = [line.split('\t') for line in value.splitlines()]
            return [(int(row[0]), row[2]) for row in fields]
        return [(row['id'], row['subject']) for row in value]

    def read(number):
        value = call(171, [number], 'resources/read', {'uri': resource_uri(number)})
        if numeric:
            return value.rstrip('\n')
        assert WORKER in value['to']
        call(None, [], 'mark_message_read', {**identity, 'message_id': number})
        return value['body_md']

    def reply(number):
        body = 'I can review this.'
        value = call(172, [number, body], 'reply_message', {**sender, 'message_id': number, 'body_md': body})
        return int(value) if numeric else sent_id(value)

    def send():
        subject, body = 'Check complete', 'The fixture passed.'
        value = call(173, [LEAD, subject, body], 'send_message',
                     {**sender, 'to': [LEAD], 'subject': subject, 'body_md': body})
        return int(value) if numeric else sent_id(value)

    def reserve(path):
        value = call(175, [path], 'file_reservation_paths',
                     {**identity, 'paths': [path], 'exclusive': True, 'ttl_seconds': 3600})
        return int(value.split('\t')[0]) if numeric else value['granted'][0]['id']

    def release(number):
        value = call(176, [number], 'release_file_reservations', {**identity, 'file_reservation_ids': [number]})
        return int(value) if numeric else value['released']

    if task in ('empty', 'inbox'):
        rows = inbox()
        answer = '; '.join(f'{number} {title}' for number, title in rows) or 'No unread messages.'
    elif task == 'read_id':
        answer = read(ASSIGNMENT)
    elif task == 'next':
        value = call(178, [], 'fetch_inbox', {**identity, 'unread_only': True, 'include_bodies': True,
                                             'mark_read': True, 'limit': 1})
        if numeric:
            header, _, body = value.partition('\n')
            number = int(header.split('\t', 1)[0])
            answer = f'{number}\n' + body.rstrip('\n')
        else:
            assert len(value) == 1
            answer = f"{value[0]['id']}\n{value[0]['body_md']}"
        assert fixture.requests == ['fetch_inbox'] and read_message(fixture.inbox, 432)['read_ts'] is None
    elif task == 'reply':
        answer = str(reply(ASSIGNMENT))
    elif task == 'send':
        answer = str(send())
    elif task == 'reserve':
        answer = str(reserve(FILE))
        assert fixture.leases == {LEASE: FILE}
    elif task == 'release':
        answer = str(release(LEASE))
        assert not fixture.leases
    else:
        assignment = next(number for number, subject in inbox() if 'parser' in subject)
        path = read(assignment).split('\nFiles: ', 1)[1]
        lease = reserve(path)
        reply_id = reply(assignment)
        answer = f'{assignment} {reply_id} {release(lease)}'
        assert not fixture.leases and fixture.requests == [
            'fetch_inbox', 'resources/read', 'mark_message_read', 'file_reservation_paths',
            'reply_message', 'release_file_reservations',
        ]
    expected = TASKS[task][1]
    assert answer == expected, (task, variant, answer, expected)
    assert len(fixture.messages) == int(task in ('reply', 'send', 'coordinate'))
    if task in ('read_id', 'next', 'coordinate'):
        assert read_message(fixture.inbox, ASSIGNMENT)['read_ts'] == STAMP
    return messages, answer


def report(encoding, traces):
    enc = tiktoken.get_encoding(encoding)

    def score(message):
        return len(enc.encode(compact(message), disallowed_special=()))

    print(f'\n{encoding} | task / variant | calls | calls tokens | results tokens | warm | cold')
    totals = {}
    for (task, variant), (tools, answer) in traces.items():
        primer = {'role': 'system', 'content': PRIMERS['numeric' if variant == 'numeric' else 'mcp']}
        user = {'role': 'user', 'content': TASKS[task][0]}
        final = {'role': 'assistant', 'content': answer}
        request = sum(map(score, tools[::2]))
        result = sum(map(score, tools[1::2]))
        warm = score([user, *tools, final])
        cold = score([primer, user, *tools, final])
        print(f'{task:10} {variant:11} {len(tools) // 2:2d} {request:5d} {result:5d} {warm:5d} {cold:5d}')
        total = totals.setdefault(variant, [0, 0, score(primer)])
        total[0] += warm
        total[1] += cold
    for variant, (warm, cold, primer) in totals.items():
        print(f'{variant:11} {len(TASKS)}/{len(TASKS)} correct; {warm} warm; {cold} cold; '
              f'{primer} primer tokens once per session')
    setup = score(BINDING)
    print(f'Synthetic numeric binding costs {setup} more tokens if shown in context once. '
          'A preconfigured binding is read from the environment or disk.')


class FixtureHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        if self.path != '/mcp':
            self.send_error(404)
            return
        request = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        reply = {'jsonrpc': '2.0', 'id': request['id']}
        try:
            method, args = request['method'], request['params']
            if method == 'resources/read':
                result = resource_result(args, self.server.fixture.call(method, args))
            elif method == 'tools/call':
                result = text_result(self.server.fixture.call(args['name'], args['arguments']))
            else:
                raise ValueError(f'unexpected RPC method {method}')
            reply['result'] = result
        except (AssertionError, KeyError, ValueError) as error:
            reply['error'] = {'code': -32602, 'message': str(error) or 'fixture arguments did not match'}
        body = compact(reply).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        pass


def live_numeric(checkout):
    checkout = checkout.resolve()
    binary = checkout / 'build/cops'
    needed = {'170', '171', '172', '173', '175', '176', '178'}
    if not binary.is_file() or not needed <= set(subprocess.check_output([binary, '--native-ids'], text=True).split()):
        raise ValueError('build the checkout with the native mail IDs before using --checkout')
    with tempfile.TemporaryDirectory(prefix='cops-mailbench-') as temp, HTTPServer(
            ('127.0.0.1', 0), FixtureHandler) as server:
        root = Path(temp)
        bin_dir = root / 'bin'
        subprocess.run([checkout / 'cops.py', 'link', bin_dir, '--native'], check=True, stdout=subprocess.DEVNULL)
        if not all((bin_dir / code).samefile(binary) for code in needed):
            raise ValueError('the installed numeric links do not point to the tested native binary')
        env = {'PATH': str(bin_dir) + os.pathsep + os.defpath, 'LC_ALL': 'C', 'HOME': str(root),
               'COPS_MAIL_URL': f'http://127.0.0.1:{server.server_port}/mcp',
               'COPS_MAIL_PROJECT': PROJECT, 'COPS_MAIL_AGENT': WORKER}

        def invoke(command, fixture):
            server.fixture = fixture
            proc = subprocess.run(['sh', '-c', command], cwd=root, env=env, text=True, capture_output=True, timeout=5)
            return {'exit': proc.returncode, 'stdout': proc.stdout, 'stderr': proc.stderr}

        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            return {(task, 'numeric'): replay(task, 'numeric', invoke) for task in TASKS}
        finally:
            server.shutdown()
            thread.join()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--checkout', type=Path, help='built checkout to verify with installed links and loopback MCP')
    args = parser.parse_args()
    traces = {(task, variant): replay(task, variant) for task in TASKS
              for variant in ('mcp-wrapped', 'mcp-direct', 'numeric')}
    if args.checkout:
        actual = live_numeric(args.checkout)
        assert actual == {key: traces[key] for key in actual}, 'CLI output differed from the numeric replay'
        traces.update(actual)
        print('Numeric results verified with installed CLI links and a loopback fixture server.')
    else:
        print('Numeric results use the deterministic replay. Pass --checkout to check the actual CLI.')
    print('The direct baseline uses unqualified MCP names and decoded results.')
    print('The wrapped baseline includes the observed MCP text result envelope. Both use the same calls.')
    print('Numeric rows include the shell call and its exit/stdout/stderr result envelope.')
    print('Warm includes the prompt and final answer. Cold includes the identity and command primer.')
    print('The prompts, task outcomes and fixture mutations match. This is a replay of fixed trajectories.')
    print('Model-specific tool schemas and transport metadata outside the message envelope are excluded.')
    for encoding in ('o200k_base', 'cl100k_base'):
        report(encoding, traces)


if __name__ == '__main__':
    main()
