import argparse
import contextlib
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import cops
from cops_codes import COMMANDS, GROUPS, JSON_OFFSET, expand_command

CLI = Path(cops.__file__).resolve()


def leaves(parser, prefix=()):
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for name, child in action.choices.items():
                yield from leaves(child, (*prefix, name))
            return
    yield prefix


class CodeTests(unittest.TestCase):
    def test_every_operation_has_a_unique_text_and_json_id(self):
        routes = set(leaves(cops.parser())) - {('id',), ('link',)}
        ordinary = {command for command in COMMANDS.values() if not any(w.startswith('--') for w in command)}
        self.assertEqual(ordinary, routes)
        self.assertEqual(sum(len(words.split()) for _, _, words in GROUPS), len(ordinary))
        self.assertEqual(len(COMMANDS), len(set(COMMANDS.values())))
        for number, command in COMMANDS.items():
            self.assertTrue(0 < number < JSON_OFFSET)
            for offset, flags in ((0, []), (JSON_OFFSET, ['--json'])):
                code = str(number + offset)
                operands = ['42', '--', '--json', '2']
                want = [*flags, *command, *operands]
                self.assertEqual(expand_command(operands, code), want)
                self.assertEqual(expand_command([code, *operands], 'c'), want)
        for bad in ('0', '01', '500', '999', '1234'):
            with self.assertRaises(cops.CopsError):
                expand_command([bad], 'c')

    def test_links_are_idempotent_and_preserve_existing_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            taken = directory / '502'
            taken.symlink_to(directory / 'missing')
            with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(cops.main(['link', tmp]), 2)
                self.assertEqual(list(directory.iterdir()), [taken])
                taken.unlink()
                self.assertEqual(cops.main(['link', tmp]), 0)
                self.assertEqual(cops.main(['link', tmp]), 0)
            for link in directory.iterdir():
                self.assertTrue(link.samefile(CLI))
            def run(*args):
                return subprocess.run(args, capture_output=True, text=True, timeout=10)
            data = directory / 'data.json'
            data.write_text('{"status":"done"}')
            canonical = run(CLI, 'json', 'get', data, 'status', '--json')
            for argv in ((directory / '503', data, 'status'), (directory / 'c', '503', data, 'status')):
                coded = run(*argv)
                self.assertEqual((coded.returncode, coded.stdout, coded.stderr),
                                 (canonical.returncode, canonical.stdout, canonical.stderr))
                self.assertEqual(coded.returncode, 0)
            watched = run(directory / '502', data)
            self.assertEqual(watched.returncode, 0, watched.stderr)
            self.assertTrue(json.loads(watched.stdout)['terminal'])
            lookup = run(directory / 'c', 'id', 'job', 'watch')
            self.assertEqual((lookup.returncode, lookup.stdout), (0, '2\n'))

    def test_encoded_dispatch_keeps_ssh_boundary_and_watch_defaults(self):
        with patch.object(cops, 'execute', return_value=0) as execute:
            cops.main(['522', 'example.invalid', '--', 'echo', '--json', '502'])
            ssh = execute.call_args.args[0]
            self.assertEqual(ssh.command, 'ssh')
            self.assertTrue(ssh.json)
            self.assertEqual(ssh.ssh_argv, ['echo', '--json', '502'])
            cops.main(['job', 'watch', 'job.json', '--until', 'terminal', '--timeout', '300', '--json'])
            canonical = vars(execute.call_args.args[0])
            cops.main(['502', 'job.json'])
            self.assertEqual(vars(execute.call_args.args[0]), canonical)
