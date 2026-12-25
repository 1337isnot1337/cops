"""A synthetic Agent Mail server with scripted faults. It implements only what cops and mail-work call."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Lock, Thread
import time
from urllib.parse import parse_qs, unquote, urlsplit

PORT = 8765
STAMP = '2026-01-15T14:05:00.000000Z'


class MailError(Exception):
    pass


class Mailbox:
    def __init__(self, case):
        mail = case['mail']
        self.project = case['project']
        self.agents = {name: '' for name in [*mail.get('agents', []), *([case['agent']] if mail.get('registered', True) else [])]}
        self.faults = [dict(fault) for fault in mail.get('fault', [])]
        self.messages, self.read, self.leases = {}, set(), {}
        self.sent, self.tasks, self.keys, self.requests = [], [], {}, []
        self.lock, self.next_id = Lock(), 900
        for row in mail.get('message', []):
            self.messages[row['id']] = self.message(row['id'], row['from'], [row.get('to', case['agent'])],
                                                    row['subject'], row['body'])
        for number, row in enumerate(mail.get('lease', []), 301):
            self.leases[number] = {'id': number, 'path_pattern': row['path'], 'agent': row['agent'], 'exclusive': True,
                                   'reason': row.get('reason', ''), 'expires_ts': '2030-01-01T00:00:00.000000Z'}

    def message(self, number, sender, to, subject, body):
        return {'id': number, 'project_id': 1, 'from': sender, 'to': to, 'cc': [], 'bcc': [], 'subject': subject,
                'body_md': body, 'importance': 'normal', 'ack_required': False, 'created_ts': STAMP}

    def state(self):
        with self.lock:
            return {'sent': self.sent, 'tasks': self.tasks, 'read': sorted(self.read), 'requests': self.requests,
                    'leases': [row for row in self.leases.values()]}

    def fault(self, name):
        for fault in self.faults:
            if fault['tool'] in (name, '*') and fault.setdefault('times', 1) > 0:
                fault['times'] -= 1
                return fault
        return None

    def uri(self, uri):
        parts = urlsplit(uri)
        number = int(unquote(parts.path.strip('/')))
        if parse_qs(parts.query).get('project') != [self.project] or number not in self.messages:
            raise MailError(f'Message not found: {number}')
        return number

    def call(self, name, args):
        if args.pop('project_key', None) != self.project:
            raise MailError('Project not found. Use ensure_project to create it first.')
        agent = args.pop('sender_name', None) or args.pop('agent_name', None)
        if agent not in self.agents and name != 'list_agents':
            close = ', '.join(repr(name) for name in list(self.agents)[:3])
            raise MailError(f'Agent {agent!r} not found in project {self.project!r}. Did you mean: {close}? '
                            'Agent names are case-insensitive but must match exactly')
        if agent:
            self.requests.append([agent, name])
        key = args.pop('idempotency_key', None)
        if key:
            previous = self.keys.get((name, key))
            if previous:
                if previous[0] != args:
                    raise MailError('IDEMPOTENCY_KEY_CONFLICT: key was used with different arguments')
                return previous[1]
            recorded = json.loads(json.dumps(args))
        method = getattr(self, 'tool_' + name, None)
        if not method:
            raise MailError(f'unknown tool {name}')
        value = method(agent, **args)
        if key:
            self.keys[name, key] = recorded, value
        return value

    def tool_fetch_inbox(self, agent, limit=20, unread_only=False, include_bodies=False, mark_read=True, **_):
        rows = []
        for number, source in sorted(self.messages.items(), reverse=True):
            if agent not in source['to'] or (unread_only and number in self.read):
                continue
            row = {**source, 'kind': 'direct', 'read_ts': STAMP if number in self.read else None}
            if not include_bodies:
                row.pop('body_md')
            if mark_read:
                self.read.add(number)
            rows.append(row)
        return rows[:limit]

    def tool_fetch_inbox_events(self, agent, after=0, limit=20, position_now=False):
        rows = [row for _, row in sorted(self.messages.items()) if agent in row['to']]
        page = {'events': [], 'next_cursor': len(rows), 'has_more': False, 'tail_cursor': len(rows),
                'oldest_available_cursor': 1 if rows else None}
        if not position_now:
            page['events'] = [{'cursor': n, 'message_id': row['id'], 'kind': 'direct', 'delivered_ts': STAMP,
                               **{key: row[key] for key in ('from', 'subject', 'importance', 'ack_required')}}
                              for n, row in enumerate(rows, 1) if n > after][:limit]
            page['next_cursor'] = page['events'][-1]['cursor'] if page['events'] else after
            page['has_more'] = page['next_cursor'] < len(rows)
        return page

    def tool_mark_message_read(self, agent, message_id):
        self.read.add(message_id)
        return {'message_id': message_id, 'read': True}

    def tool_acknowledge_message(self, agent, message_id):
        self.read.add(message_id)
        return {'message_id': message_id, 'acknowledged': True}

    def post(self, agent, to, subject, body):
        self.next_id += 1
        row = self.message(self.next_id, agent, to, subject, body)
        self.messages[self.next_id] = row
        self.sent.append(row)
        return row

    def tool_send_message(self, agent, to, subject, body_md, **_):
        for name in to:
            if name not in self.agents:
                raise MailError(f'Agent {name!r} not found in project {self.project!r}')
        row = self.post(agent, to, subject, body_md)
        return {'deliveries': [{'project': self.project, 'payload': row}], 'count': 1}

    def tool_reply_message(self, agent, message_id, body_md, **_):
        source = self.messages.get(message_id)
        if not source:
            raise MailError(f'Message not found: {message_id}')
        return self.post(agent, [source['from']], 'Re: ' + source['subject'], body_md)

    def tool_file_reservation_paths(self, agent, paths, ttl_seconds=3600, exclusive=True, reason=''):
        granted, conflicts = [], []
        for path in paths:
            if path.startswith('/'):
                raise MailError(f"Pattern appears to be an absolute path: '{path}'. Use project-relative paths instead.")
            holders = [row for row in self.leases.values() if row['path_pattern'] == path and row['agent'] != agent]
            if holders:
                conflicts.append({'path': path, 'holders': holders})
                continue
            self.next_id += 1
            row = {'id': self.next_id, 'path_pattern': path, 'agent': agent, 'exclusive': exclusive, 'reason': reason,
                   'expires_ts': '2030-01-01T00:00:00.000000Z'}
            self.leases[self.next_id] = row
            self.requests.append([agent, 'reserved', path])
            granted.append(row)
        return {'granted': granted, 'conflicts': conflicts}

    def tool_release_file_reservations(self, agent, file_reservation_ids=None):
        ids = [n for n in file_reservation_ids or [] if n in self.leases and self.leases[n]['agent'] == agent]
        for number in ids:
            del self.leases[number]
        return {'released': len(ids)}

    def tool_list_agents(self, agent=None):
        return [{'name': name, 'task': task} for name, task in self.agents.items()]

    def tool_set_task(self, agent, task):
        self.agents[agent] = task
        self.tasks.append([agent, task])
        return {'task': task}


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        box = self.server.mailbox
        request = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        params = request.get('params', {})
        read = request['method'] == 'resources/read'
        name = 'read_message' if read else params.get('name')
        with box.lock:
            fault = box.fault(name)
            reply = {'jsonrpc': '2.0', 'id': request['id']}
            if not fault or fault.get('commits'):
                try:
                    if read:
                        text = json.dumps(box.messages[box.uri(params['uri'])])
                        reply['result'] = {'contents': [{'uri': params['uri'], 'text': text}]}
                    else:
                        value = box.call(name, dict(params['arguments']))
                        reply['result'] = {'content': [{'type': 'text', 'text': json.dumps(value)}]}
                except MailError as error:
                    if read:
                        reply['error'] = {'code': -32000, 'message': str(error)}
                    else:
                        text = json.dumps({'error': {'message': str(error)}})
                        reply['result'] = {'isError': True, 'content': [{'type': 'text', 'text': text}]}
        status = 200
        if fault and fault['kind'] == 'hang':
            time.sleep(fault.get('seconds', 35))
            return
        if fault and fault['kind'] == 'error':
            reply.pop('result', None)
            reply['error'] = {'code': -32000, 'message': fault['text']}
        if fault and fault['kind'] == 'status':
            status = fault['status']
        body = json.dumps(reply).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def serve(mailbox):
    server = ThreadingHTTPServer(('127.0.0.1', PORT), Handler)
    server.daemon_threads = True
    server.mailbox = mailbox
    Thread(target=server.serve_forever, daemon=True).start()
