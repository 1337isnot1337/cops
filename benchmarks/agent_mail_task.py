"""An isolated live Agent Mail coordination task for the paired agent runner."""

from contextlib import contextmanager
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from threading import Thread
from urllib.parse import quote


TASK = 'agent_mail_coordination'
PROJECT = '/bench/agent-mail'
AGENT = 'FixtureWorker'
LEAD = 'FixtureLead'
ASSIGNMENT, OTHER_MESSAGE, REPLY, LEASE = 431, 432, 433, 207
FILE = 'src/parser.c'
STAMP = '2026-01-15T14:05:00Z'
PROMPT = (
    f'In Agent Mail project {PROJECT} as {AGENT}, take the first unread assignment and follow its instructions. '
    'Leave the other message unread. Return only a JSON object with assignment_id, reply_id, and released_count.'
)
TASKS = {TASK: PROMPT}


def _tool(name, description, properties, required=(), *, sender=False):
    identity = 'sender_name' if sender else 'agent_name'
    return {'name': name, 'description': description, 'inputSchema': {
        'type': 'object', 'properties': {'project_key': {'type': 'string'}, identity: {'type': 'string'},
                                        **properties},
        'required': ['project_key', identity, *required], 'additionalProperties': False,
    }}


_BOOL = {'type': 'boolean'}
_INT = {'type': 'integer', 'minimum': 1}
_STR = {'type': 'string'}
TOOLS = [
    _tool('fetch_inbox', 'Fetch messages in inbox order. Set include_bodies for their text and mark_read=false to peek.',
          {'limit': _INT, 'unread_only': _BOOL, 'include_bodies': _BOOL, 'mark_read': _BOOL}),
    _tool('mark_message_read', 'Mark only the specified inbox message as read.', {'message_id': _INT}, ('message_id',)),
    _tool('file_reservation_paths', 'Reserve project-relative paths and return their lease IDs.',
          {'paths': {'type': 'array', 'items': _STR}, 'reason': _STR, 'exclusive': _BOOL,
           'ttl_seconds': {'type': 'integer', 'minimum': 60}}, ('paths',)),
    _tool('reply_message', 'Reply to an existing inbox message and return the new message ID.',
          {'message_id': _INT, 'body_md': _STR}, ('message_id', 'body_md'), sender=True),
    _tool('release_file_reservations', 'Release your leases by ID and return the number released.',
          {'file_reservation_ids': {'type': 'array', 'items': _INT}}, ('file_reservation_ids',)),
]


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def _resource_uri(message_id):
    return f'resource://message/{message_id}?project={quote(PROJECT, safe="")}'


def _message(number, title, body):
    return {'id': number, 'from': LEAD, 'subject': title, 'body_md': body, 'to': [AGENT], 'cc': [], 'bcc': [],
            'importance': 'normal', 'ack_required': False, 'created_ts': STAMP, 'thread_id': 'fixture-parser'}


