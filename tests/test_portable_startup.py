"""Plain positional reads must agree with the full Python CLI."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


CLI = Path(__file__).resolve().parents[1] / 'cops.py'


class PortableStartup(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix='cops startup ')
        self.addCleanup(directory.cleanup)
        self.file = Path(directory.name) / 'log'

    def read(self, *args):
        root = str(self.file.parent)
        env = dict(os.environ, XDG_STATE_HOME=root, HOME=root, USERPROFILE=root, COPS_TEXT_GZIP='0')
        result = subprocess.run([sys.executable, '-S', CLI, *map(str, args)], env=env,
                                cwd=root, capture_output=True, timeout=20)
        self.assertEqual((result.returncode, result.stderr), (0, b''))
        return result.stdout

    def test_physical_ranges(self):
        self.file.write_bytes(b'\n' * 65536 + b'\xff\0\r\n\nend')
        # The -- separator always selects the full parser.
        normal = self.read('11', '--', self.file, 65537, 65540)
        self.assertEqual(normal, b'\\udcff\0\r\n\nend\n')
        self.assertEqual(self.read('11', self.file, 65537, 65540), normal)
        self.assertEqual(self.read('lines', self.file, 65538), b'\n')
        self.assertEqual(self.read('11', self.file, 65540), b'')

    def test_exact_windows_do_not_load_source_or_text_handlers(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from unittest.mock import patch
        import cops

        self.file.write_bytes(b'one\ntwo\nthree\n')
        with patch.dict(sys.modules, cops_symbol=None, cops_source=None, cops_reads=None):
            with redirect_stdout(StringIO()) as out:
                self.assertEqual(cops.main(['114', '-b', f'{self.file}:2-3']), 0)
        self.assertEqual(out.getvalue(), 'two\nthree\n')

    def test_group_verbs_load_only_their_own_modules(self):
        # A fresh isolated process shows what the CLI itself imports.
        script = """if True:
            import sys
            sys.path.insert(0, sys.argv.pop(1))
            import cops
            cops.execute = lambda args: print(args.handler.__name__)
            if sys.argv[1] == '55':
                import cops_batch
                cops_batch.read(sys.argv[2:], cops.parser)
            else:
                cops.main()
            if sys.argv[1] in ('3', '49', '550', '51', '52'):
                assert not {'difflib', 'shutil'}.intersection(sys.modules)
            print(*sorted(name for name in sys.modules if name.startswith('cops_') or name == 'hashlib'))
            """
        for words, handler, modules in (
                ('3 log status', 'json_get', ''),
                ('616 log id', 'rows', 'cops_tables'),
                ('30 HEAD:log 1', 'blob_lines', 'cops_reads'),
                ('34', 'git_value', 'cops_local_reads hashlib'),
                ('48 HEAD', 'repo_contains', 'cops_inspect'),
                ('49', 'repo_inspect', ''),
                ('550 -q', 'repo_check', ''),
                ('51 -p', 'review', 'cops_review'),
                ('52 startup', 'task_brief', 'cops_brief'),
                ('55 52 example', 'task_brief', 'cops_batch cops_brief'),
                ('55 116 log id', 'rows', 'cops_batch cops_tables'),
                ('130 1', 'process_link', 'cops_local_reads hashlib'),
                ('132 1', 'process_usage', 'cops_inspect'),
                ('140 unit', 'service_read', 'cops_local_reads hashlib'),
                ('144 unit', 'service_state', 'cops_inspect')):
            with self.subTest(command=words):
                result = subprocess.run([sys.executable, '-IS', '-c', script, CLI.parent, *words.split()],
                                        cwd=self.file.parent, capture_output=True, text=True, timeout=20)
                self.assertEqual((result.returncode, result.stderr), (0, ''))
                self.assertEqual(result.stdout.splitlines(), [handler, ' '.join(sorted(['cops_codes', *modules.split()]))])

    def test_every_group_verb_matches_its_parser_in_the_full_group(self):
        import argparse
        import cops
        from cops_codes import COMMANDS

        def children(parser):
            return next((a.choices for a in parser._actions if isinstance(a, argparse._SubParsersAction)), {})

        groups = {}
        for command, verb in {route[:2] for route in COMMANDS.values() if len(route) > 1}:
            if command not in groups:
                groups[command] = children(children(cops.parser(command))[command])
            if verb not in groups[command]:
                continue  # A fixed option such as tb --statement.
            with self.subTest(command=command, verb=verb):
                leaf = children(children(cops.parser(command, verb))[command])[verb]
                self.assertEqual(leaf.format_help(), groups[command][verb].format_help())
                self.assertEqual(leaf._defaults, groups[command][verb]._defaults)

    def test_group_verbs_parse_and_fail_like_the_full_group(self):
        from contextlib import redirect_stderr, redirect_stdout
        from io import StringIO
        from unittest.mock import patch
        import cops

        def outcome(words):
            out, err = StringIO(), StringIO()
            with patch.object(cops, 'execute', vars), redirect_stdout(out), redirect_stderr(err):
                try:
                    code = cops.main(words)
                except SystemExit as exc:
                    code = exc.code
            return code, out.getvalue(), err.getvalue()

        build = cops.parser
        for words, status in (
                ('repo check . -g src --limit 3 --json', None), ('--json repo check --range A...B', None),
                ('551 -p', None), ('52 -s word', None), ('38 A..B --save out', None), ('503 f a b --host h', None),
                ('repo', 0), ('repo -h', 0), ('repo check -h', 0), ('51 -h', 0), ('json get -h', 0),
                ('repo chekc', 2), ('repo --json check', 2), ('50 --nope', 2), ('50 . extra', 2),
                ('50 --staged --range A..B', 2), ('51 -n 0', 2), ('52 -p -s word', 2), ('46 extra', 2),
                ('json get', 2), ('json get f', 2), ('process usage none', 2), ('service props unit', 2)):
            with self.subTest(command=words):
                actual = outcome(words.split())
                with patch.object(cops, 'parser', lambda command=None, leaf=None: build(command)):
                    self.assertEqual(actual, outcome(words.split()))
                if status is None:
                    self.assertIsInstance(actual[0], dict)
                else:
                    self.assertEqual(actual[0], status)

    def test_adding_arguments_does_not_measure_the_terminal(self):
        import argparse
        from unittest.mock import patch
        import cops

        with patch('shutil.get_terminal_size', side_effect=AssertionError('terminal measured')):
            parser = cops.CliParser(prog='cops', formatter_class=argparse.RawDescriptionHelpFormatter)
            parser.add_argument('--pair', nargs=2, metavar=('A', 'B'), help='two words ' * 12)
            with self.assertRaisesRegex(ValueError, 'metavar'):
                parser.add_argument('--bad', nargs=2, metavar=('A',))
        # Help still uses the requested formatter at the real width.
        for columns in ('60', '120'):
            with patch.dict(os.environ, COLUMNS=columns):
                plain = argparse.ArgumentParser(prog='cops', formatter_class=argparse.RawDescriptionHelpFormatter)
                plain.add_argument('--pair', nargs=2, metavar=('A', 'B'), help='two words ' * 12)
                self.assertEqual(parser.format_help(), plain.format_help())

    def test_home_expansion_after_path_normalization(self):
        self.file.write_bytes(b'home')
        literal = self.file.parent / '~'
        literal.mkdir()
        (literal / 'log').write_bytes(b'literal')
        self.assertEqual(self.read('11', './~/log', 1), b'home\n')

    def test_clipped_single_line(self):
        line = '🎻'.encode() * 6000 + b'\xff\r'
        self.file.write_bytes(line + b'\nnext')
        preview = self.read('11', self.file, 1).decode()
        self.assertEqual(len(preview), 6000)
        artifact = Path(preview.rsplit('Full text: ', 1)[1].rstrip('\n'))
        self.assertEqual(artifact.read_bytes(), line[:-2] + b'\\udcff\r')
