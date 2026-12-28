"""End-to-end navigation of untrusted working-tree text, without importing it."""
from contextlib import chdir, redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import cops
import cops_source

ROOT = Path(__file__).resolve().parents[1]


class NavigationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(chdir(tmp.name))
        Path('app.py').write_text(
            "raise RuntimeError('must not be executed')\n"
            "class Client:\n"
            "    @staticmethod\n"
            "    async def read(\n"
            "        request: str, fallback='x'\n"
            "    ) -> str:\n"
            "        return request or fallback\n"
            "\n"
            "def caller(obj):\n"
            "    return obj.read('now')\n"
            "def reader(): pass\n")
        Path('test_app.py').write_text("def test_read():\n    assert Client.read('ok')\n")

    def invoke(self, *args, status=0):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            actual = cops.main(list(args))
        self.assertEqual(actual, status, err.getvalue())
        if int(args[0]) >= 500:
            return json.loads(out.getvalue()) if out.getvalue() else {}
        return out.getvalue()

    def test_outline_filter_qualified_signatures_and_paging(self):
        first = self.invoke('528', 'app.py', '-n', '2')
        self.assertEqual(first['next'], 2)
        self.assertEqual([(r['name'], r['start'], r['end']) for r in first['symbols']],
                         [('Client', 2, 7), ('Client.read', 3, 7)])
        self.assertIn('async Client.read(request: str', first['symbols'][1]['signature'])
        self.assertEqual(self.invoke('28', '-s2', 'app.py'), '9-10 caller(obj)\n11 reader()\n')
        self.assertEqual(self.invoke('28', '-m', '', 'app.py', status=2), '')
        data = self.invoke('528', '-mCLIENT', '-n1', 'app.py', '--save', 'index.json')
        self.assertEqual(len(data['symbols']), 1)
        self.assertEqual(len(json.loads(Path('index.json').read_text())['symbols']), 2)
        page = self.invoke('528', '-x', 'Client.read', '--expand=caller', '-n1', 'app.py', '--save', 'expanded.json')
        self.assertNotIn('source', page['symbols'][0])
        saved = json.loads(Path('expanded.json').read_text())['symbols']
        self.assertEqual([s['name'] for s in saved if 'source' in s], ['Client.read', 'caller'])
        self.assertIn('@staticmethod', saved[1]['source'])
        self.assertEqual(self.invoke('28', '-lxread', '-s1', '-n2', 'app.py'),
                         '3-7 Client.read\n' + saved[1]['source'] + '\n9-10 caller\n+ -s 3\n')
        both = self.invoke('528', '-lx', 'Client.read,caller,read', 'app.py')['symbols']
        self.assertEqual([row['name'] for row in both if 'source' in row], ['Client.read', 'caller'])
        self.assertEqual(self.invoke('28', '-x', 'read,,caller', 'app.py', status=2), '')
        self.assertEqual(self.invoke('28', '-cxread', 'app.py', status=2), '')
        self.assertEqual(self.invoke('28', '-mNothing', 'app.py', status=1), '')
        self.assertEqual(self.invoke('28', '-s-1', 'app.py', status=2), '')

    def test_count_all_before_paging_and_save_complete_results(self):
        self.assertEqual(self.invoke('28', '-c', 'app.py', '-n1'), '4\n')
        self.assertEqual(self.invoke('528', '--count', '-mCLIENT', '-s1', 'app.py'), {'symbols': 2})
        self.assertEqual(self.invoke('28', '-c', '-mnot_here', 'app.py', status=1), '0\n')
        self.assertEqual(self.invoke('29', '-c', 'read', 'app.py'), '1 definition, 1 reference\n')
        self.assertEqual(self.invoke('29', '-c', 'read', 'app.py', '-r0'), '1 definition\n')
        self.assertEqual(self.invoke('529', '-c', 'read,missing', 'app.py', status=1),
                         {'definitions': 1, 'references': 1, 'missing': ['missing']})
        data = self.invoke('529', '--count', 'read', 'app.py', 'test_app.py', '-r1', '--save', 'all.json')
        self.assertEqual((data['definitions'], data['references']), (1, 2))
        raw = json.loads(Path('all.json').read_text())
        self.assertEqual(len(raw['references']), 2)
        self.assertIn('return request', raw['definitions'][0]['source'])

    def test_location_views_keep_ranges_and_group_consecutive_references(self):
        self.assertEqual(self.invoke('28', '-l', 'app.py', '-m', 'Client'),
                         '2-7 Client\n3-7 Client.read\n')
        Path('uses.py').write_text("def run():\n    read('one')\n    read('two')\nread('three')\n")
        output = self.invoke('29', '-la', 'read', 'app.py', 'uses.py')
        self.assertEqual(output, 'app.py\n3-7 Client.read\nrefs\n10 caller\nuses.py\n2,3 run\n4\n')
        data = self.invoke('529', '--locations', 'read', 'app.py', 'uses.py', '-r', '2', '--save', 'sites')
        self.assertEqual(data['definitions'], [{'path': 'app.py', 'name': 'Client.read', 'start': 3, 'end': 7}])
        self.assertEqual(data['more_references'], 2)
        self.assertEqual(data['references'][0], {'path': 'app.py', 'line': 10, 'scope': 'caller'})
        saved = json.loads(Path('sites').read_text())
        self.assertEqual(len(saved['references']), 4)
        self.assertNotIn('fallback', Path('sites').read_text())
        index = self.invoke('528', '-l', 'app.py', '-s1', '-n1')
        self.assertEqual(index['symbols'], data['definitions'])
        self.assertEqual(index['next'], 2)

    def test_signature_view_retains_reference_text_without_a_body(self):
        result = self.invoke('529', '-s', 'read', 'app.py')
        self.assertNotIn('source', result['definitions'][0])
        signature = result['definitions'][0]['signature']
        self.assertEqual(signature, "async Client.read(request: str, fallback='x') -> str")
        self.assertEqual(result['references'][0]['text'], "    return obj.read('now')")
        self.assertEqual(self.invoke('29', '--signatures', 'Client.read', 'app.py', '-r0'),
                         f'3-7 {signature}\n')
        self.assertIsNone(cops_source.plain_source('focus', ['-ls', 'read', 'app.py'], False))

    def test_reference_context_requires_reference_text(self):
        for flags in (['-lC2'], ['-cC2'], ['-dC2'], ['-C2', '-r0']):
            self.assertEqual(self.invoke('29', *flags, 'read', 'app.py', 'test_app.py', status=2), '')
        with self.assertRaises(SystemExit):
            self.invoke('29', '-C-1', 'read', 'app.py')
        self.assertEqual(self.invoke('529', '-C0', 'read', 'app.py'), self.invoke('529', 'read', 'app.py'))

    def test_reference_context_merges_across_scopes_and_stops_at_definitions(self):
        Path('calls.py').write_text('read(0)\ndef read(x):\n    return x\ndef run():\n    read(1)\nread(2)\n')
        refs = 'refs\n@@1-1:1\nread(0)\n@@4-6:5 run,6\ndef run():\n    read(1)\nread(2)\n'
        self.assertEqual(self.invoke('29', '-C2', 'read', 'calls.py'),
                         '2-3\ndef read(x):\n    return x\n' + refs)
        self.assertEqual(self.invoke('29', '-sC2', 'read', 'calls.py'), '2-3 read(x)\n' + refs)
        self.assertEqual(self.invoke('529', '-C2', 'run', 'calls.py')['reference_windows'], [])

    def test_reference_labels_restart_at_files_and_module_lines(self):
        calls = ('def process_items():\n    read(1)\n    read(2)\n    read(3)\n'
                 '    other()\n    read(4)\nread(5)\n')
        Path('a.py').write_text('def read(x): pass\n' + calls)
        Path('b.py').write_text(calls)
        args = ['-sa', 'read', 'a.py', 'b.py']
        self.assertEqual(self.invoke('29', *args),
                         'a.py\n1 read(x)\nrefs\n3 process_items: read(1)\n 4: read(2)\n'
                         ' 5: read(3)\n 7: read(4)\n8: read(5)\nb.py\n'
                         '2 process_items: read(1)\n 3: read(2)\n 4: read(3)\n 6: read(4)\n7: read(5)\n')
        refs = self.invoke('529', *args)['references']
        self.assertEqual([r['scope'] for r in refs], (['process_items'] * 4 + [None]) * 2)
        self.assertIn('@@2-8:3-5,7 process_items,8\n' + calls,
                      self.invoke('29', '-saC1', 'read', 'a.py'))
        self.assertIn('@@3-5±1 process_items\n' + ''.join(calls.splitlines(True)[:5]),
                      self.invoke('29', '-sr3', '-C1', 'read', 'a.py'))
        self.assertEqual(self.invoke('29', '-le', 'read', 'process_items', 'a.py'),
                         '2-7 process_items:3-5,7\n')

    @unittest.skipUnless((ROOT / 'build/grammars/tree_sitter_c').is_dir(), 'needs C grammar')
    def test_reference_context_cleans_crlf_without_changing_definition_source(self):
        Path('calls.c').write_bytes(b'int pick(void) { return 1; }\r\nint run(void) {\r\n    return pick();\r\n}\r\n')
        data = self.invoke('529', '-C2', 'pick', 'calls.c')
        self.assertEqual(data['definitions'][0]['source'], 'int pick(void) { return 1; }\r')
        self.assertEqual(data['reference_windows'][0]['lines'], ['int run(void) {', '    return pick();', '}'])
        Path('other.c').write_bytes(b'int next(void) {\r\n    return pick();\r\n}\r')
        both = self.invoke('529', '-sC2', 'pick', 'calls.c', 'other.c')
        self.assertEqual(both['reference_windows'][1]['lines'], ['int next(void) {', '    return pick();', '}\r'])

    def test_reference_context_pages_never_include_hidden_hits_or_bodies(self):
        Path('calls.py').write_text('def read(): pass\ndef run():\n    read()\n    read(42)\n'
                                    'def read(): return 99\nread(3)\n')
        args = ['--context=2', '-n1', '-r1', 'read', 'calls.py', 'test_app.py']
        with patch.object(cops_source, 'document', wraps=cops_source.document) as document:
            page = self.invoke('529', *args, '--save', 'all.json')
            self.assertEqual(document.call_count, 2)
        page.pop('saved_to')
        self.assertEqual(page, self.invoke('529', *args))
        self.assertEqual((page['more_definitions'], page['more_references']), (1, 3))
        self.assertEqual(page['references'], [dict(path='calls.py', line=3, scope='run')])
        self.assertEqual(page['reference_windows'], [dict(path='calls.py', first=2, last=3, matches=[3],
                                                         lines=['def run():', '    read()'])])
        self.assertEqual(self.invoke('29', *args),
                         'calls.py\n1\ndef read(): pass\nrefs\n@@2-3:3 run\ndef run():\n    read()\n'
                         '+1 definitions\n+3 references\n')
        saved = json.loads(Path('all.json').read_text())
        self.assertEqual(saved, self.invoke('529', '-aC2', 'read', 'calls.py', 'test_app.py'))
        self.assertEqual([(w['path'], w['first'], w['last'], w['matches']) for w in saved['reference_windows']],
                         [('calls.py', 2, 4, [3, 4]), ('calls.py', 6, 6, [6]), ('test_app.py', 1, 2, [2])])

    def test_reference_context_groups_same_scope_and_stops_at_unshown_definition(self):
        Path('two.py').write_text('def read(): pass\ndef driver():\n    read()\n    read()\n'
                                  'def read(): return 999\n')
        args = ['-sC4', '-n1', '-r2', 'read', 'two.py', 'test_app.py']
        text = self.invoke('29', *args)
        self.assertIn('@@2-4:3,4 driver\ndef driver():\n    read()\n    read()\n', text)
        self.assertNotIn('999', text)
        page = self.invoke('529', *args, '--save', 'all.json')
        page.pop('saved_to')
        self.assertEqual(page, self.invoke('529', *args))
        self.assertEqual(page['more_references'], 1)
        self.assertEqual(len(page['reference_windows']), 1)
        self.assertEqual(len(json.loads(Path('all.json').read_text())['reference_windows']), 2)

    def test_focus_bodies_references_missing_and_word_boundaries(self):
        result = self.invoke('529', 'Client.read', 'app.py', 'test_app.py', 'app.py')
        row, = result['definitions']
        self.assertEqual(row['source'], '\n'.join(Path('app.py').read_text().splitlines()[2:7]))
        self.assertEqual([(r['path'], r['line'], r['scope']) for r in result['references']],
                         [('app.py', 10, 'caller'), ('test_app.py', 2, 'test_read')])
        partial = self.invoke('529', 'absent,read', 'app.py', status=1)
        self.assertEqual(partial['missing'], ['absent'])
        self.assertIn('9-10\ndef caller', self.invoke('29', 'caller', 'app.py', '-r0'))
        self.assertEqual(self.invoke('29', 'x..y', 'app.py', status=2), '')
        self.assertEqual(self.invoke('29', 'read', '-r-1', 'app.py', status=2), '')

    def test_prefix_reads_related_definitions_once_and_keeps_scope_boundaries(self):
        Path('more.py').write_text(
            'class Other:\n'
            '    def read_next(self):\n'
            '        def inner(): pass\n'
            'def test_read_again(): pass\n'
            'read_later()\nunread_later()\n')
        paths = ['app.py', 'test_app.py', 'more.py']
        row = self.invoke('529', '-r0', 'Client.read,read*,test_read*', *paths)
        self.assertEqual([r['name'] for r in row['definitions']],
                         ['Client.read', 'reader', 'test_read', 'Other.read_next', 'test_read_again'])
        one = self.invoke('529', 'Other.re*,missing*', *paths, status=1)
        self.assertEqual([r['name'] for r in one['definitions']], ['Other.read_next'])
        self.assertEqual(one['missing'], ['missing*'])
        self.assertEqual([r['line'] for r in one['references'] if r['path'] == 'more.py'], [5])
        for bad in ('*', 'Client.*', 'r*d', 'read**'):
            self.invoke('29', bad, 'app.py', status=2)
        self.invoke('29', '-d', 'read*', 'app.py', 'more.py', status=2)

    def test_prefix_location_runs_stop_at_gaps_scopes_and_page_limits(self):
        Path('calls.py').write_text(
            'def read_one(): pass\ndef read_two(): pass\n'
            'def run():\n    read_one()\n    read_two()\n    read_later()\n'
            '    pass\n    read_one()\n    read_two()\n'
            'read_one()\nread_two()\nread_later()\n')
        args = ['read*', 'calls.py']
        preview = self.invoke('29', '-l', '-n1', '-r7', *args)
        self.assertEqual(preview, '1 read_one\nrefs\n4-6,8,9 run\n10,11\n+1 definitions\n+1 references\n')
        self.assertEqual(self.invoke('29', '-l', '-n1', '-r7', *args, '--save', 'all.json'),
                         preview + f'Saved: {Path("all.json").absolute()}\n')
        self.assertEqual(self.invoke('29', '-la', *args),
                         '1 read_one\n2 read_two\nrefs\n4-6,8,9 run\n10-12\n')
        saved = json.loads(Path('all.json').read_text())
        self.assertEqual(saved, self.invoke('529', '-la', *args))
        self.assertEqual([r['line'] for r in saved['references']], [4, 5, 6, 8, 9, 10, 11, 12])

    def test_module_assignments_with_functions_and_lexical_references(self):
        Path('exports.py').write_text(
            "raise RuntimeError('never import this file')\n"
            "__all__: list[str] = [\n    'read',\n]\n"
            "def read():\n    __all__ = []\n    return __all__\n"
            "class Other:\n    __all__ = ['hidden']\n"
            "print(__all__)\n")
        args = ('__all__=,read', 'exports.py')
        page = self.invoke('529', *args)
        export, fn = page['definitions']
        self.assertEqual((export['name'], export['kind'], export['start'], export['end']),
                         ('__all__', 'assignment', 2, 4))
        self.assertEqual(export['source'], "__all__: list[str] = [\n    'read',\n]")
        self.assertEqual(fn['name'], 'read')
        self.assertEqual([ref['line'] for ref in page['references']], [9, 10])
        self.assertEqual(self.invoke('29', '-lr0', *args), '2-4 __all__\n5-7 read\n')
        self.assertEqual(self.invoke('529', '-c', *args), {'definitions': 2, 'references': 2})
        self.assertEqual(self.invoke('529', '-e', 'read', '__all__=', 'exports.py')['definitions'][0]['matches'],
                         [dict(line=3, text="    'read',")])
        self.assertEqual(self.invoke('529', '-r0', '__all__', 'exports.py', status=1)['missing'], ['__all__'])

    def test_assignment_diffs_and_ambiguous_targets(self):
        Path('old.py').write_text('LIMIT = 20\nleft, right = 1, 2\nno_value: int\n')
        Path('new.py').write_text('LIMIT = 25\n')
        diff = self.invoke('529', '-d', 'LIMIT=', 'old.py', 'new.py')
        self.assertEqual(diff['hunks'][0]['added'], ['LIMIT = 25'])
        self.assertEqual(self.invoke('529', '-p1', 'LIMIT=', 'old.py', 'new.py')['more_definitions'], 1)
        miss = self.invoke('529', 'left=,no_value=', 'old.py', status=1)
        self.assertEqual(miss['missing'], ['left=', 'no_value='])
        for bad in ('=', 'A.b=', 'A*=', 'A=='):
            self.invoke('29', bad, 'old.py', status=2)

    def test_skip_overloads_before_paging_and_comparing_python_bodies(self):
        api = ('class Group:\n'
               '    @overload\n    def add(self, name: str): ...\n'
               '    @t.overload  # numeric\n    def add(self, name: int): ...\n'
               '    def add(self, name): return str(name)\n'
               '    @overload_extra\n    def other(self): return 1\n'
               'Group().add(1)\n')
        Path('api.py').write_text(api)
        self.assertEqual(self.invoke('529', '-cr0', 'Group.add', 'api.py'), {'definitions': 3})
        page = self.invoke('529', '-ip1', 'Group.add,other', 'api.py', '--save', 'api.json')
        self.assertEqual([d['start'] for d in page['definitions']], [6, 7])
        self.assertEqual([r['text'] for r in page['references']], ['Group().add(1)'])
        self.assertEqual(len(json.loads(Path('api.json').read_text())['definitions']), 2)
        self.assertIn('6 Group.add', self.invoke('29', '--no-overloads', '-lr0', 'Group.add', 'api.py'))
        Path('new.py').write_text(api.replace('return str(name)', 'return name'))
        diff = self.invoke('29', '-id', 'Group.add', 'api.py', 'new.py')
        self.assertIn('return str(name)', diff)
        self.assertIn('return name', diff)

    def test_prefix_per_name_samples_across_files_and_saves_all(self):
        Path('a.py').write_text(
            'def read_one(): pass\n'
            'def read_two(): pass\n'
            'def read_more(): return read_one()\n')
        Path('b.py').write_text(
            'def read_last(): pass\n'
            'def run_case(): pass\n'
            'def run_more(): pass\n'
            'read_one()\n')
        files = ['a.py', 'b.py']
        names = 'read*,read_two,run*'
        page = self.invoke('529', '-p1', names, *files, '--save', 'all.json')
        self.assertEqual([d['name'] for d in page['definitions']], ['read_one', 'read_two', 'run_case'])
        self.assertEqual(page['more_definitions'], 3)
        self.assertEqual([r['text'] for r in page['references']], ['read_one()'])
        self.assertEqual(len(json.loads(Path('all.json').read_text())['definitions']), 6)
        self.assertEqual(self.invoke('529', '-cp1', names, *files), {'definitions': 6, 'references': 1})
        capped = self.invoke('529', '-n2', '--per-name=1', names + ',absent*', *files, status=1)
        self.assertEqual([d['name'] for d in capped['definitions']], ['read_one', 'read_two'])
        self.assertEqual(capped['missing'], ['absent*'])
        self.assertEqual(capped['more_definitions'], 4)
        self.assertEqual(capped['omitted_names'], ['run*'])
        self.assertNotIn('omitted_names', page)
        query = 'read*,read_one,run_case,run*'
        one = self.invoke('529', '-n1', query, *files, '--save', 'all.json')
        self.assertEqual(one['omitted_names'], ['run_case', 'run*'])
        self.assertNotIn('omitted_names', json.loads(Path('all.json').read_text()))
        self.assertTrue(self.invoke('29', '-n1', query, *files).endswith('omitted: run_case,run*\n'))
        grep = self.invoke('529', '-p1', '-e', 'pass', 'read*,run*', *files)
        self.assertEqual([d['name'] for d in grep['definitions']], ['read_one', 'run_case'])
        for flag in ('-p0', '-p-1'):
            with self.assertRaises(SystemExit) as error:
                self.invoke('29', flag, names, *files)
            self.assertEqual(error.exception.code, 2)
        self.invoke('29', '-dp1', 'read_one', *files, status=2)

    def test_all_references_language_boundaries_and_fast_cli(self):
        Path('use.py').write_text('pattern = r"read$"\n' + 'read()\n' * 11)
        args = ['read', 'app.py', 'use.py']
        self.assertEqual(self.invoke('529', *args)['more_references'], 5)
        rows = self.invoke('529', '-a', *args)['references']
        self.assertEqual(len(rows), 13)
        self.assertEqual(rows[1]['text'], 'pattern = r"read$"')
        cli = ROOT / 'cops.py'
        for number, words in [('27', args), ('527', args), ('28', ['app.py']), ('528', ['app.py']),
                              ('29', args), ('529', args + ['-a']), ('29', ['-a'] + args),
                              ('29', ['-sC2'] + args), ('529', ['-C2', '-r1'] + args),
                              ('528', ['app.py', '-m', 're', '-s1', '-n2']),
                              ('29', ['-r0', 'read', '-n1', 'app.py', 'use.py']),
                              ('529', ['read', '-r', '1', 'app.py', 'use.py', '-n2'])]:
            expected = self.invoke(number, *words)
            for entry in (cli, ROOT / 'build/cops'):
                if not entry.exists():
                    continue
                text = subprocess.check_output([entry, number, *words], text=True)
                got = json.loads(text) if int(number) > 500 else text
                self.assertEqual(got, expected)

    def test_source_option_errors_match_full_cli(self):
        for words in (['29', '-a', '-r0', 'read', 'app.py'], ['28', '-n0', 'app.py'],
                      ['28', '-n0', '-n1', 'app.py'],
                      ['29', 'read', 'app.py', '-a', 'test_app.py'], ['28', 'app.py', '--hidden', 'test_app.py']):
            err = io.StringIO()
            with redirect_stderr(err), self.assertRaises(SystemExit) as failure:
                cops.main(words)
            self.assertEqual(failure.exception.code, 2)
            for entry in (ROOT / 'cops.py', ROOT / 'build/cops'):
                if not entry.exists():
                    continue
                p = subprocess.run([entry, *words], text=True, capture_output=True)
                self.assertEqual((p.returncode, p.stdout), (2, ''), words)
                self.assertEqual(p.stderr.rsplit('error: ', 1)[-1], err.getvalue().rsplit('error: ', 1)[-1])

    def test_directory_search_timeout(self):
        with patch.object(subprocess, 'run', side_effect=subprocess.TimeoutExpired('rg', 30)):
            self.assertEqual(self.invoke('29', 'read', status=124), '')

    @unittest.skipUnless((ROOT / 'build/cops').is_file(), 'requires the compiled launcher')
    def test_installed_python_definition_links(self):
        subprocess.run([ROOT / 'cops.py', 'link', 'bin', '--native'], check=True, capture_output=True)
        for number in ('27', '527'):
            link = Path('bin') / number
            self.assertTrue(link.samefile(ROOT / 'build/cops'))
            for args in [('Client.read', 'app.py'), ('missing,caller', 'app.py'),
                         ('read', '--', 'app.py'), ('caller', 'app.py', '--save', 'saved.json')]:
                expected = subprocess.run([ROOT / 'cops.py', number, *args], capture_output=True)
                actual = subprocess.run([link, *args], capture_output=True)
                self.assertEqual((actual.returncode, actual.stdout, actual.stderr),
                                 (expected.returncode, expected.stdout, expected.stderr))
        self.assertEqual(json.loads(Path('saved.json').read_text())['definitions'][0]['name'], 'caller')

    @unittest.skipUnless((ROOT / 'build/grammars').is_dir(), 'make parsers for JavaScript')
    def test_dollar_is_a_javascript_identifier_character(self):
        Path('use.js').write_text('function read() {}\n$read()\nread$()\nread()\n')
        self.assertEqual([r['line'] for r in self.invoke('529', 'read', 'use.js')['references']], [4])

    def test_single_reference_search_matches_unicode_word_boundaries(self):
        import re
        for dollar in (False, True):
            edge = r'[\w$]' if dollar else r'\w'
            for term in ('read', 'µ', '$', '$_a', 'a$a', '读', '_2'):
                expected = re.compile(f'(?<!{edge}){re.escape(term)}(?!{edge})')
                search = cops_source.reference_search({term}, dollar)
                for left in ('', '_', 'ü', '²', ' ', '$', term):
                    for right in ('', '7', '$', '读', '\u030a', '_', '() ' + term):
                        line = left + term + right
                        self.assertEqual(bool(search(line)), bool(expected.search(line)), (dollar, term, line))

    def test_nested_definitions_in_python_statement_suites(self):
        Path('nested.py').write_text(
            'def run(value):\n'
            '    try:\n'
            '        match value:\n'
            '            case True:\n'
            '                def yes(): pass\n'
            '    except ValueError:\n'
            '        def fail(): pass\n'
            '    else:\n'
            '        def ok(): pass\n'
            '    finally:\n'
            '        def done(): pass\n')
        items = self.invoke('528', 'nested.py')['symbols']
        self.assertEqual([row['name'] for row in items], ['run', 'run.yes', 'run.fail', 'run.ok', 'run.done'])

    def test_limits_preserve_full_saved_result_and_guard_inputs(self):
        Path('other.py').write_text('def read(): pass\nread()\n')
        args = ['read', 'app.py', 'other.py', '-n1', '-r1']
        result = self.invoke('529', *args, '--save', 'result')
        self.assertEqual((result['more_definitions'], result['more_references']), (1, 1))
        saved = json.loads(Path('result').read_text())
        self.assertEqual((len(saved['definitions']), len(saved['references'])), (2, 2))
        Path('alias').symlink_to('other.py')
        self.invoke('29', *args, '--save', 'alias', status=2)
        self.assertTrue(Path('alias').is_symlink())
        self.assertEqual(Path('other.py').read_text(), 'def read(): pass\nread()\n')

    @unittest.skipUnless(shutil.which('rg'), 'requires ripgrep')
    def test_discovery_ignores_hidden_and_excluded_files_and_reads_live_edits(self):
        Path('.ignore').write_text('excluded.py\n')
        for name in ['excluded.py', '.hidden.py', 'sp ace.py']:
            Path(name).write_text('def read(): pass\n')
        found = self.invoke('529', 'read')
        self.assertEqual({Path(d['path']).name for d in found['definitions']}, {'app.py', 'sp ace.py'})
        filtered = self.invoke('529', '--hidden', '-g!test*', '-g!sp*', 'read', '.')
        self.assertEqual({Path(d['path']).name for d in filtered['definitions']}, {'app.py', '.hidden.py'})
        cli = ROOT / 'cops.py'
        self.assertEqual(json.loads(subprocess.check_output(
            [cli, '529', '--hidden', '-g!test*', '-g!sp*', 'read', '.'])), filtered)
        self.assertEqual(subprocess.check_output([cli, '29', 'read', '-g', '*.py'], text=True),
                         self.invoke('29', 'read', '-g', '*.py'))
        Path('sp ace.py').write_text('def renamed(): pass\n')
        renamed = self.invoke('529', 'renamed', '.')
        self.assertEqual(renamed['definitions'][0]['source'], 'def renamed(): pass')
        self.assertEqual(self.invoke('529', 'nomatch', '.', status=1)['missing'], ['nomatch'])
        self.invoke('29', 'read', '.', '--save', 'sp ace.py', status=2)
        self.assertIn('renamed', Path('sp ace.py').read_text())

    def test_repeated_source_errors_leave_room_for_other_failures(self):
        paths = [f'part-{n}.c' for n in range(6)]
        for path in paths:
            Path(path).write_text('int read(void) { return 1; }\n')
        Path('bad.py').write_text('def read(\n')
        args = ['529', '-r0', 'read', *paths, 'bad.py', 'app.py', '--save', 'all.json']
        out, err = io.StringIO(), io.StringIO()
        with patch('cops_index.location', return_value=None), \
                patch('cops_trees.tree_parser', side_effect=ValueError('c parser unavailable')), \
                redirect_stdout(out), redirect_stderr(err):
            self.assertEqual(cops.main(args), 2)
        data = json.loads(out.getvalue())
        self.assertTrue(data['partial'])
        self.assertEqual(data['definitions'][0]['name'], 'Client.read')
        self.assertEqual(data['errors'][:-1], [f'{path}: c parser unavailable' for path in paths])
        self.assertIn('bad.py', data['errors'][-1])
        self.assertEqual(json.loads(Path('all.json').read_text())['errors'], data['errors'])
        self.assertEqual(err.getvalue().count('c parser unavailable'), 1)
        self.assertIn('part-0.c, part-1.c (+4 files)', err.getvalue())
        self.assertIn('bad.py', err.getvalue())

    def test_parse_errors_do_not_hide_valid_files_or_raise_tracebacks(self):
        Path('bad.py').write_text('def broken(\n')
        Path('data.py').write_bytes(b'# coding: latin-1\nclass Caf\xe9: pass\n')
        result = self.invoke('528', 'bad.py', 'data.py', status=2)
        self.assertTrue(result['partial'])
        self.assertIn('bad.py', result['errors'][0])
        self.assertEqual(result['symbols'][0]['name'], 'Café')
        self.assertEqual(self.invoke('28', 'missing.py', status=2), '')
        Path('unknown.zz').touch()
        self.assertEqual(self.invoke('28', 'unknown.zz', status=2), '')
        with patch.object(cops_source, 'MAX_BYTES', 8):
            self.assertTrue(self.invoke('528', 'app.py', status=2)['partial'])

    @unittest.skipUnless((ROOT / 'build/grammars').is_dir(), 'make parsers for non-Python syntax trees')
    def test_large_grammar_is_temporary_and_shared_by_typescript_and_tsx(self):
        local = ROOT / 'build/grammars'
        if not (local / 'tree_sitter_typescript/_binding.abi3.so.zst').is_file():
            self.skipTest('make parsers to test the compressed installation')
        self.assertFalse((local / 'tree_sitter_typescript/_binding.abi3.so').exists())
        scratch = Path('scratch').absolute()
        scratch.mkdir()
        Path('a.ts').write_text('export function pick() { return 2; }\n')
        Path('b.tsx').write_text('export function View() { return <span/>; }\n')
        import os
        run = subprocess.run([ROOT / 'cops.py', '528', 'a.ts', 'b.tsx'], capture_output=True,
                             env=dict(os.environ, TMPDIR=str(scratch)))
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual([v['name'] for v in json.loads(run.stdout)['symbols']], ['pick', 'View'])
        self.assertEqual(list(scratch.iterdir()), [])

    def test_damaged_grammar_raises_import_error_and_cleans_up(self):
        import cops_trees
        import os
        try:
            from compression import zstd
        except ImportError:
            self.skipTest('requires the Python 3.14 zstd library')
        scratch = Path('scratch').absolute()
        scratch.mkdir()
        packed = Path('build/grammars/tree_sitter_typescript/_binding.abi3.so.zst')
        packed.parent.mkdir(parents=True)
        for data in (b'broken', zstd.compress(b'example')[:-3], zstd.compress(b'x' * 131072) + b'trailing'):
            packed.write_bytes(data)
            handles = Path('/proc/self/fd')
            before = len(os.listdir(handles)) if handles.is_dir() else None
            with patch.object(cops_trees, '__file__', str(Path('src/cops_trees.py').absolute())), \
                    patch.object(tempfile, 'tempdir', str(scratch)):
                with self.assertRaises(ImportError):
                    cops_trees.tree_binding.__wrapped__('tree_sitter_typescript')
            if before is not None:
                self.assertEqual(len(os.listdir(handles)), before)
            self.assertEqual(list(scratch.iterdir()), [])

    @unittest.skipUnless((ROOT / 'build/grammars/tree_sitter_typescript/_binding.abi3.so.zst').is_file(),
                         'make parsers to test the compressed installation')
    def test_grammar_loading_without_memory_files(self):
        import cops_trees
        import os
        scratch = Path('scratch').absolute()
        scratch.mkdir()
        with patch.object(os, 'memfd_create', create=True, side_effect=OSError('unavailable')), \
                patch.object(tempfile, 'tempdir', str(scratch)):
            module = cops_trees.tree_binding.__wrapped__('tree_sitter_typescript')
            self.assertTrue(module.language_typescript())
            self.assertEqual(Path(module.__file__).parent, scratch)
        self.assertEqual(list(scratch.iterdir()), [])

    @unittest.skipUnless((ROOT / 'build/grammars').is_dir(), 'make parsers for non-Python syntax trees')
    def test_sparse_outline_checks_each_grammar_and_keeps_diagnostics(self):
        import os
        import cops_trees
        files = ['first.ts', 'other.ts', 'last.ts', 'lib.js', 'unrelated.js']
        for i, path in enumerate(files):
            Path(path).write_text(f'export function unrelated{i}() {{}}\n')
        Path('last.ts').write_text('export class Client { Read() {} }\n')
        with patch.dict(os.environ, XDG_RUNTIME_DIR=str(Path.cwd()), COPS_SOURCE_CACHE='1'):
            with patch.object(cops_trees, 'tree_symbols', wraps=cops_trees.tree_symbols) as parsed:
                page = self.invoke('528', '-m', 'absent,read', *files)
                self.assertEqual([s['name'] for s in page['symbols']], ['Client.Read'])
                self.assertEqual([c.args[0] for c in parsed.call_args_list], ['typescript', 'typescript', 'javascript'])
            binary = ROOT / 'build/cops'
            if binary.exists() and b'28' in subprocess.check_output([binary, '--native-ids']).split():
                env = dict(os.environ, PATH='')
                env.pop('PYTHONWARNINGS', None)
                env.pop('PYTHONINTMAXSTRDIGITS', None)
                output = subprocess.check_output([binary, '528', '-l', '-m', 'absent,read', *files], env=env)
                self.assertEqual([s['name'] for s in json.loads(output)['symbols']], ['Client.Read'])
            self.assertEqual(self.invoke('528', '-m', 'read', *files), page)
            self.assertEqual(self.invoke('528', '-m', 'Client.Read,absent', *files), page)
            Path('other.ts').write_text('export function Straße() {}\n')
            names = self.invoke('528', '-m', 'STRASSE', *files)
            self.assertEqual([s['name'] for s in names['symbols']], ['Straße'])
            Path('unrelated.js').write_text('// ©\nfunction other() {}\n')
            with patch.dict(os.environ, COPS_SOURCE_CACHE='0'):
                with patch.object(cops_trees, 'tree_symbols', wraps=cops_trees.tree_symbols) as parsed:
                    self.assertEqual(self.invoke('528', '-m', 'STRASSE', *files), names)
                    self.assertEqual(parsed.call_count, 3)
            Path('other.ts').write_bytes(b'// bad \xff\n')
            Path('bad.py').write_text('def broken(\n')
            result = self.invoke('528', '-m', 'absent,read', *files, 'bad.py', status=2)
            self.assertEqual(result['symbols'], page['symbols'])
            self.assertEqual([e.split(':')[0] for e in result['errors']], ['other.ts', 'bad.py'])

    @unittest.skipUnless((ROOT / 'build/grammars').is_dir(), 'make parsers for C and C++')
    def test_inline_macro_and_commented_class_do_not_switch_c_headers(self):
        code = '/* class Demo {}; */\nstatic LIB_INLINE void lock(int *p) { *p = 1; }\n'
        for path in ('lock.c', 'lock.h'):
            Path(path).write_text(code)
        c, header = self.invoke('528', 'lock.c', 'lock.h')['symbols']
        self.assertEqual(c['name'], 'lock')
        self.assertEqual(header, dict(c, path='lock.h'))

    @unittest.skipUnless((ROOT / 'build/grammars').is_dir(), 'make parsers for C and C++')
    def test_prototype_outline_excludes_function_pointers_and_keeps_definition_reads_separate(self):
        Path('api.h').write_text('int read(void), *write(int);\nint (*callback)(int);\n'
                                 'typedef int (*handler)(int);\nint (*pick(int))(int);\n'
                                 'extern int __attribute__((nothrow)) __open(void);\n'
                                 'extern int (*choose(int))(void) __THROW;\n'
                                 'extern int close(void) __THROW;\n/*\nextern int hidden(void) __THROW;\n*/\n')
        Path('api.hpp').write_text('struct File {\n int size() const;\n void (*done)();\n};\n')
        self.assertEqual(self.invoke('28', '-l', 'api.h', status=1), '')
        rows = self.invoke('528', '--prototypes', 'api.h')['symbols']
        self.assertEqual([s['name'] for s in rows], ['read', 'write', 'pick', '__open', 'choose', 'close'])
        self.assertEqual(rows[-1]['signature'], 'extern int close(void) __THROW')
        self.assertEqual(rows[1]['signature'], 'int *write(int)')
        self.assertEqual(self.invoke('28', '-pt', 'api.hpp'), 'File\n  size\n')
        self.assertEqual(self.invoke('28', '-l', 'api.h', status=1), '')
        self.assertEqual(self.invoke('529', '-r0', 'read', 'api.h', status=1)['definitions'], [])

    @unittest.skipUnless((ROOT / 'build/grammars').is_dir(), 'make parsers for C++')
    def test_cpp_declaration_names_exclude_templates_and_reference_parameters(self):
        source = ('LIB_BEGIN_NAMESPACE\nnamespace detail {\n'
                  'template <class T> struct Box;\n'
                  'template <class T>\nstruct Box<\n    T*> {\n'
                  '  T& get(\n      int i) { return rows[i]; }\n};\n}\nLIB_END_NAMESPACE\n')
        for path in ('decl.h', 'decl.hpp'):
            with self.subTest(path=path):
                Path(path).write_text(source)
                symbols = self.invoke('528', '-l', path)['symbols']
                self.assertIn('detail.Box.get', [row['name'] for row in symbols])
                self.assertFalse(any('\n' in row['name'] for row in symbols))
                row, = self.invoke('529', '-r0', 'detail.Box.get', path)['definitions']
                self.assertEqual((row['start'], row['end'], row['source']),
                                 (7, 8, '  T& get(\n      int i) { return rows[i]; }'))

    @unittest.skipUnless((ROOT / 'build/grammars').is_dir(), 'make parsers for C++')
    def test_cpp_header_with_only_out_of_class_definitions(self):
        declaration = 'LIB_INLINE void lib::Box::reset() { clear(); }'
        pointer = 'inline lib::Item* api_nonnull\nlib::Box::first() { return items; }'
        Path('ops.h').write_text('LIB_NAMESPACE_BEGIN\n' + declaration + '\n' + pointer + '\nLIB_NAMESPACE_END\n')
        row, second = self.invoke('529', '-r0', 'lib.Box.reset,lib.Box.first', 'ops.h')['definitions']
        self.assertEqual((row['start'], row['end'], row['source']), (2, 2, declaration))
        self.assertEqual((second['start'], second['end'], second['source']), (3, 4, pointer))

    @unittest.skipUnless((ROOT / 'build/grammars').is_dir(), 'make parsers for C++')
    def test_template_owner_is_searchable_outside_the_class(self):
        source = 'template<typename T>\nvoid lib::Box<T>::reset() { clear(); }'
        Path('ops.hpp').write_text(source + '\n')
        row, = self.invoke('529', '-r0', 'lib.Box.reset', 'ops.hpp')['definitions']
        self.assertEqual((row['name'], row['source']), ('lib.Box.reset', source))

    @unittest.skipUnless((ROOT / 'build/grammars').is_dir(), 'make parsers for C++')
    def test_annotated_class_keeps_method_positions_and_original_spelling(self):
        method = ('  static Node* API_NONNULL\n'
                  '  first() API_ATTRIBUTE_BOUND { return item; }\n')
        text = ('class API_EXPORT API_WARN_UNUSED Table final {\n public:\n' + method +
                '  bool empty() const API_NOEXCEPT { return !item; }\n'
                '  API_DECLARE_MEMBERS\n};\ninline int after() { return 1; }\n')
        Path('table.h').write_bytes(text.replace('\n', '\r\n').encode())
        rows = self.invoke('529', '-r0', 'Table.first,Table.empty,after', 'table.h')['definitions']
        self.assertEqual([(r['name'], r['start'], r['end']) for r in rows],
                         [('Table.first', 3, 4), ('Table.empty', 5, 5), ('after', 8, 8)])
        self.assertEqual(rows[0]['source'], method.replace('\n', '\r\n').removesuffix('\n'))
        self.assertFalse(any(r.get('incomplete') for r in rows))

    @unittest.skipUnless((ROOT / 'build/grammars').is_dir(), 'make parsers for C++')
    def test_conversion_operator_name_excludes_qualifiers_and_parameters(self):
        Path('flag.hpp').write_text('class Flag {\n operator bool()\n const { return value; }\n};\n')
        rows = self.invoke('528', '-l', 'flag.hpp')['symbols']
        self.assertEqual([r['name'] for r in rows], ['Flag', 'Flag.operator bool'])

    @unittest.skipUnless((ROOT / 'build/grammars').is_dir(), 'make parsers for non-Python syntax trees')
    def test_syntax_tree_ranges_cover_complete_bodies_and_scopes(self):
        cases = [
            ('a.c', 'pick', 'static const char *pick(void) {\n    return "}";\n}', 1, 3),
            ('a.cpp', 'Box.pick', 'struct Box {\n int pick() {\n   return 2;\n }\n};', 2, 4),
            ('inline.h', 'Box.pick', 'struct Box {\n int pick() const {\n   return 2;\n }\n};', 2, 4),
            ('types.h', 'pick', 'static int pick(int class) {\n return class;\n}', 1, 3),
            ('a.go', 'Box.Pick', 'package hello\nfunc (b *Box) Pick() int {\n  return 2\n}', 2, 4),
            ('a.rs', 'Box.pick', 'impl Box {\n pub fn pick(&self) -> i32 {\n  2\n }\n}', 2, 4),
            ('a.js', 'pick', 'export const pick = x => {\n  return x + 1;\n};', 1, 3),
            ('a.ts', 'Box.pick', 'class Box {\n async pick(x: number) {\n  return x;\n }\n}', 2, 4),
            ('a.tsx', 'Pick', 'export function Pick() {\n return <em>OK</em>;\n}', 1, 3),
            ('a.java', 'Box.pick', 'class Box {\n int pick() {\n  return 2;\n }\n}', 2, 4),
            ('a.cs', 'Box.Pick', 'class Box {\n public int Pick() {\n  return 2;\n }\n}', 2, 4),
            ('a.sh', 'pick', 'pick() {\n echo ok\n}', 1, 3),
            ('a.rb', 'Box.pick', 'class Box\n def pick(x)\n  x\n end\nend', 2, 4),
        ]
        for path, name, source, start, end in cases:
            with self.subTest(path=path):
                Path(path).write_text(source + '\n')
                row, = self.invoke('529', name, path)['definitions']
                self.assertEqual((row['start'], row['end']), (start, end))
                self.assertEqual(row['source'], '\n'.join(source.splitlines()[start-1:end]))
                self.assertIn(name, [d['name'] for d in self.invoke('528', path)['symbols']])