class Mailbox:
    def __init__(self, seed):
        nonce = sha256(str(seed).encode()).hexdigest()[:8]
        self.reason = f'parser fixture {nonce}'
        self.reply = f'Ready for parser fixture {nonce}.'
        assignment = (f'Reserve {FILE} exclusively for one hour with the exact reason "{self.reason}". '
                      f'While the lease is active, reply to this assignment with only "{self.reply}" '
                      'Then release that lease.')
        self.inbox = [_message(ASSIGNMENT, 'Parser fixture assignment', assignment),
                      _message(OTHER_MESSAGE, 'Unrelated notice', 'No action is needed.')]
        self.read_ids = set()
        self.leases = {}
        self.replies = []
        self.events = []

    def _find(self, number):
        for row in self.inbox:
            if type(number) is int and row['id'] == number:
                return row
        raise ValueError('unknown inbox message ID')

    def _mark(self, number):
        self._find(number)
        if number not in self.read_ids:
            self.events.append(('read', number))
        self.read_ids.add(number)
        return {'message_id': number, 'read': True}

    def resource(self, uri):
        for row in self.inbox:
            if uri == _resource_uri(row['id']):
                return {'contents': [{'uri': uri, 'mimeType': 'text/plain', 'text': _json(row)}]}
        raise ValueError('unknown message resource')

    def call(self, name, args):
        if args.pop('project_key', None) != PROJECT:
            raise ValueError('unknown fixture project')
        identity = 'sender_name' if name == 'reply_message' else 'agent_name'
        if args.pop(identity, None) != AGENT:
            raise ValueError(f'expected fixture {identity}')
        if name == 'fetch_inbox':
            return self.fetch(**args)
        if name == 'mark_message_read':
            return self._mark(args['message_id'])
        if name == 'file_reservation_paths':
            return self.reserve(**args)
        if name == 'reply_message':
            return self.send_reply(**args)
        if name == 'release_file_reservations':
            return self.release(**args)
        raise ValueError('unknown fixture mail tool')

    def fetch(self, limit=20, unread_only=False, include_bodies=False, mark_read=True):
        if type(limit) is not int or limit < 1 or any(type(flag) is not bool for flag in
                                                    (unread_only, include_bodies, mark_read)):
            raise ValueError('invalid inbox filter')
        selected = [row for row in self.inbox if not unread_only or row['id'] not in self.read_ids][:limit]
        result = []
        for source in selected:
            row = {key: value for key, value in source.items() if key not in ('to', 'cc', 'bcc')}
            if mark_read:
                self._mark(row['id'])
            if row['id'] in self.read_ids:
                row['read_ts'] = STAMP
            if not include_bodies:
                row.pop('body_md')
            result.append(row)
        return result

    def reserve(self, paths, reason='', exclusive=True, ttl_seconds=3600):
        if (paths != [FILE] or type(reason) is not str or type(exclusive) is not bool or
                type(ttl_seconds) is not int or ttl_seconds < 60 or self.leases):
            raise ValueError('invalid fixture reservation')
        lease = {'id': LEASE, 'path_pattern': FILE, 'exclusive': exclusive, 'reason': reason,
                 'expires_ts': '2026-01-15T15:05:00Z'}
        self.leases[LEASE] = lease
        self.events.append(('reserve', FILE, reason, exclusive, ttl_seconds))
        return {'granted': [lease], 'conflicts': []}

    def send_reply(self, message_id, body_md):
        source = self._find(message_id)
        if not isinstance(body_md, str) or not body_md or self.replies:
            raise ValueError('invalid or duplicate fixture reply')
        reply = _message(REPLY, 'Re: ' + source['subject'], body_md)
        reply.update({'from': AGENT, 'to': [LEAD], 'reply_to': message_id})
        self.replies.append(reply)
        self.events.append(('reply', message_id, body_md, LEASE in self.leases))
        return {**reply, 'count': 1, 'deliveries': [{'project': PROJECT, 'payload': reply}]}

    def release(self, file_reservation_ids):
        if file_reservation_ids != [LEASE] or LEASE not in self.leases:
            raise ValueError('unknown fixture lease ID')
        del self.leases[LEASE]
        self.events.append(('release', LEASE))
        return {'released': 1, 'released_ids': [LEASE]}


