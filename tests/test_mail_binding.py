"""Mail commands must use the calling agent's private session, including after cd."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer

from test_native_mail import BINARY, Fixture


@unittest.skipUnless(BINARY.is_file(), 'build the native CLI with make')
class MailBindingTests(unittest.TestCase):
    def test_session_identity_and_overrides(self):
        if '170' not in subprocess.check_output([BINARY, '--native-ids'], text=True).split():
            self.skipTest('native mail unavailable')
        with tempfile.TemporaryDirectory() as tmp:
            server = ThreadingHTTPServer(('127.0.0.1', 0), Fixture)
            self.addCleanup(server.server_close)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            self.addCleanup(thread.join, 2)
            self.addCleanup(server.shutdown)
            url = f'http://127.0.0.1:{server.server_port}/mcp'
            state = Path(tmp) / 'cops/mail'
            state.mkdir(parents=True)
            record = state / 'session-a.json'
            record.write_text(json.dumps({'url': url, 'agent': 'AgentA', 'project': '/project/a'}))
            record.chmod(0o600)
            env = {k: v for k, v in os.environ.items()
                   if not k.startswith(('AGENT_MAIL_', 'ANTIGRAVITY_', 'COPS_MAIL_', 'CLAUDE_CODE_', 'CODEX_'))}
            env.update(XDG_STATE_HOME=tmp, CODEX_THREAD_ID='session-a')

            def peek(**settings):
                server.calls, server.replies = [], [[]]
                return subprocess.run([BINARY, '170'], cwd=tmp, env={**env, **settings}, capture_output=True)

            for overrides, agent in [({}, 'AgentA'), ({'COPS_MAIL_AGENT': 'Override'}, 'Override')]:
                reply = peek(**overrides)
                self.assertEqual((reply.returncode, reply.stdout, reply.stderr), (0, b'', b''))
                args = server.calls[0]['params']['arguments']
                self.assertEqual((args['agent_name'], args['project_key']), (agent, '/project/a'))

            for name in ['session-b', '../mail/session-a']:
                self.assertEqual(peek(COPS_MAIL_SESSION=name).returncode, 2)
                self.assertEqual(server.calls, [])
            record.chmod(0o644)
            self.assertEqual(peek().returncode, 2)
            self.assertEqual(server.calls, [])

    def test_antigravity_and_nested_clients(self):
        if '170' not in subprocess.check_output([BINARY, '--native-ids'], text=True).split():
            self.skipTest('native mail unavailable')
        with tempfile.TemporaryDirectory() as tmp, ThreadingHTTPServer(('127.0.0.1', 0), Fixture) as server:
            serving = threading.Thread(target=server.serve_forever, daemon=True)
            serving.start()
            state = Path(tmp) / 'cops/mail'
            state.mkdir(parents=True)
            for key in ['agy-1', 'codex-1', 'claude-1', 'claude-1.kid', 'pinned', 'codex-0.codex-1', 'codex-0.pin']:
                record = state / (key + '.json')
                record.write_text(json.dumps({'url': f'http://127.0.0.1:{server.server_port}/mcp', 'agent': key, 'project': '/fixture'}))
                record.chmod(0o600)
            env = {k: v for k, v in os.environ.items()
                   if not k.startswith(('AGENT_MAIL_', 'ANTIGRAVITY_', 'COPS_MAIL_', 'CLAUDE_', 'CODEX_'))}
            env['XDG_STATE_HOME'] = tmp
            agy, codex, claude = 'ANTIGRAVITY_CONVERSATION_ID', 'CODEX_THREAD_ID', 'CLAUDE_CODE_SESSION_ID'
            run = '"$0" 170; exit $?'

            def bound(outer, inner, command=run):
                # The shell stands in for a client: it starts with OUTER and gives INNER only to its command.
                server.calls, server.replies = [], [[]]
                given = ' '.join(f'{name}={value}' for name, value in inner.items())
                reply = subprocess.run(['/bin/sh', '-c', f'{given} {command}', str(BINARY)], env={**env, **outer},
                                       capture_output=True, timeout=6)
                agents = [call['params']['arguments']['agent_name'] for call in server.calls]
                return agents[0] if reply.returncode == 0 and len(agents) == 1 else reply.returncode

            try:
                in_claude = {claude: 'claude-1', 'COPS_MAIL_SESSION': 'claude-1'}
                self.assertEqual(bound({agy: 'agy-1'}, {}), 'agy-1')
                # A client started from another one keeps its own session.
                self.assertEqual(bound(in_claude, {agy: 'agy-1'}), 'agy-1')
                self.assertEqual(bound(in_claude, {codex: 'codex-1'}), 'codex-1')
                self.assertEqual(bound({codex: 'codex-1'}, {claude: 'claude-1'}), 'claude-1')
                self.assertEqual(bound({agy: 'agy-1'}, in_claude), 'claude-1')
                self.assertEqual(bound({agy: 'agy-1'}, {claude: 'claude-1', 'COPS_MAIL_SESSION': 'claude-1.kid'}), 'claude-1.kid')
                self.assertEqual(bound(in_claude, {agy: 'agy-1'}, f"/bin/sh -c '{run}' \"$0\"; exit $?"), 'agy-1')
                # It never borrows the enclosing session when its own is not registered.
                self.assertEqual(bound(in_claude, {agy: 'unregistered'}), 2)
                # A Codex child's PARENT.THREAD session also names the enclosing Codex.
                in_codex_child = {'CODEX_SESSION_ID': 'codex-0', codex: 'codex-1', 'COPS_MAIL_SESSION': 'codex-0.codex-1'}
                self.assertEqual(bound(in_codex_child, {claude: 'claude-1'}), 'claude-1')
                self.assertEqual(bound(in_codex_child, {claude: 'claude-1', 'COPS_MAIL_SESSION': 'codex-0.pin'}),
                                 'codex-0.pin')
                # A session chosen by the operator names no client and still applies.
                self.assertEqual(bound({claude: 'claude-1', 'COPS_MAIL_SESSION': 'pinned'}, {agy: 'agy-1'}), 'pinned')
                # One ancestor introducing several IDs does not show an order.
                self.assertEqual(bound({}, {agy: 'agy-1', claude: 'claude-1'}), 'agy-1')
                self.assertEqual(bound({}, {codex: 'codex-1', claude: 'claude-1'}), 'codex-1')
                self.assertEqual(bound({}, {agy: 'agy-1', **in_claude}), 'claude-1')
                # PID 1 hides the outer client. Don't borrow its registered mailbox.
                isolate = ['unshare', '-Urpf', '--mount-proc']
                if shutil.which('unshare') and not subprocess.run([*isolate, 'true'], capture_output=True).returncode:
                    shell = ' '.join(isolate) + ' /bin/sh -c \'' + run + '\' "$0"; exit $?'
                    self.assertEqual(bound(in_claude, {codex: 'codex-1'}, shell), 2)
                    self.assertEqual(server.calls, [])
                    self.assertEqual(bound({codex: 'codex-1'}, {claude: 'claude-1'}, shell), 2)
                    self.assertEqual(bound(in_claude, {codex: 'codex-1', 'COPS_MAIL_SESSION': 'pinned'}, shell),
                                     'pinned')
            finally:
                server.shutdown()
                serving.join()

    def test_concurrent_parent_and_child_threads(self):
        from concurrent.futures import ThreadPoolExecutor

        if '170' not in subprocess.check_output([BINARY, '--native-ids'], text=True).split():
            self.skipTest('native mail unavailable')
        with tempfile.TemporaryDirectory() as tmp, ThreadingHTTPServer(('127.0.0.1', 0), Fixture) as server:
            serving = threading.Thread(target=server.serve_forever, daemon=True)
            serving.start()
            state = Path(tmp) / 'cops/mail'
            state.mkdir(parents=True)
            server.calls, server.replies = [], [[] for _ in range(5)]
            env = {k: v for k, v in os.environ.items() if not k.startswith(('AGENT_MAIL_', 'ANTIGRAVITY_', 'COPS_MAIL_', 'CODEX_', 'CLAUDE_'))}
            env.update(XDG_STATE_HOME=tmp, CODEX_SESSION_ID='parent', CLAUDE_CODE_SESSION_ID='parent')

            def record(key, agent):
                path = state / (key + '.json')
                path.write_text(json.dumps({'url': f'http://127.0.0.1:{server.server_port}/mcp', 'agent': agent, 'project': '/fixture'}))
                path.chmod(0o600)
                return path

            def peek(thread, limit, **settings):
                return subprocess.run([BINARY, '170', str(limit)], env=dict(env, CODEX_THREAD_ID=thread, **settings), capture_output=True, timeout=6)

            try:
                record('parent', 'Parent')
                pair = record('parent.one', 'First')
                record('parent.two', 'Second')
                record('one', 'Standalone')
                with ThreadPoolExecutor(3) as pool:
                    checks = [pool.submit(peek, thread, limit) for thread, limit in [('parent', 1), ('one', 2), ('two', 3)]]
                    self.assertEqual([c.result().returncode for c in checks], [0, 0, 0])
                self.assertEqual(peek('one', 4, COPS_MAIL_SESSION='one').returncode, 0)
                self.assertEqual(peek('unknown', 5).returncode, 2)
                pair.chmod(0o644)
                self.assertEqual(peek('one', 5).returncode, 2)
                pair.chmod(0o600)
                pair.write_text('invalid')
                self.assertEqual(peek('one', 5).returncode, 2)
                pair.unlink()
                pair.symlink_to('parent.json')
                self.assertEqual(peek('one', 5).returncode, 2)
                pair.unlink()
                self.assertEqual(peek('one', 5).returncode, 2)
                self.assertEqual(peek('one', 5, CODEX_SESSION_ID='').returncode, 0)
                recipients = {r['params']['arguments']['limit']: r['params']['arguments']['agent_name'] for r in server.calls}
                self.assertEqual(recipients, {1: 'Parent', 2: 'First', 3: 'Second', 4: 'Standalone', 5: 'Standalone'})
                self.assertEqual(len(server.calls), 5)
            finally:
                server.shutdown()
                serving.join()
