"""Another session chooses its Agent Mail name. It must not reach the terminal as control characters."""
import json
import unittest

from tests import test_native_mail

# CSI, a bidirectional override, a line separator, an escape sequence and field breaks.
NAME = 'A\x9b31m\u202ereversed\u2028end\x1b[2J\t\n\\'
SHOWN = rb'A\u009b31m\u202ereversed\u2028end\x1b[2J\t\n\\'


@unittest.skipUnless(test_native_mail.BINARY.is_file(), 'build the native CLI with make')
class MailNameTests(unittest.TestCase):
    setUpClass = classmethod(test_native_mail.NativeMailTests.setUpClass.__func__)
    invoke = test_native_mail.NativeMailTests.invoke

    def test_inbox_and_agent_list_escape_names(self):
        row = dict(id=17, subject='é ready', ack_required=True, **{'from': NAME})
        self.assertEqual(self.invoke(170, replies=[[row]]).stdout, b'17\t' + SHOWN + '\té ready\tACK\n'.encode())
        self.assertEqual(self.invoke(177, replies=[[dict(name=NAME), dict(name='Zoë')]]).stdout,
                         SHOWN + '\nZoë\n'.encode())

    def test_reservation_escapes_the_returned_path(self):
        granted = dict(granted=[dict(id=7, path_pattern=NAME)], conflicts=[])
        self.assertEqual(self.invoke(175, 'src', replies=[granted]).stdout, b'7\t' + SHOWN + b'\n')

    def test_a_conflict_escapes_the_holder_and_the_path(self):
        conflict = dict(path=NAME, holders=[dict(agent_name=NAME)])
        result = self.invoke(175, 'src', replies=[dict(granted=[], conflicts=[conflict])], status=1)
        self.assertTrue(result.stderr.isascii(), result.stderr)
        self.assertEqual(json.loads(result.stderr.decode().removeprefix('conflict ')), conflict)

    def test_json_keeps_the_exact_name(self):
        row = dict(id=17, subject='s', ack_required=False, **{'from': NAME})
        self.assertEqual(json.loads(self.invoke(670, replies=[[row]]).stdout), [row])


if __name__ == '__main__':
    unittest.main()
