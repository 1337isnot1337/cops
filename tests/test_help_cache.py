"""Keep generated, noninteractive help consistent with the active argparse tree."""
import argparse
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import cops
from cops_codes import command_metadata

ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / 'build/cops'


class QueryTests(unittest.TestCase):
    def test_flag_lookup_by_meaning_and_optional_id(self):
        def lookup(*words, status=0):
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(cops.main(list(words)), status)
            if BINARY.is_file():
                p = subprocess.run([BINARY, *words], env=dict(os.environ, PATH=''), capture_output=True)
                self.assertEqual((p.returncode, p.stdout, p.stderr), (status, out.getvalue().encode(), b''))
            return out.getvalue()

        tail = '10 -t, --tail # take the last matching lines or paths, preserving order\n'
        self.assertEqual(lookup('8', '-f', '10', 'tail'), tail)
        self.assertEqual(lookup('8', '-fn1', '10', 'tail'), tail)
        self.assertEqual(lookup('8', '-f', '10', '-t'), tail)
        self.assertEqual(lookup('8', '-f', '29', '-C'), lookup('8', '-f', '29', 'context'))
        both = json.loads(lookup('508', '--flags', '529', '-c', '-C'))
        self.assertEqual(both['signatures'], [lookup('8', '-f', '529', name).strip()
                                              for name in ('count', 'context')])
        self.assertEqual(lookup('8', '-on1', 'grep', 'ranges'), lookup('8', '10'))
        self.assertEqual(lookup('8', '--flags', 'last matching lines'), tail)
        self.assertEqual(lookup('8', '-qn1', '528', '10'), '528 [PATH ...] # outline\n+1\n')
        self.assertEqual(json.loads(lookup('508', '--brief', '55', '555'))['signatures'],
                         [f'{n} ID [ARG...] [:: ID ...] # batch' for n in (55, 555)])
        self.assertEqual(lookup('8', '-f', '510', 'matching', 'ranges'),
                         '510 -L, --ranges # group consecutive matching lines as FILE:2-8,12 for windows (114)\n')
        self.assertIn('116 -w, --where KEY=VALUE', lookup('8', '-f', '116', 'WHerE'))
        self.assertIn('--save-gz FILE', lookup('8', '-f', '28', 'save-gz'))
        self.assertTrue(lookup('8', 'preview', 'edges').startswith('53 '))
        self.assertTrue(lookup('8', 'search', 'inside', 'function').startswith('29 '))
        self.assertEqual(lookup('8', '55', '555'),
                         '55 [-p | -f] ID [ARG...] [:: ID ...] # batch\n555 ID [ARG...] [:: ID ...] # batch\n')
        page = json.loads(lookup('508', '-f', '10', '--limit=2'))
        self.assertEqual(len(page['signatures']), 2)
        self.assertGreater(page['more'], 0)
        self.assertEqual(lookup('8', '-f', '29', 'absent-term', status=1), '')

    def test_lookup_multiple_ids_preserves_order_modes_and_limits(self):
        for args in [['8', '29', '528', '10'], ['508', '10', '519', '125', '-n', '2']]:
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(cops.main(args), 0)
            self.assertNotIn('--save', out.getvalue())
            if args[0] == '508':
                data = json.loads(out.getvalue())
                self.assertEqual([s.split()[0] for s in data['signatures']], ['10', '519'])
                self.assertEqual(data['more'], 1)
            else:
                self.assertEqual([s.split()[0] for s in out.getvalue().splitlines()], ['29', '528', '10'])
            if BINARY.is_file():
                got = subprocess.check_output([BINARY, *args], env=dict(os.environ, PATH=''))
                self.assertEqual(got.decode(), out.getvalue())

    def test_keyword_options_match_lookup_by_id_without_running_a_command(self):
        def lookup(*words):
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(cops.main(list(words)), 0)
            if BINARY.is_file():
                self.assertEqual(subprocess.check_output([BINARY, *words], env=dict(os.environ, PATH='')),
                                 out.getvalue().encode())
            return out.getvalue()

        for terms, code in (('disk free', '7'), ('count matches', '10'), ('compact references', '29'),
                            ('enclosing function', '114'), ('per file', '10'), ('source scopes', '10'),
                            ('match column', '10'), ('changed lines', '51'),
                            ('last matching lines', '10'), ('search tail', '10'), ('grep ranges', '10'),
                            ('changed functions', '51'),
                            ('git windows', '114'), ('files containing', '10'),
                            ('git python', '27'), ('git outline', '28'), ('git focus', '29'),
                            ('git review', '51'), ('mail preview', '170')):
            with self.subTest(terms=terms):
                expected = lookup('8', code)
                self.assertEqual(lookup('8', '-o', *terms.split(), '-n1').splitlines()[0], expected.strip())
                data = json.loads(lookup('508', '--options', terms))
                self.assertIn(expected.strip(), data['signatures'])

    def test_common_agent_terms_find_the_right_command(self):
        for term, n in [('callers', 29), ('git status', 51), ('regex', 10), ('jsonl', 116), ('wc', 125)]:
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(cops.main(['8', term]), 0)
            self.assertIn(str(n), [line.split()[0] for line in out.getvalue().splitlines()])

    def test_short_searches_by_tool_leave_other_substrings_intact(self):
        def lookup(*args):
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(cops.main(list(args)), 0, args)
            if BINARY.is_file():
                self.assertEqual(subprocess.check_output([BINARY, *args], env=dict(os.environ, PATH='')),
                                 out.getvalue().encode())
            return json.loads(out.getvalue())

        for term, ids in [('RG', [10]), ('sed', [11, 114]), ('cat', [11]), ('ls', [121]),
                          ('stat', [126]), ('du', [7]), ('ps', [132, 133]), ('jq', [3, 116]),
                          ('wc', [125]), ('df', [7]), ('sha256sum', [122]), ('grep', [10]),
                          ('ripgrep', [10]), ('usd', [56]), ('list files', [21]),
                          ('grep lines', [10, 29]), ('process memory', [132, 133]),
                          ('test', [26, 53]), ('tests', [26, 53]), ('run tests', [26, 53]),
                          ('run pytest', [26]), ('unittest', [53]), ('cops tests', [23]),
                          ('git diff', [51]), ('git diff --stat', [50]), ('git diff --name-only', [32]),
                          ('git rev-parse', [37]), ('git rev-parse --show-toplevel', [33]),
                          ('git worktree list', [46]), ('git branch', [34, 44]), ('git log', [42]),
                          ('git show', [30, 40]), ('git show --name-only', [40])]:
            with self.subTest(term=term):
                row = lookup('508', term)
                self.assertEqual([int(s.split()[0]) for s in row['signatures']], ids)
                self.assertEqual(row['more'], 0)
                if term.startswith('git '):
                    self.assertEqual(lookup('508', *term.split()), row)
        first = lookup('508', '-on1', 'sed')
        self.assertEqual(first['more'], 1)
        self.assertEqual(first['signatures'], lookup('508', '11')['signatures'])
        self.assertEqual(lookup('508', 'Git', '  Diff  '), lookup('508', 'git diff'))
        self.assertEqual(lookup('508', '-o', 'git', 'diff'), lookup('508', '51'))
        self.assertEqual(lookup('508', '-n1', 'git', 'show')['more'], 1)
        self.assertTrue(any(s.startswith('29 ') for s in lookup('508', 'foc')['signatures']))
        for key in ('23', '523', 'cops tests'):
            self.assertIn('COPS only', lookup('508', key)['signatures'][0])


