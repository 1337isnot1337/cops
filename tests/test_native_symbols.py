"""Differential tests for cold, indexed and invalidated definition reads."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from cops_index import DIRECTORY, sha256

BINARY = ROOT / 'build/cops'


@unittest.skipUnless(BINARY.exists() and (ROOT / 'build/hash.so').is_file(), 'make with SHA-256 support')
class NativeSymbols(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.env = dict(os.environ, COPS_SOURCE_CACHE='1', XDG_RUNTIME_DIR=tmp.name, XDG_STATE_HOME=tmp.name)
        self.env.pop('PYTHONWARNINGS', None)
        self.env.pop('PYTHONINTMAXSTRDIGITS', None)
        self.code = (
            '# generated padding\n' * 60 +
            'class Client:\n'
            '    @classmethod\n'
            '    async def fetch(cls, n=1):\n'
            '        def inner(): return fetch_one(n)\n'
            '        return inner()\n'
            '    def caller(self): return self.fetch()\n'
            'def fetch_one(n): return fetch(n)\n'
            'def fetch(n): return n + 1\n'
            'fetch(1)\n'
            'if False:\n'
            '    def fetch(): pass\n'
            'def extra():\n'
            '    return fetch()\n'
        )
        self.main = self.directory / 'first.py'
        self.main.write_text(self.code)
        self.second = self.directory / 'second.py'
        self.second.write_text('# another file\n' * 100 + 'def example():\n    return Client.fetch()\n')
        self.third = self.directory / 'other.py'
        self.third.write_text('# other file\n' * 100 + 'def fetch(): return 3\nfetch()\n')
        (self.directory / 'bin').mkdir()
        if shutil.which('rg'):
            (self.directory / 'bin/rg').symlink_to(shutil.which('rg'))

    def command(self, words, *, reference=False, native=False):
        cli = [sys.executable, '-S', ROOT / 'src/cops_symbol.py'] if reference else [BINARY]
        env = dict(self.env)
        if reference:
            env['COPS_SOURCE_CACHE'] = '0'
        if native:
            env['PATH'] = str(self.directory / 'bin')
        p = subprocess.run([*cli, *words], cwd=self.directory, capture_output=True, timeout=20, env=env)
        return p.returncode, p.stdout, p.stderr

    def compare(self, *words, native=True):
        expected = self.command(words, reference=True)
        self.assertEqual(self.command(words), expected, words)
        self.assertEqual(self.command(words, native=native), expected, words)
        return expected

    def test_decorators_nested_and_multiple_qualified_names(self):
        for args in [('27', 'Client.fetch'), ('27', 'Client.fetch.inner,extra'),
                     ('29', '-r0', 'fetch'), ('29', 'fetch,extra', '-n2', '-r', '1'),
                     ('29', '-a', 'Client.fetch'), ('29', 'fetch.inner')]:
            self.compare(*args, 'first.py')
        self.assertEqual(self.compare('28', '-tn4', 'first.py')[1],
                         b'Client\n  fetch\n    inner\n  caller\n+ -s 4\n')
        self.assertEqual(self.compare('28', '--tree', '-m', 'inner', 'first.py')[1], b'Client.fetch.inner\n')
        self.assertEqual(self.compare('28', '-tn3', '-m', 'CALL,fetch,inner', 'first.py')[1],
                         b'Client.fetch\n  inner\nClient.caller\n+ -s 3\n')
        self.assertEqual(self.compare('528', '-mCALL,fetch', '--match=extra', '-xcaller', '--expand=extra', 'first.py'),
                         self.command(('528', '-mCALL,fetch,extra', '-xcaller,extra', 'first.py'), reference=True))

    def test_visible_class_prefix_only_on_outline_signatures(self):
        self.assertEqual(self.compare('28', '-n4', 'first.py')[1],
                         b'61-66 class Client\n62-65 async .fetch(cls, n=1)\n64 .fetch.inner()\n'
                         b'66 .caller(self)\n+ -s 4\n')
        self.assertIn(b'async Client.fetch(', self.compare('28', '-s1', 'first.py')[1])
        self.assertIn(b'Client.caller(self)', self.compare('28', '-mcaller', 'first.py')[1])
        self.assertIn(b'62-65 Client.fetch\n', self.compare('28', '-l', 'first.py')[1])
        self.assertIn(b'async Client.fetch(', self.compare('29', '-sr0', 'Client.fetch', 'first.py')[1])
        self.assertIn(b'async Client.fetch(', self.compare('528', 'first.py')[1])

    @unittest.skipUnless((ROOT / 'build/grammars').is_dir(), 'make parsers for C and C++')
    def test_header_cache_does_not_reuse_c_ranges_for_identical_bytes(self):
        source = 'int keep(void) { return 1; }\ntemplate<class T>\nint fetch(T x) { return 1; }\n'
        for path in ('lib.c', 'lib.h'):
            (self.directory / path).write_text(source)
        self.compare('28', '-l', 'lib.c')
        code, out, _ = self.compare('29', '-r0', 'fetch', 'lib.h')
        self.assertEqual(code, 0)
        self.assertEqual(out, b'2-3\ntemplate<class T>\nint fetch(T x) { return 1; }\n')
        self.compare('28', '-l', 'lib.h')
        self.compare('28', '-l', 'lib.c')
        if b'114' in subprocess.check_output([BINARY, '--native-ids']).splitlines():
            self.compare('614', '-s', 'lib.h:3')

    def test_prefix_queries_share_the_index_but_keep_exact_names_distinct(self):
        self.main.write_text(self.code + 'def fetch_next(): pass\nfetch_later()\nunfetch_later()\n')
        for flags in [('29', '-r0', 'Client.f*'), ('529', '-a', 'fetch,fetch*,missing*'),
                      ('29', '-l', 'fetch*,fetch*'), ('529', '-c', 'fetch*,fetch'),
                      ('29', '-r0', 'fetch'), ('29', '-r0', 'extra,absent*')]:
            self.compare(*flags, 'first.py')
        if shutil.which('rg'):
            self.compare('529', '-r0', 'fet*', '.')

    def test_prefix_location_runs_reset_at_file_boundaries(self):
        self.main.write_text('# padding\n' * 60 + 'def fetch_one(): pass\n' + 'fetch_one()\n' * 3)
        self.second.write_text('# padding\n' * 64 + 'fetch_two()\n' * 4 +
                               'def run():\n' + '    fetch_one()\n' * 3 + '\n    fetch_two()\n')
        args = ['fetch*', 'first.py', 'second.py']
        self.assertEqual(self.compare('29', '-la', *args)[1],
                         b'first.py\n61 fetch_one\nrefs\n62-64\nsecond.py\n65-68\n70-72,74 run\n')
        self.compare('29', '-lr5', *args)
        self.compare('529', '-la', *args)

    def test_module_assignments_share_a_separate_index_across_queries(self):
        self.main.write_text(self.code + "__all__ = [\n    'fetch',\n]\nLIMIT: int = 10\nprint(LIMIT)\n")
        self.compare('28', '-l', 'first.py')
        for args in [('529', '__all__=,fetch*,LIMIT=,absent='),
                     ('29', '-sr0', 'LIMIT=,fetch_one'),
                     ('529', '-lr0', 'LIMIT,LIMIT=,__all__='),
                     ('29', '-p1', 'fetch*,__all__=,fetch='),
                     ('529', '-c', 'LIMIT=,LIMIT=')]:
            self.compare(*args, 'first.py')
        self.compare('28', '-l', 'first.py')
        self.compare('29', '-r0', '__all__', 'first.py')
        self.main.write_text(self.main.read_text().replace('LIMIT: int = 10', 'LIMIT: int = 25'))
        status, output, _ = self.compare('29', '-r0', 'LIMIT=', 'first.py')
        self.assertEqual(status, 0)
        self.assertIn(b'LIMIT: int = 25', output)
        if shutil.which('rg'):
            self.compare('529', '-p1', 'LIMIT=,fetch*', '.')

    def test_cached_python_overloads_do_not_consume_the_implementation_limit(self):
        self.main.write_text('# cache\n' * 300 +
                             '@overload\ndef item(a: int): ...\n'
                             '@typing.overload   # alternative\ndef item(a: str): ...\n'
                             'def item(a): return a\n'
                             '@t.overload\ndef only(a): ...\n'
                             '@overloads\ndef another(): return item(3)\n')
        self.compare('28', '-l', 'first.py')
        for args in [('529', '-ir0', 'item,another'), ('29', '--no-overloads', '-p1', 'item*'),
                     ('529', '-ic', 'item,only'), ('29', '-ilr0', 'only'),
                     ('529', '-is', 'item'), ('29', '-r0', 'item')]:
            self.compare(*args, 'first.py')

    def test_large_python_implementation_can_be_read_without_restarting_python(self):
        body = 'def item(a):\n' + '    # café\n' * 700 + '    return a\n'
        self.main.write_text('@overload\ndef item(a: str): ...\n' + body)
        self.compare('28', '-l', 'first.py')
        for opts in ('-ir0', '-r0'):
            args = ['29', opts, 'item', 'first.py']
            code, out, err = self.command(args, native=True)
            self.assertEqual(code, 0, err)
            prefix, footer = out.split(b'\n[Rendered output: ')
            path = Path(os.fsdecode(footer.split(b'\nFull text: ')[1].rstrip(b'\n')))
            complete = path.read_bytes()
            self.assertEqual(complete[:int(footer.split(b'tail -c+')[1].split()[0]) - 1], prefix)
            self.assertTrue(complete.endswith(body.rstrip().encode()))
            self.assertEqual(b'@overload' in complete, opts == '-r0')
            self.assertEqual(len(out.decode()), 6000)

    def test_prefix_per_name_with_overlap_and_multiple_paths(self):
        files = ['first.py', 'second.py']
        for args in [('529', '-p1', 'fetch*,fetch_one,ex*'),
                     ('29', '-sp1', 'Client.f*,f*,ex*'),
                     ('529', '--per-name=2', '-n3', 'fetch*,ex*,missing'),
                     ('29', '-lp1', 'fetch*,fetch*,example'),
                     ('29', '-n1', 'fetch*,Client.fetch,example,ex*,absent'),
                     ('529', '-n1', 'fetch*,Client.fetch,example,ex*,absent'),
                     ('529', '-cp1', 'fetch,ex*')]:
            self.compare(*args, *files)

    def test_git_batch_passes_cold_sources_once_and_rechecks_moved_index(self):
        if b'114' not in subprocess.check_output([BINARY, '--native-ids']).splitlines():
            self.skipTest('native Git batch reader unavailable')
        (self.directory / 'bin/git').symlink_to(shutil.which('git'))
        self.env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1', GIT_OPTIONAL_LOCKS='0')
        def git(*words):
            subprocess.run(['git', *words], cwd=self.directory, env=self.env, check=True)
        git('init', '-qb', 'main')
        git('add', 'first.py', 'second.py')
        self.main.write_text(self.code.replace('n + 1', 'n + 9'))
        paths = (':first.py', ':second.py', 'first.py')
        trace = self.directory / 'trace'
        self.env['GIT_TRACE'] = str(trace)
        code, out, err = self.compare('29', '-Ga', 'fetch', *paths)
        self.assertEqual((code, err), (0, b''))
        self.assertIn(b'n + 1', out)
        self.assertIn(b'n + 9', out)
        # Reference, cold native with parser handoff, warm native without Python.
        self.assertEqual(trace.read_text().count('built-in: git cat-file '), 3)
        self.compare('529', '-Gr0', 'Client.fe*,extra', *paths)
        self.compare('528', '-Glmfetch', *paths)
        self.compare('27', '-G', 'Client.fetch', *paths)
        code, out, err = self.compare('28', '-Gx', '@classmethod', ':first.py', native=False)
        self.assertEqual((code, err), (0, b''))
        self.assertIn(b'    @classmethod\n    async def fetch(cls, n=1):', out)
        self.assertIn(b'66 .caller(self)\n', out)
        git('add', 'first.py')
        code, out, err = self.compare('527', '--git', 'fetch', ':first.py')
        self.assertEqual((code, err), (0, b''))
        self.assertNotIn(b'n + 1', out)
        self.assertIn(b'n + 9', out)

    def test_multiple_files_headings_and_reference_limits(self):
        files = ('./first.py', 'second.py', 'other.py')
        self.compare('27', 'fetch', *files)
        self.compare('29', '-a', 'fetch', *files)
        self.compare('29', '-n1', 'fetch', *files)
        self.compare('29', '-r1', 'fetch', *files[::-1])
        self.compare('29', 'Client.fetch', *files)
        self.compare('29', 'fetch,missing,missing', *files)
        self.compare('27', 'no_definition', *files)
        self.compare('27', 'fetch,missing', *files, native=False)

    def test_short_files_do_not_force_mixed_queries_to_reparse(self):
        self.second.write_text('def test_call(): return Client.fetch()\n')
        self.compare('29', '-la', 'fetch', 'first.py', 'second.py')
        self.compare('28', '-l', 'second.py')

    def test_digest_prefix_collision_keeps_both_declarations(self):
        prefix = sha256(self.main.read_bytes()).digest()[0]
        for number in range(10000):
            code = f'def other_{number}(): pass\n'.encode()
            key = sha256(code).digest()
            if key[0] == prefix and key[1] != prefix:
                break
        else:
            self.fail('no collision fixture')
        self.second.write_bytes(code)
        self.compare('28', 'first.py', 'second.py')
        self.compare('29', '-r0', 'Client.fetch', 'first.py', 'second.py')

    @unittest.skipUnless(shutil.which('rg'), 'ripgrep required')
    def test_short_pages_from_long_discovery_do_not_hide_later_matches(self):
        lib = self.directory / 'lib'
        lib.mkdir()
        for i in range(530):
            (lib / f'module_{i:03}.py').write_text(f'def call_{i}(): pass\n')
        code, text, _ = self.compare('28', '-n4', 'lib')
        self.assertEqual(code, 0)
        self.assertIn(b'+ -s 4', text)
        self.compare('28', '-l', '-s10', '-n3', 'lib')
        code, text, _ = self.compare('28', '-l', '-m', 'call_529', 'lib')
        self.assertEqual(code, 0)
        self.assertIn(b'call_529', text)
        self.compare('528', '-m', 'call_529', 'lib')

    @unittest.skipUnless((ROOT / 'build/grammars').is_dir(), 'make parsers for non-Python sources')
    def test_repeated_tree_reads_and_same_line_declarations(self):
        for path, text in (
            ('a.c', 'int fetch(void) { return 2; }\nint main(void) { return fetch(); }'),
            ('a.cpp', 'struct Client { int fetch(){return 1;} void close(){} };'),
            ('a.ts', 'class Client { fetch() {} }\nfetch$(); $fetch(); fetch();'),
            ('a.tsx', 'function fetch() { return <div/>; }\nfetch();'),
            ('a.go', 'package main\nfunc fetch() int { return 1 }\n'),
            ('a.rs', 'struct State;\nimpl State { fn fetch() {} }'),
            ('a.java', 'class Client { void fetch() {} }\n'),
            ('a.js', 'function fetch(){}\nfetch$(); $fetch(); fetch();'),
            ('a.cs', 'public class Client { public void fetch(){} }'),
            ('a.sh', 'fetch() { return 0; }\nfetch\n'),
            ('a.rb', 'def fetch\n  1\nend\nfetch\n'),
        ):
            with self.subTest(path=path):
                (self.directory / path).write_text(text)
                self.assertEqual(self.compare('29', '-a', 'fetch', path)[0], 0)
                self.compare('28', '-l', path)
                self.compare('29', '-la', 'fetch', path)
                self.compare('28', path)
                self.compare('29', '-sa', 'fetch', path)
                self.compare('528', path)
                self.compare('529', '-a', 'fetch', path)

    def test_json_fields_and_order_match_direct_parser(self):
        files = ('./first.py', 'second.py', 'other.py')
        for cmd in [
            ['527', 'Client.fetch,missing,extra'],
            ['528', '-l', '-s3', '-n2'],
            ['528', '-n3'],
            ['528', '-m', 'missing'],
            ['529', '-n1', '-r2', 'fetch,missing,absent'],
            ['529', '-la', 'fetch,Client.fetch'],
            ['529', '-sa', 'Client.fetch'],
            ['529', '-r0', 'fetch'],
            ['529', 'absent'],
        ]:
            with self.subTest(cmd=cmd):
                self.compare(*cmd, *files)

    @unittest.skipUnless((ROOT / 'build/grammars').is_dir(), 'make parsers for non-Python sources')
    def test_javascript_dollar_identifiers_are_not_split(self):
        (self.directory / 'lib.js').write_text(
            'function $send(x) { return x; }\nconst item$ = () => 1;\n$send(item$());\nx$send();\n')
        self.compare('28', 'lib.js')
        self.compare('529', '-a', '$send,item$', 'lib.js')
        self.compare('529', '-a', '$sen*,item*', 'lib.js')
        self.compare('29', '-la', '$send', 'lib.js')
        self.compare('29', '-la', 'send', 'lib.js')

    def test_large_files_keep_late_declarations_and_early_locations(self):
        self.main.write_text(''.join(f'def long_method_name_{i}(name="private"): return name\n'
                                     for i in range(360)))
        self.compare('528', '-s340', '-n10', 'first.py', native=False)
        self.compare('29', '-s', 'long_method_name_357', 'first.py', native=False)
        self.compare('29', '-r0', 'long_method_name_35*', 'first.py', native=False)
        self.compare('28', '-l', '-n4', 'first.py', native=False)

    def test_json_escaped_signatures_and_large_definitions_and_refs(self):
        path = 'quoted "path" 🌲.py'
        code = ("def show(s='λ\\n'):\n" + '    print("🌲", s)\n' * 700 +
                'class Root:\n    def call(self):\n' + '        show("\\n", 1)  # 🌲\t\n' * 700)
        (self.directory / path).write_text(code)
        self.compare('527', 'show', path)
        self.compare('528', path)
        _, payload, _ = self.compare('529', '-a', 'show', path)
        self.assertGreater(len(payload), 60000)
        self.compare('529', '-la', 'show', path)
        self.compare('529', '-sa', 'show', path)

    def test_repeated_named_callers_reset_across_files_and_scope_changes(self):
        code = 'def outer():\n    fetch(1)\n    fetch(2)\n    fetch(3)\n'
        self.main.write_text('def fetch(x): pass\n' + code)
        self.second.write_text(code + 'fetch(4)\n')
        args = ['fetch', 'first.py', 'second.py']
        _, out, _ = self.compare('29', '-sa', *args)
        self.assertEqual(out, b'first.py\n1 fetch(x)\nrefs\n3 outer: fetch(1)\n 4: fetch(2)\n 5: fetch(3)\n'
                              b'second.py\n2 outer: fetch(1)\n 3: fetch(2)\n 4: fetch(3)\n5: fetch(4)\n')
        self.compare('29', '-r4', *args)
        self.compare('529', '-sa', *args)

    def test_reference_scopes_after_nested_definitions_and_hidden_matches(self):
        self.main.write_text('''def target():
    def nested():
        target()
    return target()
def outer():
    def inner():
        return target()
    return target()
target()
class Another:
    def target(self): return target()
    def method(self): return target()
''')
        _, out, _ = self.compare('29', '-la', 'target', 'first.py')
        self.assertEqual(out.split(b'refs\n')[1], b'7 outer.inner\n8 outer\n9\n12 Another.method\n')
        _, out, _ = self.compare('29', '-l', '-r1', '-n1', 'target', 'first.py')
        self.assertTrue(out.endswith(b'+1 definitions\n+3 references\n'), out)
        self.compare('529', '-la', 'target', 'first.py')
        self.assertEqual(self.compare('29', '-c', 'target', 'first.py')[1], b'2 definitions, 4 references\n')

    def test_counts_are_independent_of_display_limits(self):
        for args in [('28', '-c', '-n1'), ('528', '--count', '-s2', '-m', 'FETCH'),
                     ('28', '-c', '-mabsent'), ('29', '-c', 'fetch,missing'),
                     ('529', '--count', '-r1', 'Client.fetch'), ('29', '-c', 'fetch', '-r0'),
                     ('529', '-c', 'absent'), ('29', '-c', '-n1', 'fetch')]:
            self.compare(*args, 'first.py', 'other.py')

    def test_location_modes_and_pagination(self):
        files = ('first.py', './second.py', 'other.py')
        self.compare('28', '-l', *files)
        self.compare('28', '-l', '-m', 'FETCH', '-s1', '-n2', *files)
        self.compare('28', '-l', '-m', 'missing', *files)
        self.compare('29', '-la', 'fetch', *files)
        self.compare('29', '-l', '-n1', '-r3', 'Client.fetch', *files)
        self.compare('29', '-s', 'fetch', *files)
        self.compare('28', '-m', 'FETCH', '-s1', '-n2', *files)

    def test_long_and_combined_flags_reuse_the_same_index(self):
        for words in [
                ('28', '--locations', '--match=fetch', '--skip', '1', '--limit=2', 'first.py', 'other.py'),
                ('528', '-lmFETCH', '-n1', 'first.py', 'other.py'),
                ('outline', '--json', '-cmfetch', 'first.py'),
                ('outline', '--json', '-cmfetch,call,inner', 'first.py'),
                ('29', '-lr0', 'fetch', 'first.py'),
                ('529', '-sr2', 'fetch', 'first.py', 'second.py'),
                ('focus', '--all-refs', '--count', 'fetch', 'first.py', 'other.py'),
                ('29', '--signatures', '--refs=0', '--limit', '1', 'fetch', 'other.py'),
                ('symbol', '--json', 'fetch', 'first.py'),
                ('--json', 'outline', '--match', 'fetch', 'first.py'),
        ]:
            with self.subTest(words=words):
                self.assertEqual(self.compare(*words)[0], 0)

    def test_header_coordinates_reuse_the_current_file_without_storing_defaults(self):
        code = self.code.replace('n=1', "n='PRIVATE_DEFAULT'")
        self.main.write_text(code)
        self.compare('28', '-l', 'first.py')
        old = self.compare('28', 'first.py')
        self.assertIn(b"class Client\n62-65 async .fetch(cls, n='PRIVATE_DEFAULT')", old[1])
        self.compare('29', '--signatures', 'Client.fetch', 'first.py')
        slot = self.directory / DIRECTORY / sha256(self.main.read_bytes()).hexdigest()[:2]
        self.assertNotIn(b'PRIVATE_DEFAULT', slot.read_bytes())
        st = self.main.stat()
        self.main.write_text(code.replace('PRIVATE_DEFAULT', 'UPDATED_DEFAULT'))
        os.utime(self.main, ns=(st.st_atime_ns, st.st_mtime_ns))
        new = self.compare('28', 'first.py')
        self.assertIn(b'UPDATED_DEFAULT', new[1])
        self.assertNotEqual(old, new)

    def test_multiline_headers_reconstruct_parser_output_from_current_bytes(self):
        self.main.write_text('def run(\n    value: str = "☀MARKER",\n    *,\n    n: int = 42,\n):\n'
                             '    return value\n' + self.code)
        _, result, _ = self.compare('28', 'first.py')
        self.assertIn("run(value: str='☀MARKER', *, n: int=42)".encode(), result)
        self.compare('528', 'first.py')
        self.compare('28', '-m', 'fetch', 'first.py')
        self.compare('29', '-s', 'run', 'first.py')
        self.compare('529', '-s', 'run', 'first.py')
        self.compare('29', '-l', 'run', 'first.py')
        slot = self.directory / DIRECTORY / sha256(self.main.read_bytes()).hexdigest()[:2]
        self.assertNotIn(b'MARKER', slot.read_bytes())
        self.main.write_text(self.main.read_text().replace('MARKER', 'SECOND'))
        self.assertIn(b'SECOND', self.compare('28', 'first.py')[1])

    def test_unrepresentable_headers_still_use_the_parser(self):
        self.main.write_text("def number(n=0xFE): pass\n" + self.code)
        _, result, _ = self.compare('28', 'first.py', native=False)
        self.assertIn(b"number(n=254)", result)
        self.compare('29', '-l', 'number', 'first.py')

    def test_edit_preserves_timestamp_but_invalidates_locations(self):
        words = ('29', 'fetch', 'first.py')
        old = self.compare(*words)
        st = self.main.stat()
        self.main.write_text(self.code.replace('n + 1', 'n + 2'))
        os.utime(self.main, ns=(st.st_atime_ns, st.st_mtime_ns))
        new = self.compare(*words)
        self.assertNotEqual(old, new)
        key = sha256(self.main.read_bytes()).hexdigest()[:2]
        slot = self.directory / DIRECTORY / key
        slot.write_bytes(slot.read_bytes()[:-1])
        self.assertEqual(self.compare(*words), new)
        self.main.write_text(self.code + 'def broken(:\n')
        self.assertEqual(self.compare(*words, native=False)[0], 2)

    @unittest.skipUnless(shutil.which('rg'), 'ripgrep required')
    def test_directory_scan_preserves_globs_order_and_single_result_heading(self):
        (self.directory / '.hidden.py').write_text('# hidden\n' * 150 + 'def fetch(): return 4\n')
        (self.directory / '.ignore').write_text('other.py\n')
        self.compare('29', 'Client.fetch', '-g', 'first.py')
        self.compare('29', '-a', 'fetch')
        self.compare('29', 'fetch', '--hidden', '.')
        self.compare('29', 'fetch,example', '-g*.py', '-g!other.py', '.')
        self.compare('29', 'no_such_symbol')
        self.compare('529', 'no_such_symbol')
        self.compare('529', 'fetch,missing', '-g', '*.py')
        self.compare('528', '-n1', '-s1', '.')
        self.compare('29', 'fetch,missing,also_missing', 'second.py')
        self.compare('28', '-l', '-g', 'first.py')
        self.compare('28', '-l', '--hidden', '.')
        self.compare('28', '-l', '-mfetch', '-s1', '-n3')
        self.compare('28', '-l', '-g', 'absent.py')

    @unittest.skipUnless(shutil.which('rg'), 'ripgrep required')
    def test_one_discovery_on_cold_mixed_and_invalidated_reads(self):
        rg = self.directory / 'bin/rg'
        real = rg.resolve()
        rg.unlink()
        rg.write_text(f'#!/bin/sh\necho run >> invocations\nexec "{real}" "$@"\n')
        rg.chmod(0o700)
        self.env['PATH'] = str(rg.parent) + os.pathsep + self.env['PATH']
        for i in range(4):
            if i == 2:
                self.main.write_text(self.code.replace('n + 1', 'n + 9'))
            if i == 3:
                (self.directory / 'tiny.py').write_text('fetch()\n')
            result = self.command(('29', '-a', 'fetch'))
            self.assertEqual(result[0], 0, result)
            self.assertEqual((self.directory / 'invocations').read_text().splitlines(), ['run'] * (i + 1))
        self.assertIn(b'tiny.py', result[1])

    def test_bom_crlf_and_mixed_newlines_on_native_hits(self):
        for data in (self.code.replace('\n', '\r\n').encode(),
                     b'\xef\xbb\xbf' + self.code.encode(),
                     b'\xef\xbb\xbf' + self.code.replace('()\n', '()\r\n').encode()):
            self.main.write_bytes(data)
            for args in [('27', 'fetch'), ('529', '-a', 'fetch'), ('28', '-m', 'fetch')]:
                self.compare(*args, 'first.py')
            if b'114' in subprocess.check_output([BINARY, '--native-ids']).splitlines():
                self.compare('614', '-s', 'first.py:65')
        # Compact entries refer to names by byte offsets in the unmodified input.
        self.main.write_bytes(b'\xef\xbb\xbf' + ''.join(
            f'def numbered_{i}(): return {i}\r\n' for i in range(2700)).encode())
        self.compare('28', '-c', 'first.py')
        self.compare('27', 'numbered_2699', 'first.py')

    def test_long_multiline_signature_reuses_source_slices(self):
        params = ''.join(f'    field_{i}="item{i}",\n' for i in range(34))
        self.main.write_text(f'def pack(\n{params}):\n    return field_33\n')
        code, out, err = self.compare('28', 'first.py')
        self.assertEqual((code, err), (0, b''))
        self.assertIn(b"field_33='item33')", out)
        self.compare('529', '-s', 'pack', 'first.py')

    def test_nonstandard_encodings_qualified_boundaries_and_long_previews(self):
        for content in (self.code.replace('\n', '\r\n').encode(),
                        b'# coding: latin-1\n' + self.code.encode() + b'name = "caf\xe9"\n',
                        self.code.encode() + 'réfetch()\n'.encode(),
                        self.code.encode() + b'def fetch():\n    return "' + b'x'*5000 + b'"\n'):
            self.main.write_bytes(content)
            self.compare('27', 'fetch', 'first.py', native=False)
            self.compare('29', 'fetch', 'first.py', native=False)

    def test_in_flight_lookup_survives_an_atomic_rebuild(self):
        build = self.directory / 'build'
        build.mkdir()
        for name in ('cops', 'new'):
            shutil.copy2(BINARY, build / name)
        (self.directory / 'cops_symbol.py').symlink_to(ROOT / 'src/cops_symbol.py')
        old = (build / 'cops').stat()
        rg = self.directory / 'bin/rg'
        rg.unlink(missing_ok=True)
        rg.write_text('#!/bin/sh\n/bin/mv -f build/new build/cops || exit 2\nprintf "first.py\\0"\n')
        rg.chmod(0o700)
        self.env['PATH'] = str(rg.parent) + os.pathsep + self.env['PATH']
        p = subprocess.run([build / 'cops', '28', '.'], cwd=self.directory, capture_output=True,
                           env=self.env, timeout=20)
        self.assertNotEqual(old.st_ino, (build / 'cops').stat().st_ino)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn(b'class Client\n62-65 async .fetch(', p.stdout)
