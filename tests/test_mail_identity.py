"""Mail commands in a session without a mailbox say so once and name every setting."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

BINARY = Path(__file__).resolve().parents[1] / 'build/cops'
PREFIXES = ('AGENT_MAIL_', 'ANTIGRAVITY_', 'CLAUDE_CODE_', 'CODEX_', 'COPS_MAIL_')


@unittest.skipUnless(BINARY.is_file(), 'build the native CLI with make')
class MailIdentityTests(unittest.TestCase):
    def setUp(self):
        if '170' not in subprocess.check_output([BINARY, '--native-ids'], text=True).split():
            self.skipTest('native mail requires Jansson and libcurl')
        state = tempfile.TemporaryDirectory()
        self.addCleanup(state.cleanup)
        self.env = {key: value for key, value in os.environ.items() if not key.startswith(PREFIXES)}
        self.env['XDG_STATE_HOME'] = state.name

    def error(self, *args, **settings):
        result = subprocess.run([BINARY, *args], env={**self.env, **settings}, capture_output=True, text=True)
        self.assertEqual((result.returncode, result.stdout, result.stderr.count('\n')), (2, '', 1))
        return result.stderr

    def test_every_command_names_all_three_settings(self):
        for settings in ({}, {'COPS_MAIL_PROJECT': '/fixture'}, {'COPS_MAIL_AGENT': 'Reader'}):
            for args in (('170',), ('171', '7'), ('173', 'Peer', 'subject', 'body'), ('175', 'path'), ('178',), ('179',)):
                with self.subTest(args=args, settings=settings):
                    error = self.error(*args, **settings)
                    self.assertIn('every mail command will fail. Continue without mail', error)
                    for name in ('COPS_MAIL_URL', 'COPS_MAIL_PROJECT', 'COPS_MAIL_AGENT'):
                        self.assertIn(name, error)

    def test_a_missing_url_is_named(self):
        self.assertIn('set COPS_MAIL_URL', self.error('170', COPS_MAIL_PROJECT='/fixture', COPS_MAIL_AGENT='Reader'))


if __name__ == '__main__':
    unittest.main()
