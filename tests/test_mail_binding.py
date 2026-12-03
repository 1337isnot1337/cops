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
                   if not k.startswith(('AGENT_MAIL_', 'COPS_MAIL_', 'CLAUDE_CODE_', 'CODEX_'))}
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
            env = {k: v for k, v in os.environ.items() if not k.startswith(('AGENT_MAIL_', 'COPS_MAIL_', 'CODEX_', 'CLAUDE_'))}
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
