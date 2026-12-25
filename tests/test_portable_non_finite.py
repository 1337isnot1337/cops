"""JSON output has no NaN or infinity. Errors name the record and field holding one."""
from pathlib import Path
import tempfile
import unittest

from tests.portable_cli import run_cli


class NonFiniteTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.root / 'log.jsonl').write_text('{"id":1,"v":2}\n\n{"id":2,"v":NaN,"w":{"x":[1e999]}}\n{"id":3,"v":4}\n')
        (self.root / 'rows.json').write_text('[{"id":1,"v":2},{"id":2,"v":-1e999}]')

    def error(self, *args):
        result = run_cli(self.root, *args)
        self.assertEqual((result.returncode, result.stdout), (2, b''))
        return result.stderr.decode()

    def test_every_table_command_names_the_record_and_field(self):
        for args in [('116', 'log.jsonl', 'id', 'v'), ('616', 'log.jsonl', 'id', 'v'),
                     ('116', 'log.jsonl', 'v', '--save', 'out'), ('116', 'log.jsonl', 'id', '-w', 'v=4'),
                     ('117', 'log.jsonl', 'v'), ('617', 'log.jsonl', 'v'), ('117', 'log.jsonl', '-w', 'v=4'),
                     ('118', 'log.jsonl', 'v'), ('118', 'log.jsonl', 'id', '-g', 'v'), ('116', 'rows.json', 'v')]:
            with self.subTest(args=args):
                self.assertEqual(self.error(*args), "cops: record 2 field 'v': non-finite number\n")
        self.assertFalse((self.root / 'out').exists())
        for command in ('116', '616'):
            with self.subTest(command=command):
                self.assertEqual(self.error(command, 'log.jsonl', 'w'), "cops: record 2 field 'w': non-finite number\n")

    def test_tail_counts_from_the_end(self):
        for name in ('log.jsonl', 'rows.json'):
            with self.subTest(name=name):
                self.assertEqual(self.error('116', '-t', name, 'v'),
                                 f"cops: record {2 if name == 'log.jsonl' else 1} from the end field 'v': non-finite number\n")

    def test_unused_fields_and_unread_records_are_not_checked(self):
        for args, text in [(('116', '-b', 'log.jsonl', 'id'), '1\n2\n3\n'),
                           (('116', '-bn1', 'log.jsonl', 'v'), '2\n...\n'),
                           (('116', '-btn1', 'log.jsonl', 'v'), '...\n4\n')]:
            with self.subTest(args=args):
                result = run_cli(self.root, *args)
                self.assertEqual((result.returncode, result.stdout.decode()), (0, text), result.stderr)


if __name__ == '__main__':
    unittest.main()
