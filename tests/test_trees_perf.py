"""A compiled tree query must outline every language exactly like the full walk."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
import cops_trees
sys.path.pop(0)

SOURCES = [
    # A sibling that starts where the last class ends is not inside it.
    ('javascript', 'class A{m(){return 1}}class B{m(){const f=()=>{class C{n(){}}};return f}}\n'
                   'export const Straße = x => x;\n',
     ['A', 'A.m', 'B', 'B.m', 'B.m.f', 'B.m.f.C', 'B.m.f.C.n', 'Straße']),
    ('typescript', 'export abstract class Box<T> { pick = (x: T) => x; async go() {} }\ninterface I { a(): void }\n',
     ['Box', 'Box.pick', 'Box.go', 'I']),
    ('tsx', 'export function Pick() {\n return <em>é</em>;\n}\n', ['Pick']),
    ('cpp', 'namespace lib {\ntemplate <class T> struct Box {\n T é() { struct In { int x; }; return {}; }\n};\n}\n'
            'void lib::Box<int>::run() {}\n',
     ['lib.Box', 'lib.Box.é', 'lib.Box.é.In', 'lib.Box.run']),
    ('go', 'package p\ntype Box[T any] struct { v T }\nfunc (b *Box[T]) Pick() int { return 1 }\nfunc After() {}\n',
     ['Box', 'Box.Pick', 'After']),
    ('rust', 'mod m {\nimpl<T> Box<T> { pub fn pick(&self) -> i32 { fn deep() {} 2 } }\n}\nfn after() {}\n',
     ['Box.pick', 'Box.pick.deep', 'after']),
    ('java', 'class Box { int pick() { int x = 1; return x; } }\nclass After {}\n', ['Box', 'Box.pick', 'After']),
    ('c_sharp', 'namespace N { class Box { public int Pick() { return 2; } } }\n', ['N.Box', 'N.Box.Pick']),
    ('ruby', 'module M\nclass Box\ndef pick(x)\nx\nend\nend\nend\ndef after\nend\n',
     ['M', 'M.Box', 'M.Box.pick', 'after']),
    ('bash', 'pick() {\n echo ok\n}\nlast() { :; }\n', ['pick', 'last']),
    ('header', 'static int one(void) { return 1; }\nstruct S { int a; };\n', ['one', 'S']),
]
BROKEN = [
    ('c', 'int one(void) { EACH(row, list) { row++; } return 0; }\nint two( { }\nint three(void) { return 3; }\n'),
    ('cpp', 'LIB_BEGIN\nnamespace a {\nclass API_EXPORT T { void f() { if ( } };\n}\nLIB_END\nint g() { return 1; }\n'),
    ('javascript', 'class A { m() { return ( } }\nfunction après() {}\nlet = ;\n'),
    ('java', 'class A { int m( { return 1; }\n int n() { return 2; } }\n'),
]


def outline(threshold, lang, text, **options):
    with patch.object(cops_trees, 'QUERY_NODES', threshold):
        return list(cops_trees.tree_symbols(lang, text.encode(), **options))


@unittest.skipUnless((ROOT / 'build/grammars').is_dir(), 'make parsers for non-Python syntax trees')
class TreeQueryTests(unittest.TestCase):
    def check(self, lang, text, **options):
        walked = outline(float('inf'), lang, text, **options)
        with patch.object(cops_trees, 'declaration_query', wraps=cops_trees.declaration_query) as query:
            self.assertEqual(outline(0, lang, text, **options), walked)
        query.assert_called_once()
        return walked

    def test_query_and_walk_agree_on_names_scopes_order_and_ranges(self):
        for lang, text, names in SOURCES:
            with self.subTest(lang=lang):
                self.assertEqual([row['name'] for row in self.check(lang, text)], names)
                self.check(lang, text.replace('\n', '\r\n'))
                # C# has a supertype named "declaration", like the C node.
                self.check(lang, text, prototypes=True)

    def test_query_and_walk_agree_on_prototypes_and_masked_annotations(self):
        text = ('extern int close(void) __THROW;\nint read(void), *write(int);\n'
                'static int one(void) { return 1; }\nstruct S { int a; };\n')
        rows = self.check('header', text, prototypes=True)
        self.assertEqual([row['name'] for row in rows], ['close', 'read', 'write', 'one', 'S'])

    def test_query_and_walk_agree_on_broken_source(self):
        for lang, text in BROKEN:
            for allow in (False, True):
                with self.subTest(lang=lang, allow=allow):
                    self.assertTrue(self.check(lang, text, allow_body_errors=allow))

    def test_python_work_does_not_grow_with_function_bodies(self):
        def source(statements):
            return b'int before;\nint big(int x) {\n' + b' x += rows[x] * 3;\n' * statements + b'}\nint last(void) { return 1; }\n'

        def traced(data):
            lines = 0

            def trace(frame, event, arg):
                nonlocal lines
                if frame.f_code.co_filename != cops_trees.__file__:
                    return None
                lines += event == 'line'
                return trace
            previous = sys.gettrace()
            sys.settrace(trace)
            try:
                rows = list(cops_trees.tree_symbols('c', data))
            finally:
                sys.settrace(previous)
            self.assertEqual([(r['name'], r['start']) for r in rows], [('big', 2), ('last', data.count(b'\n'))])
            return lines

        small, large = source(8000), source(16000)
        traced(small)  # Load the parser and compile the query
        self.assertEqual(traced(small), traced(large))

    def test_named_lookup_and_small_files_never_compile_a_query(self):
        body = 'int big(int x) {\n' + ' x += rows[x] * 3;\n' * 8000 + '}\nint last(void) { return 1; }\n'
        with patch.object(cops_trees, 'declaration_query', side_effect=AssertionError):
            row, = cops_trees.tree_symbols('c', body.encode(), needle=b'last')
            self.assertEqual((row['name'], row['start']), ('last', 8003))
            row, = cops_trees.tree_symbols('c', b'int last(void) { return 1; }\n')
            self.assertEqual(row['name'], 'last')


if __name__ == '__main__':
    unittest.main()
