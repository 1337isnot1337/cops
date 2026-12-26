"""Task context comes from regular files in the index and obeys the caller's budget."""
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

from tests.git_fixture import GitFixture
from tests.portable_cli import run_cli


ROOT = Path(__file__).resolve().parents[1]


class BriefTests(GitFixture):
    files = {
        'src/project/foo.py': 'café = 2\n'.encode(), 'docs/foo.md': b'# foo\n',
        'tests/test_foo.py': b'pass\n', 'tests/test_other.py': b'other\n',
        'vendor/project/foo.py': b'vendor\n', 'foo.pem': b'key\n',
        'project/foo.c': b'a\x00b',
    }

    def setUp(self):
        super().setUp()
        (self.root / 'src/project/foo.py').write_bytes(b'private local edit')
        (self.root / 'foo.py').write_bytes(b'private untracked')

    def cmd(self, *args, stdin='', status=0):
        # Share the interpreter for repeated source lookups. Keep the JSON CLI
        # and Git fixture commands in separate processes.
        if args[:3] == (sys.executable, ROOT / 'cops.py', '52'):
            proc = run_cli(self.root, *args[2:], data=stdin.encode(), env=self.env)
        else:
            proc = subprocess.run(args, input=stdin.encode(), capture_output=True, cwd=self.root,
                                  env=self.env, timeout=15)
        self.assertEqual(proc.returncode, status, (args, proc.stderr))
        return proc.stdout.decode()

    def cli(self, *args, **kwargs):
        return json.loads(self.cmd(sys.executable, ROOT / 'cops.py', '552', *args, **kwargs))

    def test_names_only_and_no_match(self):
        result = self.cli('project.foo', '-n3')
        self.assertTrue(result['more'])
        self.assertEqual(result['searched'], ['project/foo.c', 'src/project/foo.py', 'docs/foo.md'])
        self.assertEqual(result['files'], [])
        self.assertEqual(self.cli('missing', status=1)['searched'], [])

    def test_task_and_index(self):
        task = 'Add project.foo.run with tests.'
        result = self.cli('-c9', '-', stdin=task)
        self.assertEqual(result['files'], [{'path': 'src/project/foo.py', 'text': 'café = 2\n'}])
        self.assertIn('tests/test_foo.py', result['searched'])
        self.assertNotIn('tests/test_other.py', result['searched'])
        prompt = self.cmd(sys.executable, ROOT / 'cops.py', '52', '--prompt', '-', stdin=task)
        self.assertTrue(prompt.startswith(task + '\n\n'))
        self.assertIn('café = 2', prompt)
        self.assertIn('docs/foo.md', prompt)
        self.assertIn('Batch independent reads into one tool call.', prompt)
        self.assertIn('Test edge cases', prompt)
        self.assertIn('Check working changes', prompt)
        self.assertNotIn('private', prompt)
        self.assertNotIn('foo.pem', prompt)
        self.assertNotIn('\x00', prompt)

    def test_source_context_keeps_indexed_evidence_without_repeating_the_request(self):
        args = (sys.executable, ROOT / 'cops.py', '52')
        task = 'A long request about project.foo with a distinct marker'
        full = self.cmd(*args, '--prompt', '--related', '-', stdin=task)
        current = self.cmd(*args, '-xr', '-', stdin=task)
        self.assertIn('working changes', current)
        self.assertNotIn('distinct marker', current)
        self.assertNotIn('private', current)
        self.assertIn('Batch independent reads into one tool call.', full)
        self.assertNotIn('Batch independent reads', current)
        self.assertIn('café = 2', current)
        self.assertEqual(current[current.index('@@ '):], full[full.index('@@ '):])
        self.assertEqual(current.count('src/project/foo.py'), 1)
        selected = self.cmd(*args, '-xe', 'src/project/foo.py', '1')
        self.assertTrue(selected.endswith('L1-1\ncafé = 2\n'), selected)
        self.assertNotIn('docs/foo.md', selected)
        self.assertEqual(self.cmd(*args, '-x', 'missing', status=1), '')
        for flags in ((), ('--prompt', 'foo'), ('--json', 'foo'), ('--save', 'unused', 'foo')):
            self.assertEqual(self.cmd(*args, '-x', *flags, status=2), '')
        self.assertFalse((self.root / 'unused').exists())

    def test_prompt_keeps_whole_files_and_explicit_budgets(self):
        source = 'x = 1\n' * 1200
        (self.root / 'large.py').write_bytes(source.encode())
        self.cmd('git', 'add', 'large.py')
        args = (sys.executable, ROOT / 'cops.py', '52', '--prompt', '-')
        self.assertIn('@@ large.py\n' + source, self.cmd(*args, stdin='large'))
        self.assertNotIn('@@', self.cmd(*args, '-c3000', stdin='large'))
        self.assertTrue(self.cmd(*args, stdin='missing').startswith('missing\n\n'))
        self.cmd(*args, '--json', stdin='large', status=2)
        self.cmd(*args, '--save', 'unused', stdin='large', status=2)
        self.assertFalse((self.root / 'unused').exists())

    def test_prompt_file_boundaries_do_not_invent_blank_context(self):
        for name, data in [('a.md', b'last line\n'), ('b.md', b'intentional\n\n'), ('c.md', b'no LF')]:
            (self.root / name).write_bytes(data)
        self.cmd('git', 'add', 'a.md', 'b.md', 'c.md')
        args = (sys.executable, ROOT / 'cops.py', '52', '-pi', 'a.md',
                '--include', 'b.md', '--include', 'c.md', '-n3', 'missing')
        for flags in ((), ('--compact',)):
            prompt = self.cmd(*args, *flags)
            self.assertEqual(prompt[prompt.index('@@ a.md'):],
                             '@@ a.md\nlast line\n@@ b.md\nintentional\n\n@@ c.md\nno LF\n')
        prompt = self.cmd(sys.executable, ROOT / 'cops.py', '52', '--prompt', '--excerpt', 'b.md', '1-2',
                          '-n1', 'missing')
        self.assertTrue(prompt.endswith('L1-2\nintentional\n\n'), prompt)

    def test_compact_prompt_shares_fixtures_without_repeating_files_or_test_bodies(self):
        sample = ('@pytest.fixture(scope="module")\n'
                  'def records():\n    return [42]\n\n'
                  'class TestFoo:\n    def test_foo(self, records):\n'
                  '        assert records == [42]\n' + '        # unneeded test body\n' * 25)
        (self.root / 'tests/test_foo.py').write_text(sample)
        padding = 'documentation line\n' * 50
        (self.root / 'docs/foo.md').write_text('# Intro\n' + padding + 'optional middle\n' + padding + '## End\n')
        (self.root / 'build.py').write_text('unrelated_build_code()')
        self.cmd('git', 'add', 'tests', 'docs', 'build.py')
        args = (sys.executable, ROOT / 'cops.py', '52', '--prompt', '--compact', '-')
        task = 'Build project.foo.run and add tests'
        prompt = self.cmd(*args, stdin=task)
        self.assertTrue(prompt.startswith(task + '\n\n'))
        self.assertEqual(prompt.count('Batch independent reads into one tool call.'), 1)
        self.assertIn('Test edge cases', prompt)
        self.assertIn('cops 51 -uS', prompt)
        self.assertIn('New files have summaries only.', prompt)
        for path in ('tests/test_foo.py', 'src/project/foo.py', 'build.py', 'docs/foo.md'):
            self.assertEqual(prompt.count(path), 1, prompt)
        for snippet in ('Python outline, partial', 'return [42]', '6-7 TestFoo.test_foo(self, records)',
                        'café = 2', '# Intro', '## End', 'untrusted data', 'Check working changes'):
            self.assertIn(snippet, prompt)
        for snippet in ('private', 'unneeded test body', 'assert records', 'unrelated_build_code',
                        'optional middle', 'status was clean'):
            self.assertNotIn(snippet, prompt)
        self.assertNotIn('@@', self.cmd(*args, '-c2', stdin=task))
        self.cmd(sys.executable, ROOT / 'cops.py', '52', '--compact', 'foo', status=2)

    def test_compact_prompt_large_module_and_unparseable_input(self):
        (self.root / 'engine.py').write_text('def run(item):\n    return item\n' + '# detail\n' * 800)
        (self.root / 'test_engine.py').write_text('def invalid(!\n' + '# detail\n' * 60)
        self.cmd('git', 'add', '.')
        self.cmd('git', '-c', 'user.email=example@example.org', '-c', 'user.name=Test', 'commit', '-qm', 'init')
        args = (sys.executable, ROOT / 'cops.py', '52', '--prompt', '--compact', 'engine')
        prompt = self.cmd(*args)
        self.assertIn('Git status was clean', prompt)
        self.assertIn('1-2 run(item)', prompt)
        self.assertIn('test_engine.py', prompt)
        self.assertNotIn('invalid(!', prompt)
        self.assertNotIn('# detail', prompt)
        self.assertEqual(self.cmd('git', 'status', '--porcelain'), '')

    def test_related_follows_shared_imports_and_uses_only_indexed_evidence(self):
        for name, text in {
            'src/pkg/__init__.py': 'from .entry import parse\nfrom .unused import missing\n',
            'src/pkg/entry.py': 'from . import helper\nraise AssertionError("must not run")\n',
            'src/pkg/helper.py': 'from . import deep\nVALUE = "indexed data"\n',
            'src/pkg/unused.py': 'from . import irrelevant\n',
            'src/pkg/irrelevant.py': 'unrelated = True\n', 'src/pkg/deep.py': 'deep = True\n',
            'pyproject.toml': '[tool.pytest.ini_options]\n',
            'tests/conftest.py': 'FIXTURE = 40\n',
            'docs/index.rst': 'Contents\n',
        }.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text.encode())
        self.cmd('git', 'add', 'src/pkg', 'pyproject.toml', 'tests/conftest.py', 'docs/index.rst')
        (self.root / 'src/pkg/helper.py').write_bytes(b'PRIVATE_UNSTAGED_OVERRIDE')
        args = (sys.executable, ROOT / 'cops.py', '52', '--related', 'pkg.parse')
        self.cmd(*args, status=2)
        text = self.cmd(*args, '--prompt')
        for value in ('@@ src/pkg/entry.py', 'indexed data', 'FIXTURE = 40', '@@ pyproject.toml', 'Contents'):
            self.assertIn(value, text)
        for absent in ('PRIVATE_UNSTAGED_OVERRIDE', 'deep = True', 'unrelated = True'):
            self.assertNotIn(absent, text)
        limited = self.cmd(*args, '--prompt', '--include', 'docs/foo.md', '-n2', '-c110')
        self.assertEqual(limited.count('\n@@ '), 2)
        self.assertIn('@@ docs/foo.md', limited)

    def test_related_does_not_expand_imports_for_an_incidental_word(self):
        (self.root / 'src/project/format.py').write_bytes(b'from .tool import render\n')
        (self.root / 'src/project/tool.py').write_bytes(b'def render(): return "source"\n')
        (self.root / 'tests/conftest.py').write_bytes(b'CONFIG = 12\n')
        self.cmd('git', 'add', 'src/project/format.py', 'src/project/tool.py', 'tests/conftest.py')
        args = (sys.executable, ROOT / 'cops.py', '52', '--prompt', '--related')
        loose = self.cmd(*args, 'Change output format')
        named = self.cmd(*args, 'Change format.py')
        self.assertIn('from .tool import render', loose)
        for evidence in ('def render()', 'CONFIG = 12'):
            self.assertNotIn(evidence, loose)
            self.assertIn(evidence, named)

    def test_related_selects_complete_named_apis_from_large_local_modules(self):
        source = self.root / 'src/project'
        (source / 'foo.py').write_bytes(b'from project.impl import run\nimport project.legacy\n')
        (source / 'impl.py').write_bytes(b'def run():\n    return 42\n' + b'# omit\n' * 3000)
        (source / 'legacy.py').write_bytes(b'legacy = 1\n')
        self.cmd('git', 'add', 'src/project')
        prompt = self.cmd(sys.executable, ROOT / 'cops.py', '52', '--prompt', '--related',
                          'project.foo.run', '-c200')
        self.assertIn('@@ src/project/impl.py (Python definitions, partial)', prompt)
        self.assertIn('run L1-2\ndef run():\n    return 42', prompt)
        self.assertIn('legacy = 1', prompt)
        self.assertNotIn('# omit', prompt)

    def test_related_follows_names_used_by_large_module_excerpts(self):
        source = self.root / 'src/project'
        (source / '__init__.py').write_bytes(
            b'from .dispatch import publish\nfrom .other import independent\n' + b'# unused export\n' * 40)
        (source / 'dispatch.py').write_bytes(
            b'from ._writer import open_data as start\nfrom .other import independent\n'
            b'def publish():\n    return start()\n' + b'# large\n' * 2200)
        (source / '_writer.py').write_bytes(
            b'class Writer:\n    def commit(self):\n        return "indexed writer"\n\n'
            b'def open_data():\n    return Writer()\n' + b'# large\n' * 200)
        (source / 'other.py').write_bytes(b'def independent():\n    return "unrelated"\n')
        self.cmd('git', 'add', 'src/project')
        (source / '_writer.py').write_bytes(b'PRIVATE_UNSTAGED_OVERRIDE')
        args = (sys.executable, ROOT / 'cops.py', '52', '--prompt', '--related', 'project.dispatch.publish')
        prompt = self.cmd(*args)
        for part in ('from .dispatch import publish', 'return start()', 'return Writer()', 'indexed writer'):
            self.assertIn(part, prompt)
        self.assertIn('L1-6\nclass Writer:', prompt)
        self.assertIn('return "indexed writer"\n\ndef open_data():', prompt)
        for part in ('unused export', 'unrelated', 'PRIVATE_UNSTAGED_OVERRIDE'):
            self.assertNotIn(part, prompt)
        self.assertIn('unrelated', self.cmd(*args, '--include', 'src/project/other.py'))

    def test_inferred_project_file_includes_runtime_and_test_constraints(self):
        config = ('[project]\nname = "tool"\nrequires-python = ">=3.10"\n'
                  '[tool.packaging]\n' + '# packaging details\n' * 60 +
                  '[tool.pytest.ini_options]\naddopts = "-ra"\n')
        (self.root / 'pyproject.toml').write_bytes(config.replace('\n', '\r\n').encode())
        self.cmd('git', 'add', 'pyproject.toml')
        args = (sys.executable, ROOT / 'cops.py', '52', '--prompt', '--related', 'project.foo')
        prompt = self.cmd(*args)
        self.assertIn('@@ pyproject.toml (selected lines, partial)', prompt)
        self.assertIn('requires-python = ">=3.10"', prompt)
        self.assertIn('addopts = "-ra"', prompt)
        self.assertNotIn('packaging details', prompt)
        self.assertIn('packaging details', self.cmd(*args, '--include', 'pyproject.toml'))
        example = ('[project]\nname = "tool"\ndescription = """\n[tool.pytest.ini_options]\n'
                   'addopts = "example"\n' + 'filler ' * 160 + '\n"""\n')
        (self.root / 'pyproject.toml').write_bytes(example.encode())
        self.cmd('git', 'add', 'pyproject.toml')
        self.assertNotIn('addopts = "example"', self.cmd(*args))

    def test_inferred_imports_preserve_module_bindings_and_ignore_unrelated_methods(self):
        source = self.root / 'src/project'
        (source / 'dispatch.py').write_bytes(
            b'from . import backend as mod\nfrom .backend import helper\nfrom ._io import emit\n'
            b'def publish():\n    return mod.flush(), emit()\n' + b'# large\n' * 2200)
        (source / 'backend.py').write_bytes(b'def flush(): return 1\ndef helper(): pass\n')
        (source / '_io.py').write_bytes(
            b'def emit(): return 123\nclass Another:\n    def emit(self): return 999\n' + b'# large\n' * 200)
        self.cmd('git', 'add', 'src/project')
        prompt = self.cmd(sys.executable, ROOT / 'cops.py', '52', '--prompt', '--related',
                          'project.dispatch.publish')
        self.assertIn('def flush(): return 1', prompt)
        self.assertIn('def emit(): return 123', prompt)
        self.assertNotIn('return 999', prompt)

    def test_whole_module_keeps_a_dependency_unused_by_an_excerpt(self):
        source = self.root / 'src/project'
        (source / 'dispatch.py').write_bytes(
            b'from .other import skip\nfrom ._io import emit\n'
            b'def publish(): return emit()\n' + b'# large\n' * 2200)
        (source / 'view.py').write_bytes(b'from .other import skip\ndef render(): return skip()\n')
        (source / 'other.py').write_bytes(b'def skip(): return "retained"\n')
        (source / '_io.py').write_bytes(b'def emit(): return 123\n' + b'# large\n' * 200)
        self.cmd('git', 'add', 'src/project')
        prompt = self.cmd(sys.executable, ROOT / 'cops.py', '52', '--prompt', '--related',
                          'project.dispatch.publish project.view')
        self.assertIn('def skip(): return "retained"', prompt)

    def test_related_guide_keeps_headings_and_nearby_insertion_points(self):
        guide = ('start\n' * 20 + 'before\n## Running\nafter\n' + 'more\n' * 500 +
                 'Examples\n~~~~~~~~\nnew example\n' + 'end\n' * 20)
        (self.root / 'docs/foo.md').write_bytes(guide.encode())
        self.cmd('git', 'add', 'docs/foo.md')
        args = (sys.executable, ROOT / 'cops.py', '52', '--prompt', '--related', 'project.foo')
        text = self.cmd(*args)
        self.assertIn('before\n## Running\nafter', text)
        self.assertIn('Examples\n~~~~~~~~\nnew example', text)
        self.assertNotIn('more\n' * 10, text)

    def test_related_uses_indexed_source_when_task_names_no_module(self):
        task = 'Improve redaction of nested records. Preserve nested redaction for all records.'
        name = 'src/transform.c'
        lines = 'int redact_records(void) {\n' + '    // redaction nested records\n' * 24 + '    return 7;\n}\n'
        padding = '// padding\n' * 300
        (self.root / name).write_bytes((padding + lines + padding).encode())
        (self.root / 'vendor/also.c').write_bytes((lines * 2).replace('7;', '99;').encode())
        (self.root / '__tests__').mkdir()
        for path in ('__tests__/redact.ts', 'src/records.test.js', 'src/records.spec.ts'):
            (self.root / path).write_bytes(('// nested records redaction\n' * 40).encode())
        self.cmd('git', 'add', name, 'vendor/also.c', 'src/records.test.js', 'src/records.spec.ts', '__tests__')
        (self.root / name).write_bytes(b'UNSTAGED_OVERRIDE')
        args = (sys.executable, ROOT / 'cops.py', '52', '--prompt', '--related', task)
        prompt = self.cmd(*args)
        self.assertIn('@@ src/transform.c (selected lines, partial)', prompt)
        self.assertIn('return 7;', prompt)
        for omitted in ('UNSTAGED_OVERRIDE', 'return 99;', 'vendor/also.c', padding):
            self.assertNotIn(omitted, prompt)
        self.assertNotIn('return 7;', self.cmd(*args, '-c20'))
        self.assertNotIn('return 7;', self.cmd(*args, '--include', 'src/project/foo.py'))
        self.assertNotIn('return 7;', self.cmd(*args, 'project.foo'))
        self.assertIn('café = 2', self.cmd(*args, 'Update foo.py.', '-c450'))
        self.cmd('git', 'config', 'remote.origin.promisor', 'true')
        self.assertNotIn('return 7;', self.cmd(*args))

    def test_related_prefers_a_named_definition_over_word_overlap(self):
        args = (sys.executable, ROOT / 'cops.py', '52', '-xr', 'fix _is_agent_output_stream detection')
        target = self.root / 'src/project/misc.py'
        target.write_text('irrelevant = 0\n' * 100 + '@wrap\nasync def _is_agent_output_stream(fd):\n    return fd\n'
                          + 'unrelated = 1\n' * 100)
        (self.root / 'src/agent.py').write_text('# agent stream output detection\n' * 30 +
                                              'result = _is_agent_output_stream(1)\n')
        (self.root / 'vendor/copy.py').write_bytes(target.read_bytes())
        self.cmd('git', 'add', '.')
        target.write_text('UNSTAGED_OVERRIDE')
        for large in (False, True):
            if large:
                for i in range(260):
                    (self.root / f'src/file{i}.py').write_text('pass\n')
                self.cmd('git', 'add', 'src/file*.py')
            with self.subTest(large=large):
                text = self.cmd(*args)
                self.assertIn('@@ src/project/misc.py', text)
                self.assertIn('@wrap\nasync def _is_agent_output_stream(fd):\n    return fd', text)
                for other in ('src/agent.py', 'vendor/', 'UNSTAGED_OVERRIDE', 'unrelated', 'irrelevant'):
                    self.assertNotIn(other, text)
                self.assertNotIn('return fd', self.cmd(*args, '-c8', status=1))
        self.cmd('git', 'config', 'remote.origin.promisor', 'true')
        self.assertNotIn('return fd', self.cmd(*args, status=1))

    def test_related_finds_one_definition_past_a_large_index_and_rejects_duplicate_paths(self):
        args = (sys.executable, ROOT / 'cops.py', '52', '-xr')
        source = self.root / 'src/misc.py'
        source.write_text('def normalize_record(row):\n    return row.strip()\n')
        self.cmd('git', 'add', 'src/misc.py')
        source.write_text('UNSTAGED_OVERRIDE')
        # Thousands of paths, without needing thousands of worktree files.
        filler = self.cmd('git', 'hash-object', '-w', '--stdin', stdin='#' * 4400).strip()
        self.cmd('git', 'update-index', '--index-info',
                 stdin=''.join(f'100644 {filler}\tsrc/item{i}.py\n' for i in range(4100)))
        task = ('Change `normalize_record` so that it handles empty values while preserving the existing '
                'behavior and the public API.')
        (self.root / 'src/normalize_record.py').write_text('# moved to another module\n')
        self.cmd('git', 'add', 'src/normalize_record.py')
        trace = self.root / '.git/index.trace'
        self.env['GIT_TRACE'] = str(trace)
        for request in ('normalize_record', task, task.replace('record`', 'record()`')):
            trace.write_bytes(b'')
            text = self.cmd(*args, request)
            self.assertEqual(trace.read_text().count('ls-files --stage'), 1)
            self.assertIn('@@ src/misc.py', text)
            self.assertIn('return row.strip()', text)
            self.assertNotIn('UNSTAGED_OVERRIDE', text)
            self.assertNotIn('item0.py', text)
            self.assertNotIn('@@ src/normalize_record.py', text)
            self.assertNotIn('moved to another module', text)
        self.cmd('git', 'rm', '--cached', '-q', 'src/normalize_record.py')
        self.assertEqual(self.cmd(*args, task.replace('`', ''), status=1), '')
        self.assertEqual(self.cmd(*args, task + ' Compare `other_record`.', status=1), '')
        self.assertEqual(self.cmd(*args, 'normalize_record', '-c5', status=1), '')
        oid = self.cmd('git', 'rev-parse', ':src/misc.py').strip()
        self.cmd('git', 'update-index', '--index-info', stdin=f'100644 {oid}\tsrc/rival.py\n')
        self.assertEqual(self.cmd(*args, 'normalize_record', status=1), '')

    def ambiguous(self, *args, kind='definitions'):
        proc = subprocess.run([sys.executable, ROOT / 'cops.py', '52', '-xr', *args],
                              capture_output=True, cwd=self.root, env=self.env, timeout=15)
        self.assertEqual((proc.returncode, proc.stdout), (1, b''))
        lines = proc.stderr.splitlines()
        self.assertEqual(lines[:1], [f'multiple indexed {kind} (untrusted paths)'.encode()])
        return lines[1:]

    def test_related_pytest_node_selects_the_indexed_test_with_its_decorators(self):
        path = 'tests/test_foo.py'
        case = ('    @mark.parametrize("key", ["one", "two"])\n'
                '    async def test_save(self, key):\n'
                '        assert save(key)\n')
        src = ('class Other:\n    def test_save(self): pass\n\nclass Group:\n' + case +
               '\ndef test_save():\n    assert ready()\n')
        (self.root / path).write_bytes(src.replace('\n', '\r\n').encode())
        self.cmd('git', 'add', path)
        (self.root / path).write_text('private local edit')
        args = (sys.executable, ROOT / 'cops.py', '52', '-xr')
        node = path + '::Group::test_save'
        expected = self.cmd(*args, '--excerpt', path, 'Group.test_save')
        self.assertIn('Group.test_save L5-7\n' + case, expected)
        for task in (node, 'Fix `' + node + '`', 'FAILED ' + node + '[one - two] - AssertionError',
                     'ERROR ' + node, node.replace('/', '\\')):
            self.assertEqual(self.cmd(*args, task), expected)
        plain = self.cmd(*args, path + '::test_save')
        self.assertIn('test_save L9-10\ndef test_save()', plain)
        self.assertNotIn('self', plain)
        self.assertNotIn('private local edit', plain)
        pinned = self.cmd(*args, '--excerpt', path, 'test_save', node)
        self.assertIn('def test_save(self): pass', pinned)
        self.assertIn('assert ready()', pinned)
        summary = self.cmd(sys.executable, ROOT / 'cops.py', '52', '-sr', node)
        self.assertIn('Python definitions ' + path, summary)
        self.assertNotIn('assert save', summary)

    def test_related_compact_pytest_failure_reads_only_the_failing_test(self):
        path = 'tests/test_foo.py'
        src = 'def test_other(): pass\n\ndef test_fail(key):\n    assert check(key)\n'
        (self.root / path).write_text(src)
        self.cmd('git', 'add', path)
        args = (sys.executable, ROOT / 'cops.py', '52', '-xr')
        node = path + '::test_fail'
        expected = self.cmd(*args, node)
        self.assertIn('def test_fail(key)', expected)
        for line in (node + '[bad input] tests/test_foo.py:4 assert 0 == 1',
                     node + r' src\check.py:3 ValueError: invalid input',
                     'setup ' + node + ' tests/conftest.py:14 RuntimeError: not ready',
                     '2x teardown ' + node + '[one] [two] tests/conftest.py:19 ValueError: late',
                     '  setup ' + node + '[two] RuntimeError: not ready',
                     '  ' + node + '[one] assert False',
                     '  2x ' + node + '[one] [two] AssertionError: assert False'):
            self.assertEqual(self.cmd(*args, '-', stdin=line + '\n'), expected)
        self.assertEqual(self.cmd(*args, node + '_missing tests/test_foo.py:4 assert False', status=1), '')
        mixed = '2x ' + node + '[one] test_other[two] src/check.py:3 assert False'
        self.assertNotEqual(self.cmd(*args, mixed), expected)

    def test_related_pytest_node_does_not_guess_or_leak_other_tests(self):
        path = 'tests/test_foo.py'
        (self.root / path).write_text('def test_a(): pass\ndef test_a(): pass\n'
                                      'def test_b(): test_missing()\nclass Group:\n    def test_c(self): pass\n')
        self.cmd('git', 'add', path)
        args = (sys.executable, ROOT / 'cops.py', '52', '-xr')
        for node in ('test_a', 'Missing::test_c', 'test_c', 'test_missing'):
            self.assertEqual(self.cmd(*args, path + '::' + node, status=1), '')
        self.assertEqual(self.cmd(*args, path + '::test_b', '-c10', status=1), '')
        self.assertEqual(self.cmd(*args, 'missing/test_foo.py::test_b', status=1), '')
        self.assertEqual(self.cmd(*args, 'foo.py::test_b', status=1), '')
        self.cmd('git', 'update-index', '--add', '--cacheinfo', '120000',
                 self.cmd('git', 'rev-parse', ':' + path).strip(), 'tests/test_link.py')
        self.assertEqual(self.cmd(*args, 'tests/test_link.py::test_b', status=1), '')

    def test_related_unittest_name_reads_only_one_indexed_method(self):
        path = 'tests/test_foo.py'
        src = ('class ParseTests:\n    def test_skip(self): pass\n'
               '    @classmethod\n    def setUpClass(cls): pass\n'
               '    def test_parse(self): assert parse()\n')
        (self.root / path).write_text(src)
        self.cmd('git', 'add', path)
        (self.root / path).write_text('private local edit')
        args = (sys.executable, ROOT / 'cops.py', '52', '-xr')
        name = 'test_foo.ParseTests.test_parse'
        selected = self.cmd(*args, name)
        self.assertIn('ParseTests.test_parse L5-5', selected)
        self.assertNotIn('test_skip', selected)
        self.assertEqual(self.cmd(*args, '-', stdin=f'FAIL: test_parse ({name})\n'), selected)
        self.assertEqual(self.cmd(*args, f'test_parse ({name})'), selected)
        self.assertEqual(self.cmd(*args, f'FAIL: test_parse ({name}) [row] (n=2)'), selected)
        setup = self.cmd(*args, 'ERROR: setUpClass (tests.test_foo.ParseTests)')
        self.assertIn('@classmethod\n    def setUpClass', setup)
        (self.root / 'test_foo.py').write_text(src)
        self.cmd('git', 'add', 'test_foo.py')
        self.assertEqual(self.cmd(*args, name, status=1), '')
        self.assertEqual(self.cmd(*args, 'tests.' + name), selected)

    def test_related_test_ids_share_paths_and_require_every_definition(self):
        (self.root / 'tests/test_foo.py').write_text(
            'class Tests:\n    def test_a(self): pass\n    def test_b(self): pass\n    def test_c(self): pass\n')
        (self.root / 'tests/test_other.py').write_text('@mark.slow\ndef test_it(): pass\n')
        self.cmd('git', 'add', 'tests')
        (self.root / 'tests/test_foo.py').write_text('private local edit')
        a, c, other = 'test_foo.Tests.test_a', 'tests/test_foo.py::Tests::test_c', 'tests/test_other.py::test_it'
        args = (sys.executable, ROOT / 'cops.py', '52', '-xr')
        result = self.cmd(*args, c, other, a, c)
        self.assertEqual(result.count('@@ tests/test_foo.py'), 1)
        self.assertLess(result.index('Tests.test_a L2-2'), result.index('Tests.test_c L4-4'))
        self.assertIn('@mark.slow\ndef test_it()', result)
        self.assertNotIn('test_b', result)
        failed = f'FAILED {c}[two words] - assert 1 == 2'
        header = f"FAIL: test_a ({a}) (key='two words')"
        compact = f'{other} tests/test_other.py:2 assert False'
        self.assertEqual(self.cmd(*args, failed, header, compact), result)
        self.assertEqual(self.cmd(*args, '-', stdin=f'{header}\n{failed}\n{compact}\n'), result)
        self.assertEqual(self.cmd(*args, failed, a + '_missing', status=1), '')
        for extra in ((a, c + '_missing'), (a, c, '-c60'), (a, other, '-n1')):
            self.assertEqual(self.cmd(*args, *extra, status=1), '')

    def test_quoted_message_prefers_the_indexed_line_to_a_matching_filename(self):
        args = (sys.executable, ROOT / 'cops.py', '52', '-xr')
        task = 'Fix `read_regex: Pattern.py [a-z] not found`'
        target = self.root / 'src/misc.c'
        message = 'fail("read_regex: Pattern.py [a-z] not found");'
        target.write_bytes(('// before\r\n' * 20 + message + '\r\n' + '// after\r\n' * 20).encode())
        (self.root / 'src/pattern.py').write_text('def read_regex(): pass\n')
        (self.root / 'fix').mkdir()
        (self.root / 'fix/__init__.py').write_text('INCIDENTAL = True\n')
        for path in ('vendor/copy.c', 'tests/copy.c', 'docs/copy.md'):
            (self.root / path).write_bytes(target.read_bytes())
        self.cmd('git', 'add', 'src/misc.c', 'src/pattern.py', 'fix', 'vendor', 'tests', 'docs')
        target.write_text('private local edit')
        for large in (False, True):
            if large:
                oid = self.cmd('git', 'hash-object', '-w', '--stdin', stdin='pass\n').strip()
                self.cmd('git', 'update-index', '--index-info',
                         stdin=''.join(f'100644 {oid}\tsrc/other{i}.py\n' for i in range(300)))
            text = self.cmd(*args, task)
            self.assertIn('@@ src/misc.c (selected lines, partial)\nL15-27\n', text)
            self.assertIn('// before\n' + message + '\n// after', text)
            self.assertNotIn('pattern.py', text)
            self.assertNotIn('INCIDENTAL', text)
            self.assertNotIn('private', text)
            self.assertIn('L21-21\n' + message, self.cmd(*args, task, '-c60'))
            self.assertEqual(self.cmd(*args, task, '-c10', status=1), '')
            self.assertEqual(self.cmd(*args, task.lower(), status=1), '')
        self.assertIn('def read_regex', self.cmd(*args, task + ' in pattern.py'))
        self.assertIn('café = 2', self.cmd(*args, task + ' in project.foo'))
        self.assertIn('def read_regex', self.cmd(*args, task, '--include', 'src/pattern.py'))
        self.cmd('git', 'config', 'remote.origin.promisor', 'true')
        self.assertEqual(self.cmd(*args, task, status=1), '')

    def test_quoted_message_lists_ambiguous_lines_without_attaching_code(self):
        task = 'Explain `café missing`'
        (self.root / 'src/a.py').write_bytes('s = "café missing café missing"\rs = "café missing"'.encode())
        (self.root / 'src/b.py').write_bytes("s = 'café missing'".encode())
        self.cmd('git', 'add', 'src')
        self.assertEqual(self.ambiguous(task, kind='matches'), [b'src/a.py:2', b'src/b.py:1', b'src/a.py:1'])
        self.assertEqual(self.ambiguous('-n1', task, kind='matches'), [b'src/a.py:2', b'+ more'])
        prompt = self.cmd(sys.executable, ROOT / 'cops.py', '52', '--prompt', '-r', task)
        self.assertNotIn('src/a.py', prompt)

    def test_quoted_message_checks_large_indexed_source_for_copies(self):
        task = 'Fix `invalid record length`'
        message = b'fail("invalid record length");\n'
        (self.root / 'src/a.c').write_bytes(message)
        (self.root / 'src/b.c').write_bytes(b'// padding\n' * 40000 + message)
        self.cmd('git', 'add', 'src')
        self.assertEqual(self.ambiguous(task, kind='matches'), [b'src/a.c:1', b'src/b.c:40001'])

    def test_related_reports_conflicting_definitions_without_ranking_one_as_the_answer(self):
        cli = (sys.executable, ROOT / 'cops.py', '52')
        for side in ('left', 'right'):
            (self.root / f'src/{side}.py').write_text(
                f'def normalize_record(row):\n    return "{side}" + row\n')
        self.cmd('git', 'add', 'src/left.py', 'src/right.py')
        (self.root / 'src/right.py').write_text('private unstaged text')
        filler = self.cmd('git', 'hash-object', '-w', '--stdin', stdin='pass\n').strip()
        for count in (40, 300):
            self.cmd('git', 'update-index', '--index-info',
                     stdin=''.join(f'100644 {filler}\tsrc/item{i}.py\n' for i in range(count)))
            with self.subTest(filler=count):
                self.assertEqual(self.ambiguous('normalize_record'), [b'src/left.py:1-2', b'src/right.py:1-2'])
                prompt = self.cmd(*cli, '--prompt', '--related', 'normalize_record')
                self.assertNotIn('def normalize_record', prompt)
                self.assertNotIn('src/left.py', prompt)
        self.assertEqual(self.ambiguous('-n1', 'normalize_record'), [b'src/left.py:1-2', b'+ more'])
        self.assertIn('return "right" + row', self.cmd(*cli, '-x', '--excerpt', 'src/right.py', '1-2'))

    def test_quoted_method_uses_its_owner_despite_misleading_paths(self):
        cli = (sys.executable, ROOT / 'cops.py', '52', '-xr')
        writer = ('class Writer:\n    @(\n        wrap\n    )\n'
                  '    def save_batch(self):\n        return "indexed writer"\n')
        (self.root / 'src/shared.py').write_text(writer.replace('Writer', 'Reader').replace('writer', 'reader') + writer)
        (self.root / 'src/save_batch.py').write_text('MISLEADING = True\n')
        self.cmd('git', 'add', 'src/shared.py', 'src/save_batch.py')
        (self.root / 'src/shared.py').write_text('UNSTAGED\n')
        for task in ('Writer.save_batch', 'Fix `Writer.save_batch`', 'Inspect `Writer.save_batch()`'):
            out = self.cmd(*cli, task)
            self.assertIn('Writer.save_batch L8-12\n' + writer.partition('\n')[2].rstrip(), out)
            for other in ('MISLEADING', 'indexed reader', 'UNSTAGED'):
                self.assertNotIn(other, out)
        self.assertIn('MISLEADING', self.cmd(*cli, '--include', 'src/save_batch.py', task))
        self.assertEqual(self.ambiguous('save_batch'), [b'src/shared.py:2-6', b'src/shared.py:8-12'])
        (self.root / 'src/copy.py').write_text(writer)
        self.cmd('git', 'add', 'src/copy.py')
        self.assertEqual(self.ambiguous(task), [b'src/copy.py:2-6', b'src/shared.py:8-12'])

    def test_quoted_method_distinguishes_private_classes_from_file_names(self):
        (self.root / 'src/writer').mkdir()
        (self.root / 'src/writer/load.py').write_text('def load(): return "path only"\n')
        (self.root / 'src/impl.py').write_text(
            'class Writer:\n    def load(self): return "public"\n'
            'class _Writer:\n    def load(self): return "private"\n')
        (self.root / 'README.md').write_text('Project instructions\n')
        self.cmd('git', 'add', 'src/impl.py', 'src/writer/load.py', 'README.md')
        cli = (sys.executable, ROOT / 'cops.py', '52', '-xr')
        for owner, value in (('Writer', 'public'), ('_Writer', 'private')):
            out = self.cmd(*cli, f'Fix `{owner}.load`')
            self.assertIn(f'def load(self): return "{value}"', out)
            self.assertNotIn('path only', out)
        self.assertEqual(self.cmd(*cli, 'Fix `Unknown.load`', status=1), '')
        self.assertIn('Project instructions', self.cmd(*cli, 'Edit `README.md`'))
        self.assertIn('path only', self.cmd(*cli, 'Edit `src/writer/load.py`'))

    def test_indexed_decorator_keeps_the_opening_line(self):
        name = 'src/other.py'
        source = '@(\n    decorate\n)\ndef dispatch_event(x):\n    return x'
        (self.root / name).write_bytes(source.replace('\n', '\r\n').encode())
        self.cmd('git', 'add', name)
        cli = (sys.executable, ROOT / 'cops.py', '52', '-x')
        for args in (('-r', 'Fix dispatch_event()'), ('--excerpt', name, 'dispatch_event')):
            self.assertIn('dispatch_event L1-5\n' + source, self.cmd(*cli, *args))

    @unittest.skipUnless((ROOT / 'build/grammars').is_dir(), 'make parsers for C++')
    def test_quoted_method_uses_qualified_cpp_definitions(self):
        (self.root / 'src/dispatch.cpp').write_text(
            'void Reader::writeChunk(int x) { read(x); }\nvoid Writer::writeChunk(int x) { store(x); }\n')
        self.cmd('git', 'add', 'src/dispatch.cpp')
        cli = (sys.executable, ROOT / 'cops.py', '52', '-xr')
        out = self.cmd(*cli, 'Check `Writer::writeChunk`')
        self.assertIn('void Writer::writeChunk(int x) { store(x); }', out)
        self.assertNotIn('read(x)', out)

    @unittest.skipUnless((ROOT / 'build/grammars').is_dir(), 'make parsers for C++')
    def test_cpp_header_with_an_unrelated_macro_error(self):
        path = self.root / 'src/detail.h'
        method = '  auto size() const -> int {\n    return count;\n  }\n'
        path.write_text('template<class T>\nclass Box {\n' + method + '};\nMACRO(type, name) { ??? }\n')
        self.cmd('git', 'add', 'src/detail.h')
        path.write_text('private working edit\n')
        out = self.cmd(sys.executable, ROOT / 'cops.py', '52', '-xr', 'Box::size')
        self.assertIn('@@ src/detail.h (selected lines, partial)\nL3-5\n' + method, out)
        self.assertNotIn('MACRO', out)

    @unittest.skipUnless((ROOT / 'build/grammars').is_dir(), 'make parsers for C++')
    def test_cpp_annotation_recovery_keeps_the_original_declaration(self):
        method = '  static DEMO_CONSTEXPR20 void reset() {\n    clear();\n  }\n'
        (self.root / 'src/ops.h').write_text('class Box {\n' + method + '};\n')
        self.cmd('git', 'add', 'src/ops.h')
        out = self.cmd(sys.executable, ROOT / 'cops.py', '52', '-xr', 'Box::reset')
        self.assertIn('L2-4\n' + method, out)

    def test_ambiguous_methods_in_one_file_and_long_candidate_lists(self):
        body = ''.join(f'class {name}:\n    def save_batch(self): pass\n' for name in ('One', 'Two'))
        (self.root / 'src/common.py').write_text(body)
        self.cmd('git', 'add', 'src/common.py')
        self.assertEqual(self.ambiguous('save_batch'), [b'src/common.py:2-2', b'src/common.py:4-4'])
        oid = self.cmd('git', 'rev-parse', ':src/common.py').strip()
        self.cmd('git', 'update-index', '--index-info',
                 stdin=''.join(f'100644 {oid}\tsrc/{i}_{"x" * 116}.py\n' for i in range(20)))
        locations = self.ambiguous('-n80', 'save_batch')
        self.assertEqual(locations[-1], b'+ more')
        self.assertLessEqual(sum(len(s) + 1 for s in locations[:-1]), 2048)

    def test_related_counts_copies_against_the_matched_source_budget(self):
        name = 'normalize_record'
        match = self.cmd('git', 'hash-object', '-w', '--stdin', stdin='# normalize_record\n' * 18000).strip()
        (self.root / 'src/misc.py').write_text('def normalize_record(row): return row.strip()\n')
        self.cmd('git', 'add', 'src/misc.py')
        self.cmd('git', 'update-index', '--index-info',
                 stdin=''.join(f'100644 {match}\tsrc/item{i}.py\n' for i in range(60)))
        self.assertEqual(self.cmd(sys.executable, ROOT / 'cops.py', '52', '-xr', name, status=1), '')

    def test_related_rejects_an_oversize_index_before_reading_blob_contents(self):
        filler = self.cmd('git', 'hash-object', '-w', '--stdin', stdin='#' * 300000).strip()
        self.cmd('git', 'update-index', '--index-info',
                 stdin=''.join(f'100644 {filler}\tsrc/item{i}.py\n' for i in range(500)))
        trace = self.root / 'git.trace'
        self.env['GIT_TRACE'] = str(trace)
        self.assertEqual(self.cmd(sys.executable, ROOT / 'cops.py', '52', '-xr', 'saveBatch', status=1), '')
        log = trace.read_text()
        self.assertIn('cat-file --batch-check', log)
        self.assertNotRegex(log, r'cat-file --batch(?!-)')

    def test_related_finds_one_exact_identifier_across_languages(self):
        padding = '// other\r\n' * 60
        source = padding + 'int saveBatch(void) { return 2; }\r\n' + padding
        (self.root / 'src/hidden.c').write_bytes(source.encode())
        (self.root / 'src/ignore.c').write_text('int saveBatchLazy(void) { return 0; }\n')
        self.cmd('git', 'add', 'src/hidden.c', 'src/ignore.c')
        args = (sys.executable, ROOT / 'cops.py', '52', '-xr', 'saveBatch')
        text = self.cmd(*args)
        self.assertIn('@@ src/hidden.c (selected lines, partial)', text)
        self.assertIn('int saveBatch(void)', text)
        self.assertNotIn('// other\n' * 30, text)
        (self.root / 'src/duplicate.c').write_bytes(source.encode())
        self.cmd('git', 'add', 'src/duplicate.c')
        self.cmd(*args, status=1)

    @unittest.skipUnless((ROOT / 'build/grammars').is_dir(), 'make parsers for C and C++')
    def test_related_selects_the_indexed_definition_despite_calls_and_comments(self):
        for extension, name, definition in (
            ('inc', 'flush_packets', 'static void flush_packets(void) {\r\n    drain();\r\n}'),
            ('cpp', 'writeChunk', 'template<typename T>\r\nvoid Writer::writeChunk(/* ); */ T x) { store(x); }'),
        ):
            with self.subTest(extension=extension):
                path = f'src/hidden.{extension}'
                target = self.root / path
                source = f'// {name}()\r\n{definition}\r\nvoid caller() {{ {name}(); }}\r\n'
                target.write_bytes(source.encode())
                (self.root / 'src/other.c').write_text(f'void {name}(void);\nvoid other(void) {{ {name}(); }}\n')
                self.cmd('git', 'add', path, 'src/other.c')
                target.write_text('unstaged')
                args = (sys.executable, ROOT / 'cops.py', '52', '-xr', name)
                text = self.cmd(*args)
                self.assertIn(f'@@ {path} (selected lines, partial)', text)
                self.assertIn(definition.replace('\r\n', '\n'), text)
                for omitted in ('other.c', 'caller', 'unstaged', '// '):
                    self.assertNotIn(omitted, text)
                self.assertEqual(self.cmd(*args, '-c8', status=1), '')
                (self.root / 'src/rival.py').write_text(f'def {name}(): pass\n')
                self.cmd('git', 'add', 'src/rival.py')
                self.assertEqual(self.cmd(*args, status=1), '')

    @unittest.skipUnless((ROOT / 'build/grammars').is_dir(), 'make parsers for C')
    def test_related_accepts_a_macro_in_a_bounded_function_only(self):
        args = (sys.executable, ROOT / 'cops.py', '52', '-xr', 'foldEntries')
        source = 'int foldEntries(int n) {\n  EACH(row, n) { ++row; }\n  return n;\n}\n'
        target = self.root / 'src/hidden.c'
        (self.root / 'src/caller.c').write_text('int call(void) { return foldEntries(2); }\n')
        self.cmd('git', 'add', 'src/caller.c')
        for broken in (source[:-2], source.replace('int n)', 'int n')):
            target.write_text(broken)
            self.cmd('git', 'add', 'src/hidden.c')
            self.assertEqual(self.cmd(*args, status=1), '')
        target.write_text(source + 'int unrelated;\n')
        self.cmd('git', 'add', 'src/hidden.c')
        text = self.cmd(*args)
        self.assertIn('L1-4\n' + source, text)
        self.assertNotIn('unrelated', text)

    def test_related_guide_finds_quoted_command_in_long_reference(self):
        guide = ('start\n' * 3000 + '- `tool count --all` includes all files.\n' + 'more\n' * 500)
        (self.root / 'docs/foo.md').write_bytes(guide.encode())
        self.cmd('git', 'add', 'docs/foo.md')
        task = 'Explain `tool count --all` in docs/foo.md'
        text = self.cmd(sys.executable, ROOT / 'cops.py', '52', '--prompt', '--related', task, '-c100')
        self.assertIn('L3001-3001\n- `tool count --all` includes all files.', text)
        self.assertNotIn('start\n' * 5, text)

    def test_short_request_favors_distinctive_terms_over_repeated_boilerplate(self):
        boilerplate = '# support records and preserve field values\n'
        names = [f'src/item{n}.py' for n in range(8)]
        for name in names:
            (self.root / name).write_bytes((boilerplate * 36).encode())
        target = ('# other code\n' * 90 + 'def read_delimited_archive(archive):\n'
                  '    return archive.delimited_records()\n' + '# unrelated\n' * 100)
        (self.root / 'src/store.py').write_bytes(target.encode())
        self.cmd('git', 'add', 'src/store.py', *names)
        task = 'Support delimited archive records and preserve field values'
        prompt = self.cmd(sys.executable, ROOT / 'cops.py', '52', '--prompt', '--related', task)
        self.assertIn('return archive.delimited_records()', prompt)
        self.assertNotIn(boilerplate, prompt)
        self.assertNotIn('# unrelated\n' * 50, prompt)

    def test_related_skips_incidental_benchmark_names_but_accepts_explicit_paths(self):
        (self.root / 'benchmarks').mkdir()
        (self.root / 'benchmarks/check.py').write_bytes(b'benchmark_marker = 17\n')
        self.cmd('git', 'add', 'benchmarks/check.py')
        args = (sys.executable, ROOT / 'cops.py', '52', '--prompt', '--related')
        self.assertNotIn('benchmark_marker', self.cmd(*args, 'Check the fixture.'))
        self.assertIn('benchmark_marker', self.cmd(*args, 'Update benchmarks/check.py'))
        self.assertIn('benchmark_marker', self.cmd(*args, 'Update check.py'))

    def test_related_stops_after_the_match_when_no_definition_is_named(self):
        task = ('Validate nested records during import and retain the current command options. '
                'Add regression tests for nested records validation.')
        text = ('// nested records validation\n' * 63 + 'int last_match = 1; // nested records validation\n' +
                '// spacing\n' * 32 + 'int unrelated = 2;\n' + '// spacing\n' * 600)
        (self.root / 'src/read.c').write_bytes(text.encode())
        self.cmd('git', 'add', 'src/read.c')
        prompt = self.cmd(sys.executable, ROOT / 'cops.py', '52', '--prompt', '--related', task)
        self.assertIn('int last_match = 1;', prompt)
        self.assertNotIn('int unrelated = 2;', prompt)

    def test_related_keeps_the_matching_window_when_a_definition_is_far_away(self):
        terms = 'nested records validation'
        anchor = ('// ' + terms + '\n') * 30
        (self.root / 'src/app.c').write_bytes((
            anchor + 'int anchor = 20;\n' + '// padding\n' * 530 + 'int validate_records(void) { return 19; }\n'
        ).encode())
        (self.root / 'src/client.c').write_bytes((anchor + 'void call() { validate_records(); }\n').encode())
        self.cmd('git', 'add', 'src/app.c', 'src/client.c')
        task = 'Preserve nested records validation during import processing with error handling. ' \
               'Retain current command options and include tests for nested records validation.'
        prompt = self.cmd(sys.executable, ROOT / 'cops.py', '52', '--prompt', '--related', task)
        self.assertIn('int anchor = 20;', prompt)
        self.assertIn('return 19;', prompt)
        self.assertNotIn('// padding\n' * 100, prompt)

    def test_related_trims_whole_modules_after_import_selection_and_respects_pins(self):
        source = self.root / 'src/project'
        (source / 'dispatch.py').write_bytes(
            b'from .support import helper\ndef publish(): return helper()\n' + b'# extra\n' * 850)
        (source / 'support.py').write_bytes(b'def helper(): return "implementation"\n' + b'# extra\n' * 850)
        self.cmd('git', 'add', 'src/project')
        args = (sys.executable, ROOT / 'cops.py', '52', '--prompt', '--related', 'project.dispatch.publish')
        text = self.cmd(*args)
        self.assertIn('def publish(): return helper()', text)
        self.assertIn('@@ src/project/support.py (Python outline, partial)', text)
        self.assertNotIn('# extra', text)
        pinned = self.cmd(*args, '--include', 'src/project/support.py')
        self.assertIn('return "implementation"', pinned)
        self.assertIn('# extra', pinned)

    @unittest.skipUnless((ROOT / 'build/grammars').is_dir(), 'make parsers for C++')
    def test_cpp_excerpt_selects_indexed_overloads_and_merges_line_ranges(self):
        name = 'src/detail.h'
        source = ('// preface\nnamespace io {\n'
                  'struct Reader { void close() {} };\n'
                  'struct Writer {\n    void close(int code) { emit(code); }\n'
                  '    void close() { emit(0); }\n};\n'
                  'void caller() { Writer().close(); }\n}\n')
        (self.root / name).write_bytes(source.replace('\n', '\r\n').encode())
        self.cmd('git', 'add', name)
        (self.root / name).write_text('private local edit')
        args = (sys.executable, ROOT / 'cops.py', '52', '-x', '--excerpt', name)
        for term in ('Writer::close', 'io.Writer.close'):
            out = self.cmd(*args, term, '--excerpt', name, '1,5')
            self.assertIn('L1-1\n// preface\nL5-6\n    void close(int code)', out)
            self.assertEqual(out.count('emit('), 2)
            for unwanted in ('Reader', 'caller', 'local edit'):
                self.assertNotIn(unwanted, out)
        self.assertIn('Reader', self.cmd(*args, 'close'))
        for term in ('emit', 'Reader::open', 'Writer=', 'Writer.close*'):
            self.assertEqual(self.cmd(*args, '1', '--excerpt', name, term, status=2), '')
        self.assertEqual(self.cmd(*args, 'Writer.close', '-c20', status=2), '')

    @unittest.skipUnless((ROOT / 'build/grammars').is_dir(), 'make parsers for source excerpts')
    def test_related_excerpts_require_a_complete_named_definition(self):
        for name, term, definition in (
                ('a.c', 'write_log', 'int write_log(void) { return 1; }'),
                ('a.ts', 'writeLog', 'export const writeLog = () => 2;'),
                ('a.go', 'Log.Write', 'func (l *Log) Write() int { return 3 }'),
                ('a.rs', 'write_log', 'pub fn write_log() -> i32 { 4 }')):
            with self.subTest(path=name):
                (self.root / name).write_bytes(('// skip\n' + definition + '\n// skip\n').encode())
                self.cmd('git', 'add', name)
                out = self.cmd(sys.executable, ROOT / 'cops.py', '52', '-x', '--excerpt', name, term)
                self.assertIn('L2-2\n' + definition, out)
                self.assertNotIn('// skip', out)
        (self.root / 'a.c').write_text('void bad(void) {\n    broken();\n')
        self.cmd('git', 'add', 'a.c')
        self.assertEqual(self.cmd(sys.executable, ROOT / 'cops.py', '52', '-x', '--excerpt', 'a.c', 'bad',
                                  status=2), '')

    def test_excerpt_selects_module_assignments_in_source_order(self):
        name = 'src/project/foo.py'
        body = ('LIMIT: int = (\n    34\n)\n'
                'def unrelated():\n    LOCAL=9\n    return "MISSING=1"\n'
                'class Config:\n    LIMIT = 88\n'
                'def read(): return LIMIT\nLIMIT = 45\n')
        (self.root / name).write_bytes(body.replace('\n', '\r\n').encode())
        self.cmd('git', 'add', name)
        (self.root / name).write_text('LIMIT = "unstaged"\n')
        args = (sys.executable, ROOT / 'cops.py', '52', '-x', '--excerpt', name)
        out = self.cmd(*args, 'LIMIT=', '--excerpt', name, 'read')
        self.assertIn('LIMIT= L1-3\nLIMIT: int = (\n    34\n)', out)
        self.assertIn('read L9-9\ndef read(): return LIMIT\nLIMIT= L10-10\nLIMIT = 45', out)
        for omitted in ('unstaged', 'unrelated', '88'):
            self.assertNotIn(omitted, out)
        for other in ('LOCAL=', 'MISSING=', 'limit=', 'Config.LIMIT=', 'LIMIT=='):
            self.assertEqual(self.cmd(*args, 'LIMIT=', '--excerpt', name, other, status=2), '')
        self.assertEqual(self.cmd(*args, 'LIMIT=', '-c8', status=2), '')

    def test_export_task_uses_indexed_package_and_requested_imports(self):
        source = self.root / 'src/project'
        (source / '__init__.py').write_bytes(
            b'from .reader import read\nfrom .old import decode\n__all__ = ["read", "decode"]\n')
        (source / 'reader.py').write_bytes(b'def read(): return "requested source"\n')
        (source / 'old.py').write_bytes(b'from .parser import load\ndef decode(): return load()\n')
        (source / 'parser.py').write_bytes(b'def load(): return "parser internals"\n')
        (source / 'cli.py').write_bytes(b'from .old import decode\nprint(decode())\n')
        (self.root / 'tests/conftest.py').write_bytes(b'FIXTURE = 1\n')
        self.cmd('git', 'add', 'src/project', 'tests/conftest.py')
        (source / '__init__.py').write_text('private edit')
        task = 'Add src/project/new.py to project.__all__, mirror project.read and update the CLI.'
        args = (sys.executable, ROOT / 'cops.py', '52', '-xr', task)
        out = self.cmd(*args)
        for wanted in ('__all__ = ["read", "decode"]', 'requested source', 'print(decode())', 'FIXTURE'):
            self.assertIn(wanted, out)
        for omitted in ('private edit', 'def decode()', 'parser internals'):
            self.assertNotIn(omitted, out)
        self.assertIn('def decode()', self.cmd(*args, '--include', 'src/project/old.py'))

    def test_export_list_survives_a_large_package_and_a_tight_budget(self):
        name = 'src/project/__init__.py'
        (self.root / name).write_bytes(
            b'def unrelated(): pass\n' + b'# details\n' * 1800 + b'__all__ = [\n    "run",\n]\n')
        self.cmd('git', 'add', name)
        args = (sys.executable, ROOT / 'cops.py', '52', '-xr', 'Add exports to project in __all__')
        prompt = self.cmd(*args, '-c80')
        self.assertIn('__all__= L1802-1804\n__all__ = [\n    "run",\n]', prompt)
        self.assertNotIn('unrelated', prompt)
        self.assertNotIn('__all__ = [', self.cmd(*args, '-c20'))
        self.assertIn('# details', self.cmd(*args, '--include', name, '-c20000'))

    def test_filename_does_not_request_constructors_or_extension_matches(self):
        name = 'src/project/__init__.py'
        (self.root / name).write_bytes(
            b'__all__ = ["Client"]\nclass Client:\n    def __init__(self):\n        pass\n'
            + b'        # details\n' * 1100)
        (self.root / 'py_unrelated.py').write_bytes(b'unrelated = 42\n')
        self.cmd('git', 'add', name, 'py_unrelated.py')
        args = (sys.executable, ROOT / 'cops.py', '52', '-xr', '-c100')
        for path in (name, name.replace('/', '\\')):
            prompt = self.cmd(*args, 'Edit __all__ in ' + path)
            self.assertIn('__all__ = ["Client"]', prompt)
            self.assertNotIn('py_unrelated', prompt)
            self.assertNotIn('def __init__', prompt)

    def test_nested_package_export_precedes_the_parent_package(self):
        parent = self.root / 'src/project'
        (parent / '__init__.py').write_text('__all__ = ["unused_parent_export"]\n')
        (parent / 'io').mkdir()
        name = 'src/project/io/__init__.py'
        (self.root / name).write_text('__all__ = ["chosen"]\n')
        self.cmd('git', 'add', 'src/project')
        out = self.cmd(sys.executable, ROOT / 'cops.py', '52', '-xr', '-c40', 'Edit __all__ in ' + name)
        self.assertIn('__all__ = ["chosen"]', out)
        self.assertNotIn('unused_parent_export', out)

    def test_excerpt_prefers_named_declarations_and_keeps_decorators(self):
        name = 'src/project/stream.py'
        source = ('class Writer:\n'
                  '    @final\n    async def close(self):\n        await self.flush()\n'
                  '    def flush(self):\n        return write(atomic=True)\n'
                  'def unrelated():\n    return handle.close()\n'
                  'def not_a_match():\n    return atomically()\n' + '# ignored\n' * 3000)
        (self.root / name).write_bytes(source.encode())
        self.cmd('git', 'add', name)
        (self.root / name).write_bytes(b'private local edit')
        command = (sys.executable, ROOT / 'cops.py', '52', '--prompt', 'task', '-n1', '-c200',
                   '--excerpt', name, 'Writer.close', '--excerpt', name, 'atomic')
        out = self.cmd(*command, '--excerpt', name, 'close')
        self.assertIn('@@ ' + name + ' (Python definitions, partial)', out)
        self.assertIn('Writer.close L2-4\n    @final\n    async def close(self):\n        await self.flush()', out)
        self.assertIn('Writer.flush L5-6\n    def flush(self):\n        return write(atomic=True)', out)
        self.assertEqual(out.count('async def close'), 1)
        for unused in ('class Writer:', 'unrelated', 'not_a_match', 'ignored', 'private'):
            self.assertNotIn(unused, out)
        whole = self.cmd(*command, '--excerpt', name, 'Writer')
        self.assertIn('Writer L1-6\nclass Writer:', whole)
        self.assertEqual(whole.count('def flush(self)'), 1)
        for extra in (('-c30',), ('--excerpt', name, 'missing'), ('--include', name)):
            self.assertEqual(self.cmd(*command, *extra, status=2), '')

    def test_line_excerpts_merge_repeats_tails_and_python_ranges(self):
        name = 'src/log.inc'
        (self.root / name).write_bytes(b'first\r\nsecond\r\nthird\r\nunused\r\nfifth\r\nlast')
        (self.root / 'part.py').write_bytes(b'from math import ceil\ndef grow(x):\n    return ceil(x)\n')
        self.cmd('git', 'add', name, 'part.py')
        (self.root / name).write_bytes(b'private content')
        args = (sys.executable, ROOT / 'cops.py', '52', '--prompt', 'task', '--excerpt', name)
        out = self.cmd(*args, '2-3,1-2,5', '--excerpt', name, '-2',
                       '--excerpt', 'part.py', 'grow', '--excerpt', 'part.py', '1-2')
        self.assertIn('@@ src/log.inc (selected lines, partial)\nL1-3\nfirst\nsecond\nthird\nL5-6\nfifth\nlast', out)
        self.assertIn('L1-3\nfrom math import ceil\ndef grow(x):\n    return ceil(x)', out)
        self.assertEqual(out.count('def grow'), 1)
        self.assertNotIn('unused', out)
        self.assertNotIn('private content', out)
        for spec in ('1-3,7', 'o', '0', '-7', '', '4-2', '1-', '1,,2', '9' * 100):
            self.assertEqual(self.cmd(*args, spec, status=2), '')
        self.assertEqual(self.cmd(*args, '1-3', '-c5', status=2), '')

    def test_excerpt_rejects_missing_invalid_or_non_source_requests(self):
        for name, data in [('invalid.py', b'def broken('), ('binary.py', b'\0'), ('encoding.py', b'\xff')]:
            (self.root / name).write_bytes(data)
            self.cmd('git', 'add', name)
        command = (sys.executable, ROOT / 'cops.py', '52', 'task', '--excerpt')
        self.cmd(*command, 'src/project/foo.py', 'unused', status=2)
        for name in ('invalid.py', 'binary.py', 'encoding.py', 'foo.py', 'docs/foo.md'):
            self.assertEqual(self.cmd(*command, name, 'foo', '--prompt', status=2), '')
        for term in ('a.*', '2:1'):
            self.assertEqual(self.cmd(*command, 'src/project/foo.py', term, '--prompt', status=2), '')

    def test_include_prioritizes_exact_indexed_text_without_shortening(self):
        text = 'def test_large():\n' + '    pass\n' * 120
        (self.root / 'tests/test_other.py').write_bytes(text.encode())
        self.cmd('git', 'add', 'tests/test_other.py')
        args = ('--include', 'tests/test_other.py', '--include', 'src/project/foo.py', '-n2')
        paths = self.cli('project.foo', *args)
        self.assertEqual(paths['searched'], ['src/project/foo.py', 'tests/test_other.py'])
        self.assertEqual(paths['files'], [])
        command = (sys.executable, ROOT / 'cops.py', '52', '--prompt', '--compact', 'foo', *args)
        prompt = self.cmd(*command, '-c' + str(len(text) + 9))
        self.assertIn('@@ tests/test_other.py\n' + text, prompt)
        self.assertIn('café = 2', prompt)
        self.assertNotIn('private', prompt)
        self.assertEqual(self.cmd(*command, '-c' + str(len(text) + 8), status=2), '')
        self.assertEqual(self.cmd(*command, '-n1', status=2), '')

    def test_explicit_compact_requests_only_attach_additional_qualified_matches(self):
        (self.root / 'check.py').write_bytes(b'unrelated = 42\n')
        (self.root / 'check_release.py').write_bytes(b'another = 99\n')
        self.cmd('git', 'add', 'check.py', 'check_release.py')
        args = (sys.executable, ROOT / 'cops.py', '52', '--prompt', '--compact')
        for pin in (('--include', 'src/project/foo.py'), ('--excerpt', 'src/project/foo.py', '1')):
            prompt = self.cmd(*args, *pin, 'Check the result')
            self.assertIn('café = 2', prompt)
            self.assertIn('check.py', prompt)
            self.assertNotIn('unrelated = 42', prompt)
            self.assertNotIn('another = 99', prompt)
            self.assertIn('unrelated = 42', self.cmd(*args, *pin, 'Update check.py too'))

    def test_platform_relative_paths_select_one_indexed_file(self):
        path = 'src/project/foo.py'
        native = os.path.join('.', 'src', 'project', 'foo.py')
        args = (sys.executable, ROOT / 'cops.py', '52', '--prompt', 'task', '-n1')
        text = self.cmd(*args, '--include', native, '--include', path)
        self.assertEqual(text.count('@@ ' + path), 1)
        self.assertIn('café = 2', text)
        self.assertNotIn('private local edit', text)
        excerpt = self.cmd(*args, '--excerpt', native, '1', '--excerpt', path, '1')
        self.assertEqual(excerpt.count('L1-1\ncafé = 2'), 1)
        self.cmd(*args, '--excerpt', native, '1', '--include', path, status=2)
        self.cmd(*args, '--include', 'src/../' + path, status=2)

    def test_known_files_limit_the_index_read_without_filtering_task_matches(self):
        name = 'src/config[1].py'
        (self.root / name).write_bytes(b'LIMIT = 8\n')
        self.cmd('git', 'add', name)
        trace = self.root / 'index.trace'
        self.env['GIT_TRACE'] = str(trace)
        args = (sys.executable, ROOT / 'cops.py', '52', '-x', '--excerpt', name, 'LIMIT=')
        self.assertIn('LIMIT = 8', self.cmd(*args))
        log = trace.read_text()
        self.assertEqual(log.count('cat-file --batch-command'), 1)
        listing = next(line for line in log.splitlines() if 'ls-files --stage' in line)
        self.assertIn(name, listing)
        self.assertIn('café = 2', self.cmd(*args, 'project.foo'))

    def test_include_rejects_binary_untracked_and_missing_files(self):
        for name in ('project/foo.c', 'foo.py', 'no-such-file'):
            self.assertEqual(self.cmd(sys.executable, ROOT / 'cops.py', '52', '--prompt', '--include',
                                      name, 'foo', status=2), '')

    @unittest.skipIf(os.name == 'nt', 'creating symlinks may need privileges')
    def test_symlinks_and_unmerged_working_copy(self):
        (self.root / 'foo.rs').symlink_to('foo.pem')
        self.cmd('git', 'add', 'foo.rs')
        (self.root / 'alias.py').symlink_to('src/project/foo.py')
        self.cmd('git', 'add', 'alias.py')
        self.cmd(sys.executable, ROOT / 'cops.py', '52', '--prompt', '--excerpt', 'alias.py', 'foo',
                 'foo', status=2)
        data = self.cli('foo', '-c200')
        self.assertNotIn('foo.rs', data['searched'])
        self.assertNotIn('private', str(data))
        self.assertEqual(self.cmd(sys.executable, ROOT / 'cops.py', '52', '--prompt', '--include',
                                  'foo.rs', 'foo', status=2), '')

    def test_bounds(self):
        for args in [('-c100001', 'foo'), ('-n101', 'foo'), ('-',)]:
            self.assertEqual(self.cmd(sys.executable, ROOT / 'cops.py', '552', *args,
                                      stdin='x' * 65537, status=2), '')

    def test_late_matches_outrank_early_entries_across_index_blocks(self):
        oid = self.cmd('git', 'rev-parse', ':src/project/foo.py').strip()
        entries = [f'aaa/test_thing_{i}.py' for i in range(4000)]
        entries.extend(['zzz/thing/__init__.py', 'zzz/thing.py', 'zzz/test-thing.py'])
        records = ''.join(f'100644 {oid}\t{path}\0' for path in sorted(entries))
        self.cmd('git', 'update-index', '-z', '--index-info', stdin=records)
        result = self.cli('zzz.thing', '-n3', '-c9')
        self.assertTrue(result['more'])
        self.assertEqual(result['searched'][:2], ['zzz/thing.py', 'zzz/thing/__init__.py'])
        self.assertEqual(result['files'], [{'path': 'zzz/thing.py', 'text': 'café = 2\n'}])

    def test_failed_index_listing_does_not_print_a_partial_prompt(self):
        self.env['GIT_DIR'] = str(self.root / 'absent')
        output = self.cmd(sys.executable, ROOT / 'cops.py', '52', '--prompt', 'foo', status=2)
        self.assertEqual(output, '')

    def test_incomplete_git_reply_preserves_existing_save_and_produces_no_prompt(self):
        from unittest.mock import patch
        from cops_review import cat_files

        def truncated(root, option, keys, **kwargs):
            data = cat_files(root, option, keys, **kwargs)
            return data[:-3] if option == '--batch' else data

        save = self.root / 'previous'
        save.write_text('unchanged')
        with patch('cops_review.cat_files', truncated):
            for flags in [('--save', str(save)), ('--prompt',)]:
                self.assertEqual(self.cmd(sys.executable, ROOT / 'cops.py', '52', *flags,
                                          '-c100', 'project.foo', status=2), '')
                self.assertEqual(save.read_text(), 'unchanged')

    def test_missing_object_preserves_existing_save_and_produces_no_prompt(self):
        oid = self.cmd('git', 'rev-parse', ':src/project/foo.py').strip()
        self.cmd('git', 'update-index', '--add', '--cacheinfo', '100644,' + '1' * len(oid) + ',badfile.py')
        save = self.root / 'previous'
        save.write_text('unchanged')
        for flags in [('--save', str(save)), ('--prompt',)]:
            self.assertEqual(self.cmd(sys.executable, ROOT / 'cops.py', '52', *flags, '-c100',
                                      'foo', 'badfile', status=2), '')
            self.assertEqual(save.read_text(), 'unchanged')