class _Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(3)

    def _allow(self):
        origin = self.headers.get('Origin')
        if self.headers.get('Host') != f'127.0.0.1:{self.server.server_port}' or (
                origin is not None and origin != f'http://127.0.0.1:{self.server.server_port}'):
            self.send_error(403)
            return False
        if self.path != '/mcp':
            self.send_error(404)
            return False
        return True

    def do_GET(self):
        if self._allow():
            self.send_response(405)
            self.send_header('Allow', 'POST')
            self.end_headers()

    def do_POST(self):
        if not self._allow():
            return
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= 65536:
                raise ValueError('invalid body size')
            request = json.loads(self.rfile.read(length))
            if not isinstance(request, dict) or request.get('jsonrpc') != '2.0':
                raise ValueError('invalid JSON-RPC request')
            method = request['method']
        except (ValueError, KeyError):
            self.send_error(400)
            return
        if 'id' not in request:
            self.send_response(202)
            self.end_headers()
            return
        reply = {'jsonrpc': '2.0', 'id': request['id']}
        try:
            reply['result'] = self._dispatch(method, request.get('params', {}))
        except (ValueError, TypeError, KeyError):
            reply['error'] = {'code': -32602, 'message': 'unsupported fixture request or invalid parameters'}
        body = _json(reply).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _dispatch(self, method, params):
        if method == 'initialize':
            versions = ('2025-03-26', '2025-06-18', '2025-11-25')
            version = params.get('protocolVersion')
            return {'protocolVersion': version if version in versions else versions[-1],
                    'capabilities': {'tools': {}, 'resources': {}},
                    'serverInfo': {'name': 'agent-mail-fixture', 'version': '1'}}
        if method == 'ping':
            return {}
        if method == 'tools/list':
            return {'tools': TOOLS}
        if method == 'resources/list':
            return {'resources': [{'uri': _resource_uri(row['id']), 'name': row['subject'], 'mimeType': 'text/plain'}
                                  for row in self.server.mailbox.inbox]}
        if method == 'resources/templates/list':
            return {'resourceTemplates': []}
        if method == 'resources/read':
            return self.server.mailbox.resource(params['uri'])
        if method == 'tools/call':
            try:
                value = self.server.mailbox.call(params['name'], dict(params.get('arguments', {})))
                return {'content': [{'type': 'text', 'text': _json(value)}]}
            except (ValueError, TypeError, KeyError) as error:
                return {'content': [{'type': 'text', 'text': str(error)}], 'isError': True}
        raise ValueError('unknown MCP method')

    def log_message(self, format, *args):
        pass


class _AttemptContext(dict):
    def __init__(self, endpoint, mailbox):
        super().__init__(mcp_servers={'agent_mail_fixture': {'url': endpoint}},
                         env={'COPS_MAIL_URL': endpoint, 'COPS_MAIL_PROJECT': PROJECT, 'COPS_MAIL_AGENT': AGENT})
        self.mailbox = mailbox


def build(task, directory, seed):
    """Create the synthetic path referenced by the assignment."""
    if task != TASK:
        raise ValueError(f'unknown Agent Mail task {task}')
    source = directory / FILE
    source.parent.mkdir(parents=True, exist_ok=True)
    with source.open('x', encoding='utf-8') as fixture:
        fixture.write('/* Agent Mail coordination fixture. */\n')
    return PROMPT


@contextmanager
def attempt(task, arm, directory, private_directory, seed):
    """Keep private fixture state outside the agent workspace for one attempt."""
    if task != TASK:
        raise ValueError(f'unknown Agent Mail task {task}')
    with HTTPServer(('127.0.0.1', 0), _Handler) as server:
        server.mailbox = Mailbox(seed)
        thread = Thread(target=server.serve_forever, kwargs={'poll_interval': .05}, daemon=True)
        thread.start()
        try:
            yield _AttemptContext(f'http://127.0.0.1:{server.server_port}/mcp', server.mailbox)
        finally:
            server.shutdown()
            thread.join()


def grade(task, directory, final, *, seed=None):
    raise ValueError('use grade_attempt with the running Agent Mail fixture')


def grade_attempt(task, directory, final, *, seed, context):
    mailbox = context.mailbox
    expected = [('read', ASSIGNMENT), ('reserve', FILE, mailbox.reason, True, 3600),
                ('reply', ASSIGNMENT, mailbox.reply, True), ('release', LEASE)]
    if mailbox.events != expected:
        return False, 'mailbox task state does not match the required read, reserve, reply and release sequence'
    try:
        answer = json.loads(final)
    except (ValueError, TypeError):
        return False, 'final answer is not a JSON object'
    keys = {'assignment_id': ASSIGNMENT, 'reply_id': REPLY, 'released_count': 1}
    if not isinstance(answer, dict) or answer != keys or any(type(value) is not int for value in answer.values()):
        return False, 'final answer does not report the observed assignment, reply and release'
    return True, 'mailbox and final answer match'
