"""A shared SSH connection whose network path is gone must not hold up the next command."""
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import cops  # Puts src on the import path.
import cops_remote

# `dead` accepts shared sessions and never answers, like a master whose link is lost.
SSH = '''#!{python}
import os, sys, time
root = {root!r}
args = sys.argv[1:]
with open(root + '/calls', 'a') as calls:
    calls.write(repr(args) + '\\n')
if '-O' in args:
    sys.exit(255 if os.path.exists(root + '/connecting') else 0)
if os.path.exists(root + '/connecting'):
    time.sleep(1)
if 'ControlMaster=auto' in args and os.path.exists(root + '/late'):
    if os.fork() == 0:  # The master keeps the pipes after its client is killed.
        os.setsid()
        time.sleep(.6)
        os.execv('/bin/bash', ['bash', '-c', 'echo banner; ' + args[-1]])
    time.sleep(60)
if 'ControlMaster=auto' in args and os.path.exists(root + '/dead'):
    with open(root + '/unanswered', 'wb') as unanswered:
        while data := os.read(0, 65536):
            unanswered.write(data)
            unanswered.flush()
    sys.exit(0)
os.execv('/bin/bash', ['bash', '-c', args[-1]])
'''


@unittest.skipUnless(os.name == 'posix', 'POSIX control sockets')
class DroppedLinkTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir='/tmp')  # Control socket paths must stay short.
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / 'bin').mkdir()
        ssh = self.root / 'bin/ssh'
        ssh.write_text(SSH.format(python=sys.executable, root=str(self.root)))
        ssh.chmod(0o755)
        env = patch.dict(os.environ, PATH=f"{self.root / 'bin'}{os.pathsep}{os.environ['PATH']}",
                         XDG_RUNTIME_DIR=str(self.root), XDG_STATE_HOME=str(self.root / 'state'))
        env.start()
        self.addCleanup(env.stop)

    def share(self):
        directory = self.root / f'cops-ssh-{os.getuid()}'
        directory.mkdir(mode=0o700, exist_ok=True)
        (directory / 'cm-test').touch()

    def calls(self):
        return (self.root / 'calls').read_text().splitlines()

    def test_silent_shared_session_is_replaced_without_sending_the_script(self):
        self.share()
        (self.root / 'dead').touch()
        ran = self.root / 'ran'
        start = time.monotonic()
        with patch.object(cops_remote, 'SHARED_WAIT', .3):
            result = cops_remote.transport('fixture', f'echo once >> {ran}; echo out; echo err >&2; exit 7\n'.encode())
        self.assertLess(time.monotonic() - start, 5)
        self.assertEqual((result['exit_code'], result['stdout'], result['stderr']), (7, 'out\n', 'err\n'))
        self.assertGreaterEqual(result['elapsed_seconds'], .3)
        self.assertFalse(result['connection_reuse'])
        self.assertEqual(ran.read_text(), 'once\n')
        self.assertEqual((self.root / 'unanswered').read_bytes(), b'')
        shared, stop, private = self.calls()
        self.assertIn('ControlMaster=auto', shared)
        self.assertIn("'-O', 'stop'", stop)
        self.assertIn('ControlPath=none', private)

    def test_replaced_session_that_answers_late_is_ignored(self):
        self.share()
        (self.root / 'late').touch()
        ran, lines = self.root / 'ran', []
        with patch.object(cops_remote, 'SHARED_WAIT', .2):
            result = cops_remote.transport('fixture', f'echo once >> {ran}; echo a; sleep 1; echo b\n'.encode(),
                                           on_line=lines.append)
        self.assertEqual((result['exit_code'], result['stdout']), (0, 'a\nb\n'))
        self.assertEqual(lines, [b'a\n', b'b\n'])
        self.assertEqual(ran.read_text(), 'once\n')

    def test_slow_first_connection_is_not_replaced(self):
        self.share()  # Another host's socket.
        (self.root / 'connecting').touch()
        with patch.object(cops_remote, 'SHARED_WAIT', .2):
            result = cops_remote.transport('fixture', b'echo connected\n')
        self.assertEqual((result['exit_code'], result['stdout']), (0, 'connected\n'))
        self.assertTrue(result['connection_reuse'])
        self.assertEqual(len(self.calls()), 2)

    def test_answering_shared_session_hides_the_marker(self):
        self.share()
        lines = []
        body = b'printf "%s\\n" "$LINENO" a b\nno-such-command\n'
        for on_line in (None, lines.append):
            with self.subTest(streamed=on_line is not None):
                result = cops_remote.transport('fixture', body, on_line=on_line)
                self.assertTrue(result['connection_reuse'])
                self.assertEqual(result['stdout'], '1\na\nb\n')
                self.assertIn('line 2: no-such-command', result['stderr'])
                self.assertEqual(Path(result['stdout_log']).read_text(), '1\na\nb\n')
        self.assertEqual(lines, [b'1\n', b'a\n', b'b\n'])
        self.assertEqual(len(self.calls()), 2)

    def test_login_shell_output_before_the_marker_is_kept(self):
        self.share()
        ssh = self.root / 'bin/ssh'
        ssh.write_text(ssh.read_text().replace("args[-1]])", "'echo banner; printf partial; ' + args[-1]])"))
        result = cops_remote.transport('fixture', b'echo body\n')
        self.assertEqual(result['stdout'], 'banner\npartialbody\n')

    def test_first_connection_sends_the_plain_command(self):
        result = cops_remote.transport('fixture', b'echo first\n')
        self.assertEqual(result['stdout'], 'first\n')
        self.assertTrue(self.calls()[0].endswith("'fixture', 'bash -s']"))

    def test_failed_shared_session_reports_its_status(self):
        self.share()
        ssh = self.root / 'bin/ssh'
        ssh.write_text(f'#!{sys.executable}\nimport sys\nprint("refused", file=sys.stderr)\nsys.exit(255)\n')
        result = cops_remote.transport('fixture', b'echo never\n')
        self.assertEqual((result['exit_code'], result['stderr']), (255, 'refused\n'))
        self.assertTrue(result['remote_completion_unknown'])


if __name__ == '__main__':
    unittest.main()
