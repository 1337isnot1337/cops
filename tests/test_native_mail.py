"""Run the native mail CLI against a loopback server with recorded requests."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import threading
import unittest
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / 'build/cops'
PROJECT = '/tmp/Mail & fixtures'
AGENT = 'CurrentAgent'
IDENTITY = {'agent_name': AGENT, 'project_key': PROJECT}


class Fixture(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.server.calls.append(request)
        if not self.server.replies:
            self.send_error(500, 'unexpected extra request')
            return
        payload = self.server.replies.pop(0)
        if payload is None:
            self.send_error(503)
            return
        if request['method'] == 'tools/call':
            payload = {'content': [{'type': 'text', 'text': json.dumps(payload)}]}
        body = json.dumps({'jsonrpc': '2.0', 'id': request['id'], 'result': payload}).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@unittest.skipUnless(BINARY.is_file(), 'build the native CLI with make')
class NativeMailTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ids = subprocess.check_output([BINARY, '--native-ids'], text=True).split()
        if '170' not in ids:
            raise unittest.SkipTest('native mail requires Jansson and libcurl')
        cls.server = ThreadingHTTPServer(('127.0.0.1', 0), Fixture)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.addClassCleanup(cls.server.server_close)
        cls.addClassCleanup(cls.server.shutdown)

    def invoke(self, *args, replies=(), status=0, python=False):
        self.server.calls = []
        self.server.replies = list(replies)
        env = dict(os.environ, COPS_MAIL_URL=f'http://127.0.0.1:{self.server.server_port}/mcp',
                   COPS_MAIL_PROJECT=PROJECT, COPS_MAIL_AGENT=AGENT, COPS_MAIL_TOKEN='')
        result = subprocess.run([ROOT / 'cops.py' if python else BINARY, *map(str, args)],
                                env=env, capture_output=True, timeout=8)
        self.assertEqual(result.returncode, status, result.stderr)
        self.assertEqual(len(self.server.calls), len(replies), self.server.calls)
        self.assertEqual(self.server.replies, [])
        return result

    def tool(self, index=-1):
        call = self.server.calls[index]
        self.assertEqual(call['method'], 'tools/call')
        return call['params']['name'], call['params']['arguments']

    def resource(self, message_id=17, recipients=None, body='body', returned_id=17, subject='Subject'):
        uri = f'resource://message/{message_id}?project={quote(PROJECT, safe="")}'
        message = {'id': returned_id, 'project_id': 9, 'from': 'Owner', 'subject': subject, 'body_md': body,
                   'to': [AGENT] if recipients is None else recipients, 'cc': [], 'bcc': []}
        return {'contents': [{'uri': uri, 'mimeType': 'text/plain', 'text': json.dumps(message)}]}

    def test_inbox_peek_agents_and_empty_text(self):
        self.assertEqual(self.invoke(170, replies=[[]]).stdout, b'')
        self.assertEqual(self.tool(), ('fetch_inbox', {**IDENTITY, 'mark_read': False,
                         'include_bodies': False, 'unread_only': True, 'limit': 20}))
        row = {'id': 17, 'from': 'Owner', 'subject': 'first\nline', 'ack_required': True,
               'irrelevant': 'ignored'}
        self.assertEqual(self.invoke('mail', 'inbox', 2, replies=[[row]]).stdout,
                         b'17\tOwner\tfirst\\nline\tACK\n')
        self.assertEqual(self.tool()[1]['limit'], 2)
        self.assertEqual(json.loads(self.invoke(670, replies=[[row]]).stdout)[0]['subject'], 'first\nline')
        self.assertEqual(self.invoke(177, replies=[[{'name': 'Owner'}]]).stdout, b'Owner\n')
        self.assertEqual(self.tool(), ('list_agents', {'project_key': PROJECT}))

    def test_embedded_nul_in_subject_preserves_inbox_and_read(self):
        row = {'id': 17, 'from': 'Owner', 'subject': 'a\0b', 'ack_required': False}
        self.assertEqual(self.invoke(170, replies=[[row]]).stdout, b'17\tOwner\ta\\x00b\n')
        self.assertEqual(json.loads(self.invoke(670, replies=[[row]]).stdout), [row])
        replies = [self.resource(subject=row['subject']), {'message_id': 17, 'read': True}]
        self.assertEqual(json.loads(self.invoke(671, 17, replies=replies).stdout)['subject'], row['subject'])

    def test_quiet_inbox_groups_only_adjacent_exact_subjects_and_ack(self):
        row = {'id': 19, 'from': 'Owner', 'subject': 'é\t\n\0A', 'ack_required': True}
        page = [row, {**row, 'id': 17, 'from': 'Peer'}, dict(row, id=20, ack_required=False),
                dict(row, id=18, subject='é\t\n\0a'), dict(row, id=16), dict(row, id=16)]
        expected = ('19,17\té\\t\\n\\x00A\tACK\n20\té\\t\\n\\x00A\n'
                    '18\té\\t\\n\\x00a\tACK\n16,16\té\\t\\n\\x00A\tACK\n').encode()
        request = ('fetch_inbox', {**IDENTITY, 'mark_read': False, 'include_bodies': False,
                                   'unread_only': True, 'limit': 20})
        for python, argv in ((False, (170, '-q')), (True, ('mail', 'inbox', '--quiet'))):
            self.assertEqual(self.invoke(*argv, python=python, replies=[page]).stdout, expected)
            self.assertEqual(self.tool(), request)
        plain = self.invoke(670, replies=[page]).stdout
        self.assertEqual(json.loads(plain), page)
        for argv in ((670, '--quiet'), (170, '-q', '--json')):
            self.assertEqual(self.invoke(*argv, replies=[page]).stdout, plain)
            self.assertEqual(self.tool(), request)
        self.assertEqual(self.invoke(170, '-q', replies=[[]]).stdout, b'')

    def test_quiet_inbox_page_limits_and_validation(self):
        row = {'id': 20, 'from': 'Owner', 'subject': 'ready', 'ack_required': False}
        page = [row, dict(row, id=19), dict(row, id=18)]
        full = self.invoke(170, '@17', '-q', 2, replies=[page], status=1)
        self.assertEqual(full.stdout, b'20,19\tready\n')
        self.assertIn(b'170 -q @17', full.stderr)
        self.assertEqual(self.tool()[1]['limit'], 3)
        self.assertEqual(self.invoke(170, '-q', '@19', 2, replies=[page]).stdout, b'20\tready\n')
        malformed = {**row, 'id': 18, 'from': None}
        bad = self.invoke(170, '-q', '@19', replies=[[row, malformed]], status=2)
        self.assertEqual(bad.stdout, b'')
        self.assertIn(b'recover with 171 20', bad.stderr)
        self.assertFalse(self.tool()[1]['mark_read'])
        self.invoke(170, '-q', '-b', status=2)
        self.invoke(670, '--bodies', '--quiet', status=2, python=True)
        self.invoke(178, '-q', status=2)
        self.invoke(171, '-q', 20, status=2)

    def test_body_peek_one_request_no_mark_and_no_unrelated_fields(self):
        row = {'id': 19, 'from': 'Owner', 'subject': 'ready', 'ack_required': True}
        prefix = 'é' * 319 + '🍏'
        page = [dict(row, id=17, body_md='older'), dict(row, body_md=prefix + 'z', private='SECRET'),
                dict(row, id=20, body_md='a\nb\n')]
        for python, args in ((False, (670, '@18', '-b', 2)),
                             (True, ('--json', 'mail', 'inbox', '--bodies', '@18', 2))):
            result = self.invoke(*args, replies=[page], status=1, python=python)
            self.assertEqual(json.loads(result.stdout), [dict(row, body_md=prefix, truncated=True)])
            self.assertIn(b'170 -b @18', result.stderr)
            self.assertEqual(self.tool(), ('fetch_inbox', {**IDENTITY, 'limit': 3, 'unread_only': True,
                                                          'mark_read': False, 'include_bodies': True}))
        result = self.invoke(170, '-b', '@18', 3, replies=[page])
        expected = f'19\tOwner\tready\tACK\n{prefix}\n171 19\n20\tOwner\tready\tACK\na\nb\n'
        self.assertEqual(result.stdout, expected.encode())
        self.assertEqual(self.tool()[1]['mark_read'], False)
        self.assertEqual(self.invoke(170, '-b', replies=[[page[0], row]], status=2).stdout, b'')
        self.invoke(170, '-b', '@0', status=2)
        self.invoke(170, '--', '-b', status=2)

    def test_incremental_peek(self):
        def row(message_id):
            return {'id': message_id, 'from': 'Owner', 'subject': 'ready', 'ack_required': True}
        # ID comparison also works when the server returns rows in a different order.
        page = [row(19), row(17), row(20)]
        for argv in ((670, '@18'), ('--mail-call', '170', 'json', '--', '@18', 20),
                     ('--json', 'mail', 'inbox', '@18', 20)):
            got = json.loads(self.invoke(*argv, replies=[page]).stdout)
            self.assertEqual(got, [row(19), row(20)])
            self.assertEqual(self.tool()[1], {**IDENTITY, 'limit': 21, 'unread_only': True,
                                              'mark_read': False, 'include_bodies': False})
        self.assertEqual(self.invoke(170, '@20', replies=[page]).stdout, b'')
        self.assertEqual(len(self.invoke(170, '@16', 3, replies=[page]).stdout.splitlines()), 3)
        self.assertEqual(len(self.invoke(170, '@16', 3, replies=[page + [row(15)]]).stdout.splitlines()), 3)
        full = self.invoke(170, '@16', 3, replies=[page + [row(18)]], status=1)
        self.assertIn(b'page full', full.stderr)
        self.assertEqual(len(full.stdout.splitlines()), 3)
        # A malformed row, even below the cutoff, remains a malformed server response.
        bad = self.invoke(170, '@20', replies=[[{'id': 17}]], status=2)
        self.assertIn(b'unexpected', bad.stderr)
        bad = self.invoke(670, '@17', replies=[[row(20), {'id': 19}, row(17)]], status=2)
        self.assertEqual(bad.stdout, b'')
        self.assertIn(b'recover with 171 20', bad.stderr)
        self.assertIn(b'recover with 171 19', bad.stderr)
        self.assertNotIn(b'171 17', bad.stderr)
        self.assertFalse(self.tool()[1]['mark_read'])
        self.invoke(170, '@15', 2, replies=[[row(20), row(19), {'id': 18}]], status=2)
        self.assertFalse(self.tool()[1]['mark_read'])
        self.invoke(170, '@0', replies=[], status=2)

    def test_exact_read_large_body_and_ack(self):
        body = ('é' * 18000) + '\0'
        resource = self.resource(body=body)
        receipt = {'message_id': 17, 'read': True}
        self.assertEqual(self.invoke(171, 17, replies=[resource, receipt]).stdout, body.encode() + b'\n')
        self.assertEqual(self.server.calls[0]['params'], {'uri': resource['contents'][0]['uri']})
        self.assertEqual(self.tool(), ('mark_message_read', {**IDENTITY, 'message_id': 17}))
        self.assertEqual(json.loads(self.invoke(671, 17, replies=[resource, receipt]).stdout)['body_md'], body)
        self.assertEqual(self.invoke(174, 17, replies=[{'acknowledged': True, 'message_id': 17}]).stdout,
                         b'17\n')
        self.assertEqual(self.tool(), ('acknowledge_message', {**IDENTITY, 'message_id': 17}))

    def test_reservation_parameters(self):
        receipt = {'granted': [{'id': 7, 'path_pattern': '-literal'}], 'conflicts': []}
        for argv in [(175, '--reason', 'QA', '--ttl=90', '--', '-literal'),
                     ('mail', 'reserve', '--ttl', 90, '--reason=QA', '--', '-literal')]:
            result = self.invoke(*argv, replies=[receipt])
            self.assertEqual(result.stdout, b'7\t-literal\n')
            name, args = self.tool()
            self.assertEqual((name, args['paths'], args['reason'], args['ttl_seconds'], args['exclusive']),
                             ('file_reservation_paths', ['-literal'], 'QA', 90, True))
        self.invoke(175, PROJECT + '/src/a.py', PROJECT + '//b', PROJECT, PROJECT + '-other/c', 'd', replies=[receipt])
        self.assertEqual(self.tool()[1]['paths'], ['src/a.py', 'b', PROJECT, PROJECT + '-other/c', 'd'])
        for value in (0, 1, 59):
            self.invoke(175, 'path', '--ttl', value, replies=[], status=2)
            self.assertEqual(self.server.calls, [])
        self.invoke(175, 'path', '--ttl', 60, replies=[receipt])
        self.assertEqual(self.tool()[1]['ttl_seconds'], 60)

    def test_read_requires_verified_recipient_message_and_receipt(self):
        for resource in [self.resource(recipients=['SomeoneElse']), self.resource(returned_id=18)]:
            self.assertEqual(self.invoke(171, 17, replies=[resource], status=2).stdout, b'')
        self.assertEqual(self.invoke(171, 17, replies=[self.resource(), {'message_id': 17, 'read': False}],
                                     status=2).stdout, b'')
        broadcast = self.resource(recipients=['project:fixture'])
        delivery = {'message_id': 17, 'project_id': 9, 'project_mailbox': {'address': 'project:fixture',
                                                                          'agents': []}}
        self.assertEqual(self.invoke(171, 17, replies=[broadcast, [], delivery], status=2).stdout, b'')
        self.assertEqual(self.tool(), ('get_message_delivery_receipt', {'message_id': 17, 'project_key': PROJECT}))
        delivery['project_mailbox']['agents'].append({'agent': AGENT})
        self.assertEqual(self.invoke(171, 17, replies=[broadcast, [], delivery, {'message_id': 17, 'read': True}])
                         .stdout, b'body\n')

    def test_broadcast_read_uses_scoped_nonconsuming_inbox(self):
        broadcast = self.resource(recipients=['project:fixture'])
        row = {'id': 17, 'project_id': 9, 'kind': 'project', 'read_ts': None}
        receipt = {'message_id': 17, 'read': True}
        self.assertEqual(self.invoke(171, 17, replies=[broadcast, [dict(row, id=18), row], receipt]).stdout,
                         b'body\n')
        self.assertEqual(self.tool(1), ('fetch_inbox', {**IDENTITY, 'limit': 64, 'unread_only': False,
                                                      'include_bodies': False, 'mark_read': False}))
        self.assertEqual(self.tool(), ('mark_message_read', {**IDENTITY, 'message_id': 17}))
        for other in (dict(row, id=18), dict(row, project_id=10), dict(row, kind='to')):
            self.assertEqual(self.invoke(171, 17, replies=[broadcast, [other], {}], status=2).stdout, b'')
            self.assertEqual(self.tool()[0], 'get_message_delivery_receipt')
        # A read is repeated after a 503 (None here), but not after a malformed reply.
        for bad, requests in ((None, 4), ({}, 1)):
            self.assertEqual(self.invoke(171, 17, replies=[broadcast, *[bad] * requests], status=2).stdout, b'')
            self.assertEqual([call['params'].get('name') for call in self.server.calls], [None] + ['fetch_inbox'] * requests)
        self.assertEqual(self.invoke(171, 17, replies=[broadcast, [row], dict(receipt, message_id=18)],
                                     status=2).stdout, b'')

    def test_broadcast_reread_requires_matching_server_receipt(self):
        broadcast = self.resource(recipients=['project:fixture'])
        row = {'id': 17, 'project_id': 9, 'kind': 'project', 'read_ts': '2026-12-17T09:00:00.123456Z'}
        self.assertEqual(self.invoke(171, 17, replies=[broadcast, [row]]).stdout, b'body\n')
        self.assertEqual(self.tool()[0], 'fetch_inbox')
        for other in (dict(row, id=18), dict(row, project_id=10), dict(row, kind='to')):
            self.assertEqual(self.invoke(171, 17, replies=[broadcast, [other], {}], status=2).stdout, b'')
            self.assertEqual(self.tool()[0], 'get_message_delivery_receipt')
        for stamp in (True, '', 'already read', '2026-02-31T12:34:56.000000Z', '2026-12-17T09:00:00.123456Z\x00'):
            self.assertEqual(self.invoke(171, 17, replies=[broadcast, [dict(row, read_ts=stamp)], {}],
                                         status=2).stdout, b'')
            self.assertEqual(self.tool()[0], 'mark_message_read')

    def test_broadcast_filter_preserves_inclusive_boundary(self):
        for stamp, bound in [('2026-12-17T09:00:00.000001Z', '2026-12-17T09:00:00Z'),
                             ('2026-12-17T09:00:00.1Z', '2026-12-17T09:00:00Z'),
                             ('2024-02-29T09:00:00.1Z', '2024-02-29T09:00:00Z'),
                             ('2026-02-29T09:00:00.1Z', None), ('2026-12-17T24:00:00.123456Z', None),
                             ('2026-12-17T09:00:00.0000001Z', None),
                             ('2026-02-31T09:00:00.123456Z', None), ('invalid.123Z', None),
                             ('2026-12-17T09:00:00.000000Z', None), ('2026-12-17T09:00:00Z', None)]:
            broadcast = self.resource(recipients=['project:fixture'])
            item = broadcast['contents'][0]
            item['text'] = json.dumps(dict(json.loads(item['text']), topic='news', created_ts=stamp))
            row = {'id': 17, 'project_id': 9, 'kind': 'project'}
            self.invoke(171, 17, replies=[broadcast, [row], {'message_id': 17, 'read': True}])
            _, query = self.tool(1)
            self.assertEqual(query['topic'], 'news')
            self.assertEqual(query.get('since_ts'), bound)
            self.assertFalse(query['mark_read'])

    def test_send_reply_idempotency_and_failure_never_replay(self):
        response = {'deliveries': [{'payload': {'id': 44}}]}
        for replay in (False, True):
            result = self.invoke(173, '--thread', 't', 'Peer', 'title', 'two\nlines', '--topic', 'cops',
                                 '--key', 'once', replies=[{**response, 'idempotent_replay': replay}])
            self.assertEqual(result.stdout, b'44\n')
            self.assertEqual(self.tool(), ('send_message', {'project_key': PROJECT, 'sender_name': AGENT,
                             'to': ['Peer'], 'subject': 'title', 'body_md': 'two\nlines', 'thread_id': 't',
                             'topic': 'cops', 'idempotency_key': 'once'}))
        for failure in [None, {'deliveries': []}, {'error': {'message': 'duplicate key conflict'}}]:
            result = self.invoke(173, 'Peer', 'title', 'text', '--key', 'once', replies=[failure], status=2)
            self.assertEqual(result.stdout, b'')
            self.assertTrue(result.stderr)
        self.assertEqual(self.invoke(672, 17, 'reply', '--key', 'k', replies=[{'id': 45}]).stdout,
                         b'{"id":45}\n')
        self.assertEqual(self.tool(), ('reply_message', {'project_key': PROJECT, 'sender_name': AGENT,
                         'message_id': 17, 'body_md': 'reply', 'idempotency_key': 'k'}))
        self.assertEqual(self.invoke(172, '--key', 'k', '--', 17, '--help', replies=[{'id': 46}]).stdout,
                         b'46\n')
        self.invoke(173, '--thread=-thread', '--topic=-topic', '--key=-key', '--', 'Peer', 'Title', '--json',
                    replies=[response])
        args = self.tool()[1]
        self.assertEqual((args['thread_id'], args['topic'], args['idempotency_key'], args['body_md']),
                         ('-thread', '-topic', '-key', '--json'))

    def test_reserve_ids_only_for_complete_ordered_grants(self):
        paths = ['src/a', '-i']
        grants = [{'id': 19, 'path_pattern': paths[0]}, {'id': 7, 'path_pattern': paths[1]}]
        receipt = {'granted': grants, 'conflicts': []}
        options = ['--reason', 'QA', '--', *paths]
        ordinary = self.invoke(175, *options, replies=[receipt])
        request = self.tool()
        self.assertEqual(ordinary.stdout, b'19\tsrc/a\n7\t-i\n')
        for argv in [(175, '-i'), ('mail', 'reserve', '-i')]:
            self.assertEqual(self.invoke(*argv, *options, replies=[receipt]).stdout, b'19 7\n')
            self.assertEqual(self.tool(), request)
        self.assertEqual(self.invoke('mail', 'reserve', '-i', *options, replies=[receipt], python=True).stdout,
                         b'19 7\n')
        self.assertEqual(self.tool(), request)
        plain_json = self.invoke(675, *options, replies=[receipt])
        self.assertEqual(self.invoke(675, '-i', *options, replies=[receipt]).stdout, plain_json.stdout)
        self.assertEqual(self.tool(), request)
        for changes, status in [
            ({'granted': grants[:1]}, 0),
            ({'granted': grants[::-1]}, 0),
            ({'granted': [grants[0], {'id': 7, 'path_pattern': './-i'}]}, 0),
            ({'granted': grants + [grants[0]]}, 0),
            ({'conflicts': [{'path': 'src/a', 'holder': 'peer'}]}, 1),
            ({'granted': [{'id': 0, 'path_pattern': paths[0]}]}, 2),
        ]:
            response = {**receipt, **changes}
            plain = self.invoke(175, *options, replies=[response], status=status)
            compact = self.invoke(175, '-i', *options, replies=[response], status=status)
            self.assertEqual((compact.stdout, compact.stderr), (plain.stdout, plain.stderr))

    def test_reservations_keep_grant_ids_conflicts_and_explicit_releases(self):
        conflict = {'path': 'shared', 'holders': [{'agent': 'Peer'}]}
        response = {'granted': [{'id': 12, 'path_pattern': 'own'}], 'conflicts': [conflict]}
        partial = self.invoke(175, 'own', 'shared', replies=[response], status=1)
        self.assertEqual(partial.stdout, b'12\town\n')
        self.assertIn(b'Peer', partial.stderr)
        self.assertEqual(self.tool(), ('file_reservation_paths', {**IDENTITY, 'paths': ['own', 'shared'],
                         'exclusive': True, 'ttl_seconds': 3600}))
        self.assertEqual(json.loads(self.invoke(675, 'own', 'shared', replies=[response], status=1)
                                    .stdout)['conflicts'], [conflict])
        for invalid in [(), ('0',), ('12', 'not-an-id')]:
            self.invoke(176, *invalid, status=2)
        self.assertEqual(self.invoke(176, 12, 13, replies=[{'released': 1}]).stdout, b'1\n')
        self.assertEqual(self.tool(), ('release_file_reservations', {**IDENTITY, 'file_reservation_ids': [12, 13]}))