@unittest.skipUnless(BINARY.is_file(), 'build native COPS with make')
class CachedHelp(unittest.TestCase):
    def test_every_leaf_and_group_without_python(self):
        env = dict(os.environ, COLUMNS='80', PYTHON_COLORS='0', NO_COLOR='1', PATH='')
        env.pop('FORCE_COLOR', None)
        # Since 3.14 argparse also checks __main__.__spec__ for a -m invocation.
        with (patch.dict(os.environ, env, clear=True), patch.object(sys, 'argv', ['cops']),
              patch.object(sys.modules['__main__'], '__spec__', None)):
            root = cops.parser()
            menu = next(a for a in root._actions if isinstance(a, argparse._SubParsersAction))
            for name, parser in menu.choices.items():
                if any(isinstance(a, argparse._SubParsersAction) for a in parser._actions):
                    self.assertEqual(subprocess.check_output([BINARY, name, '-h']), parser.format_help().encode())
            for number, _, _, leaf in command_metadata(menu):
                if number == 26:  # Every argument is for pytest.
                    continue
                with self.subTest(number=number):
                    self.assertEqual(subprocess.check_output([BINARY, str(number), '--help']),
                                     leaf.format_help().encode())

    def test_direct_aliases_and_custom_width_match_python(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for name in ('cops', '11', '510', '153', '27', '85', '585'):
                (folder / name).symlink_to(BINARY)
                py = folder / 'py' / name
                py.parent.mkdir(exist_ok=True)
                py.symlink_to(ROOT / 'cops.py')
                for width in ('80', '112'):
                    env = dict(os.environ, COLUMNS=width, PYTHON_COLORS='0', NO_COLOR='1')
                    argv = ['repo', 'check', '--help'] if name == 'cops' else ['--help']
                    self.assertEqual(subprocess.check_output([folder / name, *argv], env=env),
                                     subprocess.check_output([py, *argv], env=env))
