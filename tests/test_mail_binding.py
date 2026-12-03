"""Mail commands must use the calling agent's private session, including after cd."""
import json
import os
from pathlib import Path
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
                   if not k.startswith(('AGENT_MAIL_', 'COPS_MAIL_', 'CLAUDE_CODE_'))}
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
