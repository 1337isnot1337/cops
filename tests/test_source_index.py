"""A reusable location is valid only for the exact input bytes and a private cache."""
import ast
from contextlib import chdir
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
import cops_index
import cops_source
import cops_symbol


class SourceIndexTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(chdir(tmp.name))
        self.enterContext(patch.dict(os.environ, XDG_RUNTIME_DIR=tmp.name, COPS_SOURCE_CACHE='1'))
        self.enterContext(patch.object(sys, 'warnoptions', []))
        self.path = Path('code.py')
        self.data = (b'# placeholder\n' * 100 + b'class Client:\n'
                     b'    @classmethod\n    def fetch(cls, default="VALUE_MARKER"):\n'
                     b'        return "BODY_MARKER"\n')
        self.path.write_bytes(self.data)

    def test_indexed_test_spans_reuse_functions_but_not_classes(self):
        import cops_brief

        def spans(data, *names):
            body = data.decode()
            return cops_brief.indexed_test_spans(data, body, cops_brief.source_lines(body), set(names))

        data = self.data + b'def test_next(): pass\n#' + b'x' * 65536
        self.assertEqual(spans(data, 'test_next'), [(105, 105, 'test_next')])
        with patch.object(cops_brief, 'python_definitions', side_effect=AssertionError('unexpected reparse')):
            self.assertEqual(spans(data, 'Client', 'Client.fetch'), [(102, 104, 'Client.fetch')])
        self.assertNotIn(b'BODY_MARKER', cops_index.location(data)[2])
        self.assertEqual(spans(data.replace(b'test_next', b'test_done'), 'test_next'), [])

    def test_assignment_markers_survive_the_header_budget(self):
        self.path.write_bytes(self.data + b'LIMIT = "PRIVATE_MARKER"\n')
        with patch.object(cops_index, 'ROW_LIMIT', 53):
            cold = cops_source.document('code.py', set(), bindings={'LIMIT'})
            with patch.object(ast, 'parse', side_effect=AssertionError('expected a cache hit')):
                warm = cops_source.document('code.py', set(), bindings={'LIMIT'})
        self.assertEqual(cold[1][-1], warm[1][-1])
        self.assertEqual(warm[1][-1]['kind'], 'assignment')
        self.assertNotIn(b'PRIVATE_MARKER', Path(cops_index.location(self.path.read_bytes())[0]).read_bytes())
        self.assertEqual(len(cops_source.document('code.py')[1]), 2)
        with patch.object(ast, 'parse', side_effect=AssertionError('ordinary index should suffice')):
            self.assertEqual(len(cops_source.document('code.py', set(), bindings={'ABSENT'})[1]), 2)

    def test_cross_command_hit_and_edit_with_same_timestamp_and_size(self):
        lines, symbols = cops_source.document('code.py')
        self.assertEqual(symbols[1]['name'], 'Client.fetch')
        cache = Path(cops_index.location(self.data)[0])
        self.assertEqual(cache.parent.stat().st_mode & 0o777, 0o700)
        self.assertEqual(cache.stat().st_mode & 0o777, 0o600)
        self.assertNotIn(b'MARKER', cache.read_bytes())
        self.assertNotIn(b'code.py', cache.read_bytes())
        with patch.object(ast, 'parse', side_effect=AssertionError('unexpected reparse')):
            result = cops_symbol.definitions('code.py', {'fetch'})[0]
            self.assertEqual(result['source'], '\n'.join(lines[101:104]))
            self.assertEqual(cops_source.document('code.py', set())[1][1]['start'], 102)
        saved = self.path.stat()
        self.path.write_bytes(self.data.replace(b'fetch', b'other'))
        os.utime(self.path, ns=(saved.st_atime_ns, saved.st_mtime_ns))
        self.assertEqual(cops_symbol.definitions('code.py', {'fetch'}), [])
        self.assertEqual(cops_symbol.definitions('code.py', {'other'})[0]['name'], 'Client.other')

    def test_location_or_body_then_signature_reuses_the_same_parse(self):
        for command in ('locations', 'body'):
            with self.subTest(command=command):
                source = (f'# {command}\nclass Client:\n'
                          '    async def call(self, *, arg="MARKER"): return arg\n'
                          'def extra(x: dict[int, int] = factory()): pass\n')
                self.path.write_text(source)
                with patch.object(ast, 'unparse', side_effect=AssertionError('unneeded formatter')):
                    if command == 'locations':
                        cops_source.document('code.py', set())
                    else:
                        cops_symbol.definitions('code.py', {'call'})
                with patch.object(ast, 'parse', side_effect=AssertionError('unexpected reparse')):
                    result = cops_source.document('code.py', {'call'})[1][1]
                self.assertEqual(result['signature'], "async Client.call(self, *, arg='MARKER')")
                self.assertNotIn(b'MARKER', cops_index.location(source.encode())[2])

    def test_corrupt_slot_and_malformed_edit_never_return_old_data(self):
        expected = cops_symbol.definitions('code.py', {'fetch'})
        cache = Path(cops_index.location(self.data)[0])
        data = cache.read_bytes()
        for damaged in (data[:-1], b'x', data.replace(b'fetch', b'other'), b'x' * (cops_index.SLOT + 1)):
            cache.write_bytes(damaged)
            self.assertEqual(cops_symbol.definitions('code.py', {'fetch'}), expected)
        self.path.write_bytes(self.data + b'\nif ):\n')
        with self.assertRaises(SyntaxError):
            cops_symbol.definitions('code.py', {'fetch'})

    def test_signature_queries_reparse_only_changed_or_unrecoverable_files(self):
        self.path.write_text('class Café:\n    @decorator\n    async def ping(self, value):\n        pass\n')
        other = Path('other.py')
        other.write_text('def read(x): return 1\n')
        original = cops_source.document(self.path)
        cops_source.document(other)
        previous = other.stat()
        other.write_text('def load(x): return 2\n')
        os.utime(other, ns=(previous.st_atime_ns, previous.st_mtime_ns))
        with patch.object(ast, 'parse', wraps=ast.parse) as parse:
            self.assertEqual(cops_source.document(self.path), original)
            self.assertEqual(cops_source.document(other)[1][0]['signature'], 'load(x)')
            self.assertEqual(parse.call_count, 1)
            self.assertEqual(parse.call_args.kwargs['filename'], other)
        self.assertEqual(original[1][1]['signature'], 'async Café.ping(self, value)')

        # A normalized multiline signature can be joined from several verified slices.
        other.write_text('def load(\n    x,\n    y: str = "café_MARKER",\n): return x\n')
        expected = cops_source.document(other)
        self.assertEqual(expected[1][0]['signature'], "load(x, y: str='café_MARKER')")
        with patch.object(ast, 'parse', side_effect=AssertionError('unexpected reparse')):
            self.assertEqual(cops_source.document(other), expected)
        cache = Path(cops_index.location(other.read_bytes())[0])
        self.assertNotIn(b'MARKER', cache.read_bytes())

        # ast.unparse replaces this literal with decimal digits absent from the input.
        other.write_text('def load(n=0xFE): return n\n')
        expected = cops_source.document(other)
        self.assertEqual(expected[1][0]['signature'], 'load(n=254)')
        with patch.object(ast, 'parse', wraps=ast.parse) as parse:
            self.assertEqual(cops_source.document(other, match='other')[1][0]['name'], 'load')
            self.assertEqual(parse.call_count, 0)
            self.assertEqual(cops_source.document(other), expected)
            self.assertEqual(parse.call_count, 1)

    def test_invalid_header_span_uses_parser(self):
        self.path.write_text('def read(x): return x\n')
        expected = cops_source.document(self.path)
        for header in (' f3:0:3', ' f1:-1:1', ' f1:2:500', ' q1:0:0', ' f1:1', ' f1:0:1,+2:0:1',
                       ' f!1:0:1,', ' f1:1:4,+1:-1:5'):
            with self.subTest(header=header):
                slot = cops_index.location(self.path.read_bytes())
                cops_index.write(slot, [('read', 1, 1, header)])
                self.assertEqual(cops_source.document(self.path), expected)

    def test_alternating_signature_filters_keep_both_locations(self):
        self.path.write_text('def first(x: int): return x\ndef second(y: str): return y\n')
        data = self.path.read_bytes()
        cops_source.document(self.path, {'first'})
        self.assertIsNone(cops_index.read(cops_index.location(data), 2)[1][3])
        cops_source.document(self.path, {'second'})
        with patch.object(ast, 'parse', side_effect=AssertionError('lost an earlier location')):
            found = cops_source.document(self.path)[1]
        self.assertEqual([s['signature'] for s in found], ['first(x: int)', 'second(y: str)'])

    def test_parameter_text_agrees_with_the_standard_formatter(self):
        for signature in ('x, y: int=5, *, text: str="é", force=False, obj=None, arg',
                          '*, key, default=b"x"', 'x: list[int], /, *args, a, **kwargs',
                          '*args', '**kw', 'x, *args, **kw', '*a: str, **kw: int',
                          'x: api.Item, *args, y: None, val: str="t", **kw',
                          'x: str=u"unit", flag=...', 'x: object=None, *, value=1e999',
                          'a, b=10, *, c: bool, d=-1', 'x=(1, 2), y=counter()'):
            with self.subTest(signature=signature):
                node = ast.parse(f'def solve({signature}): pass').body[0]
                self.assertEqual(cops_source.python_parameters(node.args, ast), ast.unparse(node.args))

    def test_filtered_outline_keeps_dotted_bases_and_variadic_signatures(self):
        self.path.write_text('class T(unittest.TestCase):\n'
                             '    def invoke(self, *args, env=None, **kwargs) -> None: pass\n'
                             '    def test_pick(self): pass\n')
        with patch.object(ast, 'unparse', side_effect=AssertionError('unneeded formatter')):
            cops_source.document(self.path, match='pick')
        with patch.object(ast, 'parse', side_effect=AssertionError('lost optional signatures')):
            rows = cops_source.document(self.path)[1]
        self.assertEqual([row['signature'] for row in rows], [
            'class T(unittest.TestCase)', 'T.invoke(self, *args, env=None, **kwargs) -> None',
            'T.test_pick(self)'])

    def test_filtered_outline_uses_unmatched_signatures_only_for_the_index(self):
        self.path.write_text('def pick(x): return x\ndef other(y: int = 0) -> int: return y\n')
        with patch.dict(os.environ, COPS_SOURCE_CACHE='0'), \
                patch.object(ast, 'unparse', side_effect=AssertionError('unneeded signature')):
            result = cops_source.document(self.path, match='pick')[1]
        self.assertEqual(result[0]['signature'], 'pick(x)')
        self.assertEqual(result[1]['name'], 'other')
        self.path.write_text('def pick(x): return x\ndef other(y: int=0) -> int: return y\n')
        cops_source.document(self.path, match='pick')
        with patch.object(ast, 'parse', side_effect=AssertionError('lost an earlier location')):
            other = cops_source.document(self.path, match='other')[1][1]
            self.assertEqual(other['signature'], 'other(y: int=0) -> int')

    def test_filtered_outline_does_not_format_unmatched_expressions(self):
        self.path.write_text('def pick(x): return x\ndef other(y: list[int] = ...): return y\n')
        with patch.object(ast, 'unparse', side_effect=AssertionError('unneeded signature')):
            found = cops_source.document(self.path, match='pick')[1]
        self.assertEqual(found[0]['signature'], 'pick(x)')
        self.assertEqual(found[1]['name'], 'other')
        self.assertEqual(cops_source.document(self.path, match='other')[1][1]['signature'],
                         'other(y: list[int]=...)')

    def test_shared_slot_is_bounded_and_keeps_distinct_keys(self):
        prior = []
        prefix = cops_index.sha256(self.data).digest()[:1]
        for i in range(50000):
            data = f'def unique_{i}(): return {i}\n'.encode()
            if cops_index.sha256(data).digest()[:1] != prefix:
                continue
            loc = cops_index.location(data)
            name = f'unique_{i}'
            cops_index.write(loc, [(name, 1, 1, '')])
            prior.append((data, name))
            if len(prior) == 120:
                break
        self.assertEqual(len(prior), 120)
        self.assertLessEqual(Path(loc[0]).stat().st_size, cops_index.SLOT)
        self.assertIsNone(cops_index.read(cops_index.location(prior[0][0]), 1))
        for data, name in prior[-40:]:
            self.assertEqual(cops_index.read(cops_index.location(data), 1), [(name, 1, 1, None)])
        for size in (0, 1, 65, 8193):
            slot = Path(loc[0])
            slot.write_bytes(size.to_bytes(2, 'little') + slot.read_bytes()[2:])
            self.assertIsNone(cops_index.read(cops_index.location(data), 1))

    def test_large_symbol_read_prioritizes_requested_signatures(self):
        names = {'long_method_name_1099', 'long_method_name_856'}
        self.path.write_text(''.join(f'def long_method_name_{i}(name="private"): return name\n'
                                     for i in range(1100)))
        with patch.object(cops_index, 'header_span', wraps=cops_index.header_span) as hints:
            matches = cops_symbol.definitions('code.py', names)
        self.assertEqual({s['name'] for s in matches}, names)
        self.assertLess(hints.call_count, 1100)
        with patch.object(ast, 'parse', side_effect=AssertionError('lost requested signatures')):
            _, rows = cops_source.document(self.path, names)
        self.assertEqual({row['signature'] for row in rows if 'signature' in row},
                         {f"{name}(name='private')" for name in names})
        self.assertEqual(len(rows), 1100)

    def test_large_declaration_list_keeps_only_names_and_reusable_coordinates(self):
        import zlib
        data = b''.join(f'def long_method_name_{i}(value="MARKER"): return value\n'.encode()
                        for i in range(360))
        self.path.write_bytes(data)
        expected = cops_source.document(self.path)
        slot = cops_index.location(data)
        self.assertLessEqual(len(slot[2]), cops_index.SLOT)
        records = zlib.decompress(slot[2][35:-32])
        self.assertGreater(len(records), cops_index.SLOT)
        self.assertNotIn(b'MARKER', records)
        self.assertNotIn(b'return value', records)
        with patch.object(ast, 'parse', side_effect=AssertionError('unexpected reparse')):
            self.assertEqual(cops_source.document(self.path), expected)
        for invalid in (zlib.compress(records)[:-2], zlib.compress(records) + b'trailing',
                        zlib.compress(b'a' * (cops_index.ROW_LIMIT + 1)), b'broken'):
            blob = slot[1] + b'\0' + invalid
            raw = (len(blob) + 34).to_bytes(2, 'little') + blob + cops_index.sha256(blob).digest()
            path = Path(slot[0])
            path.write_bytes(raw)
            self.assertIsNone(cops_index.read(cops_index.location(data), 361))
            self.assertEqual(cops_source.document(self.path), expected)

    def test_unsafe_or_disabled_runtime_never_stores_or_requires_a_cache(self):
        with patch.dict(os.environ, COPS_SOURCE_CACHE='0'):
            self.assertIsNone(cops_index.location(self.data))
            self.assertTrue(cops_symbol.definitions('code.py', {'fetch'}))
        with patch.dict(os.environ, XDG_RUNTIME_DIR='relative'):
            self.assertIsNone(cops_index.location(self.data))
        root = Path.cwd()
        root.chmod(0o755)
        try:
            self.assertIsNone(cops_index.location(self.data))
        finally:
            root.chmod(0o700)
        self.assertEqual(list(root.iterdir()), [self.path.absolute()])
        cache = Path(cops_index.location(self.data)[0])
        cache.parent.rmdir()
        cache.parent.symlink_to(root)
        self.assertIsNone(cops_index.location(self.data))

    def test_batch_coalesces_writes_and_ignores_failed_publication(self):
        batch = cops_index.Batch()
        prefix = cops_index.sha256(self.data).digest()[0]
        data = next(text for n in range(10000) if
                    cops_index.sha256(text := f'def other(): return {n}\n'.encode()).digest()[0] == prefix)
        second = Path('more.py')
        second.write_bytes(data)
        path = Path(cops_index.location(self.data)[0])
        for p in ('code.py', 'more.py'):
            cops_source.document(p, batch=batch)
        self.assertFalse(path.exists())
        with patch.object(ast, 'parse', side_effect=AssertionError('unexpected reparse')):
            self.assertTrue(cops_symbol.definitions('more.py', {'other'}, batch))
        with patch.object(os, 'replace', wraps=os.replace) as replace:
            batch.flush()
            self.assertEqual(replace.call_count, 1)
        for body in (data, self.data):
            self.assertTrue(cops_index.read(cops_index.location(body), 104))
        with patch.object(cops_index, 'read_slot', wraps=cops_index.read_slot) as read, \
             patch.object(os, 'replace', wraps=os.replace) as replace:
            for p in ('more.py', 'code.py'):
                cops_source.document(p, batch=batch)
            batch.flush()
            self.assertEqual(read.call_count, 1)
            replace.assert_not_called()
        previous = path.read_bytes()
        with patch.object(os, 'write', return_value=1):
            cops_index.write(cops_index.location(data), [('other', 1, 1, '')])
        self.assertEqual(list(path.parent.iterdir()), [path])
        self.assertEqual(path.read_bytes(), previous)

    def test_large_decorated_class_retains_outer_and_nested_ranges(self):
        methods = ''.join(
            f'    @classmethod\n    def part_{i}(cls, arg: int = {i}):\n'
            '        def inner(): return arg\n        return inner()\n'
            for i in range(700))
        text = '@model\nclass Service(Base):\n' + methods + '\ndef end(): pass\n'
        self.path.write_text(text)
        tree = ast.parse(text)
        service, last = tree.body
        method = service.body[-1]
        # The final method and its nested function must still belong to the outer class.
        names = {'Service', 'Service.part_699', 'Service.part_699.inner', 'end'}
        rows = cops_symbol.definitions('code.py', names)
        self.assertEqual([(r['name'], r['start'], r['end']) for r in rows], [
            ('Service', 1, service.end_lineno),
            ('Service.part_699', method.decorator_list[0].lineno, method.end_lineno),
            ('Service.part_699.inner', method.body[0].lineno, method.body[0].end_lineno),
            ('end', last.lineno, last.end_lineno)])
        self.assertEqual(rows[0]['source'], text.split('\n\ndef end')[0])
        rows = cops_source.document('code.py', match='part_699', batch=cops_index.Batch())[1]
        self.assertEqual([r['signature'] for r in rows if r['name'] in names and 'part_699' in r['name']],
                         ['Service.part_699(cls, arg: int=699)', 'Service.part_699.inner()'])

    def test_large_module_uses_original_syntax_and_line_numbers(self):
        prefix = '#' + 'x' * 67000 + '\n' + '#\n' * 129
        text = prefix + 'def first(): pass\n' + '#\n' * 150
        text += 'EXAMPLE = """embedded\nclass Fake:\n    pass\n"""\ndef actual(): return 1\n'
        self.path.write_text(text)
        self.assertEqual([r['name'] for r in cops_source.document('code.py')[1]], ['first', 'actual'])
        for suffix in ('def invalid(x:\n', '    def wrong_indent(): pass\n'):
            self.path.write_text(text + suffix)
            with self.assertRaises(SyntaxError) as expected:
                ast.parse(text + suffix, filename='code.py')
            with self.assertRaises(SyntaxError) as actual:
                cops_symbol.definitions('code.py', {'actual'})
            self.assertEqual(actual.exception.args, expected.exception.args)

    @unittest.skipIf(sys.version_info < (3, 12), 'invalid escapes emit a hidden DeprecationWarning before 3.12')
    def test_syntax_warning_is_still_visible_on_second_invocation(self):
        self.path.write_bytes(self.data + b'x = "\\q"\n')
        env = dict(os.environ)
        env.pop('PYTHONWARNINGS', None)
        for _ in range(2):
            p = subprocess.run([sys.executable, '-S', ROOT / 'src/cops_symbol.py', '27', 'fetch', 'code.py'],
                               capture_output=True, env=env, timeout=10)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIn(b'SyntaxWarning', p.stderr)

    def test_symbol_encoding_errors_keep_the_filename_and_match_tokenize(self):
        import tokenize
        for data in (b'# coding: no-such-encoding\n', b'# \xff\n', b'def f():\n    \x00pass\n'):
            with self.subTest(data=data):
                self.path.write_bytes(data)
                with self.assertRaises(SyntaxError) as expected:
                    with tokenize.open('code.py') as source:
                        ast.parse(source.read(), filename='code.py')
                with self.assertRaises(SyntaxError) as actual:
                    cops_symbol.definitions('code.py', {'f'})
                self.assertEqual(actual.exception.msg, expected.exception.msg)
        self.path.write_bytes(b'# coding: latin-1\r\ndef f(): return "caf\xe9"\r\n')
        row, = cops_symbol.definitions('code.py', {'f'})
        self.assertEqual(row['source'], 'def f(): return "café"')

    def test_dense_files_reuse_locations_without_growing_the_slot(self):
        data = b''.join(f'def call_{n}():\n'.encode() + b'    # target()\n' * 100 + b'    return target()\n'
                        for n in range(1100))
        self.path.write_bytes(data)
        result = cops_symbol.definitions('code.py', {'call_1099'})
        self.assertEqual((result[0]['start'], result[0]['end']), (1099 * 102 + 1, 1100 * 102))
        with patch.object(ast, 'parse', side_effect=AssertionError('lost declaration list')):
            self.assertEqual(cops_symbol.definitions('code.py', {'call_1099'}), result)
        self.assertLessEqual(len(cops_index.location(data)[2]), cops_index.SLOT)

    def test_large_cross_query_lookups_reuse_names_without_storing_source(self):
        data = (''.join(f'def entry_{n}(): return {n}\n' for n in range(2800))
                + 'class Client:\n    @classmethod\n    def load(cls): return "PRIVATE_BODY"\n'
                + 'Client.load()\n').encode()
        self.path.write_bytes(data)
        stamp = self.path.stat().st_mtime_ns
        self.assertEqual(cops_symbol.definitions('code.py', {'entry_0'})[0]['start'], 1)
        with patch.object(ast, 'parse', side_effect=AssertionError('parsed again')):
            match, = cops_symbol.definitions('code.py', {'Client.load'})
            self.assertEqual((match['start'], match['end']), (2802, 2803))
            self.assertIn('PRIVATE_BODY', match['source'])
            self.assertEqual(len(cops_source.document('code.py', set())[1]), 2802)
        for slot in Path(cops_index.cache_directory()).iterdir():
            self.assertLessEqual(slot.stat().st_size, cops_index.SLOT)
            self.assertNotIn(b'PRIVATE_BODY', slot.read_bytes())
        binary = ROOT / 'build/cops'
        if binary.is_file() and (ROOT / 'build/hash.so').is_file():
            env = dict(os.environ, PATH='')
            env.pop('PYTHONWARNINGS', None)
            env.pop('PYTHONINTMAXSTRDIGITS', None)
            for args, expected in [
                    (['28', '-c', 'code.py'], b'2802\n'),
                    (['27', 'entry_2551', 'code.py'], b'2552\ndef entry_2551(): return 2551\n'),
                    (['29', '-l', 'load', 'code.py'], b'2802-2803 Client.load\nrefs\n2804\n'),
                    (['114', '-l', 'code.py:2803,1'], b'1 entry_0\n2802-2803 Client.load\n')]:
                self.assertEqual(subprocess.check_output([binary, *args], env=env), expected)
        self.path.write_bytes(data.replace(b'def load', b'def save'))
        os.utime(self.path, ns=(stamp, stamp))
        self.assertEqual(cops_symbol.definitions('code.py', {'load'}), [])
        self.assertEqual(cops_symbol.definitions('code.py', {'save'})[0]['name'], 'Client.save')

    def test_large_distinct_identifiers_and_damaged_coordinate_data(self):
        import zlib
        names = ['handler_' + cops_index.sha256(str(i).encode()).hexdigest()[:12] for i in range(1800)]
        data = ''.join(f'def {name}(): return {i}\n' for i, name in enumerate(names)).encode()
        self.path.write_bytes(data)
        cops_symbol.definitions('code.py', {names[0]})
        with patch.object(ast, 'parse', side_effect=AssertionError('parsed again')):
            rows = cops_source.document('code.py', set())[1]
            self.assertEqual([row['name'] for row in rows], names)
        slot = cops_index.location(data)
        table = cops_index.compact_location(slot)
        self.assertLessEqual(len(table[2]), cops_index.SLOT)
        # Simulate a valid record checksum around broken relative coordinates.
        for payload in [b'^2 1 @0000\n', b'^2 1 @9999999\n', b'^0 1 wrong\n',
                        b'^2 1 @1\n', b'^2 1 @q123\n', b'^' * (cops_index.COMPACT_LIMIT + 1)]:
            cops_index.put(table, b'\0' + zlib.compress(payload))
            self.assertIsNone(cops_index.read(slot, len(names) + 1, compact=data))
        row, = cops_symbol.definitions('code.py', {names[-1]})
        self.assertEqual(row['start'], len(names))

    def test_oversize_symbol_hit_is_specific_to_one_name_and_the_current_bytes(self):
        data = (''.join(f'def item_{n}(): return {n}\n' for n in range(3000)) +
                'class A:\n    def read(self): return "private"\n'
                'class B:\n    def read(self): return 2\n').encode()
        self.path.write_bytes(data)
        stamp = self.path.stat().st_mtime_ns
        one = cops_symbol.definitions('code.py', {'A.read'})
        both = cops_symbol.definitions('code.py', {'read'})
        self.assertEqual([m['name'] for m in both], ['A.read', 'B.read'])
        self.assertEqual(one, both[:1])
        slot = cops_index.location(data)
        self.assertIsNone(cops_index.read(slot, 3005))
        self.assertNotIn(b'private', slot[2])
        with patch.object(ast, 'parse', side_effect=AssertionError('repeat parse')):
            self.assertEqual(cops_symbol.definitions('code.py', {'A.read'}), one)
            self.assertEqual(cops_symbol.definitions('code.py', {'read'}), both)
        binary = ROOT / 'build/cops'
        if binary.exists() and (ROOT / 'build/hash.so').is_file():
            import json
            env = dict(os.environ, PATH='')
            env.pop('PYTHONWARNINGS', None)
            env.pop('PYTHONINTMAXSTRDIGITS', None)
            for selector, rows in [('read', both), ('A.read', one)]:
                out = subprocess.check_output([binary, '527', selector, 'code.py'], env=env)
                self.assertEqual(json.loads(out), {'definitions': rows})
            # A different command must not accept partial selector records
            # as a complete file, even with the same spelling.
            out = subprocess.check_output([binary, '28', '-c', 'code.py'])
            self.assertEqual(out, b'3004\n')
        self.assertEqual(len(cops_source.document(self.path, set())[1]), 3004)
        self.assertEqual(len(cops_symbol.definitions('code.py', {'read', 'item_0'})), 3)
        self.path.write_bytes(data.replace(b'def read', b'def load'))
        os.utime(self.path, ns=(stamp, stamp))
        self.assertEqual(cops_symbol.definitions('code.py', {'read'}), [])
        self.assertEqual(len(cops_symbol.definitions('code.py', {'load'})), 2)

    def test_oversize_outline_and_focus_do_not_mix_partial_results(self):
        self.path.write_text(''.join(f'def item_{n}(): return {n}\n' for n in range(2400)) +
                             'class A:\n    def read(self): pass\n    def reader(self): pass\n'
                             'class Outer:\n    class A:\n        def read(self): pass\n'
                             'A().read()\n')
        binary = ROOT / 'build/cops'
        if not binary.exists() or not (ROOT / 'build/hash.so').is_file():
            self.skipTest('build native source readers first')
        env = dict(os.environ)
        env.pop('PYTHONWARNINGS', None)
        env.pop('PYTHONINTMAXSTRDIGITS', None)
        def run(*args, native=False):
            result = subprocess.run([binary, *args, 'code.py'], capture_output=True,
                                    env=dict(env, PATH='') if native else env)
            self.assertEqual(result.returncode, 0, result.stderr)
            return result.stdout
        exact = run('27', 'A.read')
        self.assertNotIn(b'Outer', exact)
        outline = run('28', '-m', 'A.read')
        self.assertIn(b'A.reader', outline)
        self.assertIn(b'Outer.A.read', outline)
        focus = run('29', '-r0', 'A.read')
        self.assertIn(b'Outer.A.read', focus)
        self.assertNotIn(b'A.reader', focus)
        self.assertEqual(run('28', '-m', 'a.READ', native=True), outline)
        self.assertEqual(run('29', '-r0', 'A.read', native=True), focus)
        self.assertEqual(run('27', 'A.read', native=True), exact)
        self.assertEqual(run('28', '-c'), b'2406\n')
        self.assertIn(b'A().read()', run('29', '-a', 'A.read'))

    def test_oversize_scope_queries_reuse_only_the_requested_ranges(self):
        data = (''.join(f'def worker_{i}(): return {i}\n' for i in range(2400)) +
                'class Client:\n    def read(self):\n        return 12345\n    def flush(self): pass\n')
        self.path.write_text(data)
        def scope(*ranges):
            blocks, errors = cops_source.scope_blocks({'code.py': ranges}, True)
            self.assertFalse(errors)
            return [b['name'] for b in blocks]
        expected = ['worker_8', 'Client', 'Client.read']
        self.assertEqual(scope((2403, 2403), (9, 9), (2402, 2404)), expected)
        with patch.object(ast, 'parse', side_effect=AssertionError('reparsed a warm range')):
            self.assertEqual(scope((9, 9), (2402, 2404), (2403, 2403)), expected)
        self.assertEqual(scope((2404, 2404)), ['Client.flush'])
        self.assertEqual(len(cops_source.document('code.py')[1]), 2403)
        binary = ROOT / 'build/cops'
        if binary.exists() and (ROOT / 'build/hash.so').is_file():
            env = dict(os.environ, PATH='')
            env.pop('PYTHONWARNINGS', None)
            env.pop('PYTHONINTMAXSTRDIGITS', None)
            actual = subprocess.check_output([binary, '114', '-l', 'code.py:2403,9,2402-2404'], env=env)
            self.assertEqual(actual, b'9 worker_8\n2401-2404 Client\n2402-2403 Client.read\n')
        self.path.write_text(data.replace('flush', 'close'))
        self.assertEqual(scope((2404, 2404)), ['Client.close'])

    def test_large_declaration_lists_are_not_truncated(self):
        for count in (1100, 3000):
            data = b''.join(f'def item_{n}(): pass\n'.encode() for n in range(count))
            self.path.write_bytes(data)
            selected = {f'item_{count - 1}'}
            result = cops_symbol.definitions('code.py', selected)
            self.assertEqual(result[0]['start'], count)
            self.assertEqual(cops_symbol.definitions('code.py', selected), result)
            records = cops_index.read(cops_index.location(data), count + 1)
            if records is not None:
                self.assertEqual(len(records), count)
            if count == 3000:
                self.assertIsNone(records)

    def test_language_and_installed_grammar_both_partition_the_index(self):
        root = Path('build/grammars')
        core = root / cops_index.PARSER_CORE
        core.parent.mkdir(parents=True)
        core.write_bytes(b'core')
        parser = root / 'tree_sitter_typescript/_binding.abi3.so.zst'
        parser.parent.mkdir()
        parser.write_bytes(b'parser')
        with patch.object(cops_index, '__file__', str(Path('src/cops_index.py').absolute())):
            original = cops_index.location(self.data, 'typescript')[1]
            self.assertNotEqual(original, cops_index.location(self.data, 'tsx')[1])
            self.assertNotEqual(original, cops_index.location(self.data, 'python')[1])
            batch = cops_index.Batch()
            with patch.object(os, 'stat', wraps=os.stat) as calls:
                self.assertEqual(original, cops_index.location(self.data, 'typescript', batch)[1])
                self.assertNotEqual(original, cops_index.location(b'other', 'typescript', batch)[1])
                self.assertEqual(sum(call.args[0] == str(core.absolute()) for call in calls.call_args_list), 1)
            replacement = parser.with_name('new')
            replacement.write_bytes(b'parser')
            replacement.replace(parser)
            self.assertNotEqual(original, cops_index.location(self.data, 'typescript', cops_index.Batch())[1])
            core.unlink()
            self.assertIsNone(cops_index.location(self.data, 'typescript'))
