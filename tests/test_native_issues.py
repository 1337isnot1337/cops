"""Compare GitHub view projections with the Python CLI against a recording gh fixture."""
import base64
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / 'build/cops'
FIELDS = ('body', 'title', 'state', 'labels', 'assignees', 'dates')
DATES = ('createdAt', 'updatedAt', 'closedAt')
VIEWS = (61, 62, 68, *range(70, 77), 78, 79, 80, 81, 83, 90, 91, 92, 98, 99, 150, 151)


@unittest.skipUnless(BINARY.is_file(), 'build the native CLI with make')
class NativeIssueTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ids = subprocess.check_output([BINARY, '--native-ids'], text=True).split()
        if '70' not in ids:
            raise unittest.SkipTest('native issue reads need Jansson')
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.base = Path(temp.name)
        cls.bin = cls.base / 'bin'
        cls.bin.mkdir()
        for name, target in [('reference', ROOT / 'cops.py'), ('native', BINARY)]:
            dest = cls.base / name
            dest.mkdir()
            for alias in ['c', *(str(i + offset) for i in VIEWS for offset in (0, 500))]:
                (dest / alias).symlink_to(target)
        fake = cls.bin / 'gh'
        fake.write_text("""#!/bin/sh
printf '%s\\0' "$PWD" "$GH_REPO" "$GH_HOST" "$@" >> "$GH_FIXTURE/calls"
/bin/cat "$GH_FIXTURE/out"
/bin/cat "$GH_FIXTURE/err" >&2
exit "$GH_EXIT"
""")
        fake.chmod(0o755)

    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=self.base)
        self.addCleanup(temp.cleanup)
        self.fixture = Path(temp.name)
        (self.fixture / 'err').write_bytes(b'')
        (self.fixture / 'out').write_bytes(b'')
        self.env = dict(os.environ, GH_FIXTURE=str(self.fixture), GH_REPO='cloud/acme',
                        GH_HOST='example.test', GH_EXIT='0', XDG_STATE_HOME=str(self.fixture/'state'))

    def response(self, data):
        (self.fixture / 'out').write_text(json.dumps(data))

    def invoke(self, engine, argv, *, standalone=False):
        log = self.fixture / 'calls'
        log.write_bytes(b'')
        path = str(self.bin) if standalone else f"{self.bin}:{os.environ['PATH']}"
        result = subprocess.run([self.base/engine/argv[0], *argv[1:]], env=dict(self.env, PATH=path),
                                cwd=self.fixture, capture_output=True)
        calls = log.read_bytes().split(b'\0')[:-1]
        return (result.returncode, result.stdout, result.stderr), calls

    def compare(self, argv, fields, *, repo=None, standalone=True, domain='issue'):
        expected, calls = self.invoke('reference', argv)
        actual, native_calls = self.invoke('native', argv, standalone=standalone)
        self.assertEqual(actual, expected, argv)
        self.assertEqual(native_calls, calls)
        gh_args = [str(self.fixture), 'cloud/acme', 'example.test', domain, 'view', '42']
        if repo is not None:
            gh_args += ['-R', repo]
        gh_args += ['--json', fields]
        self.assertEqual(calls, list(map(os.fsencode, gh_args)))
        return actual

    def test_named_and_numeric_without_python(self):
        values = ['café\r\nbody\n', '', 'OPEN', [{'name': 'a\tb\\c'}, {'name': 'γ\r\nδ'}],
                  [{'login': 'first'}, {'login': 'second'}]]
        for index, field in enumerate(FIELDS):
            self.response(dict(zip(DATES, ['created', 'updated', None])) if field == 'dates'
                          else {field: values[index]})
            fields = ','.join(DATES) if field == 'dates' else field
            repo = "example.test/team/repo;literal"
            with self.subTest(field=field):
                self.compare([str(70 + index), '42'], fields)
                self.compare([str(570 + index), '--repo', repo, '+0042'], fields, repo=repo)
                self.compare(['c', '--json', 'issue', field, '42', '-R' + repo], fields, repo=repo)
                self.compare(['c', str(70 + index), '--repo=' + repo, '--json', '42'], fields, repo=repo)

    def test_empty_arrays_null_and_closed_issue(self):
        for field, value, op in [('labels', [], 73), ('assignees', [], 74), ('body', None, 70)]:
            self.response({field: value})
            for offset in (0, 500):
                with self.subTest(field=field, offset=offset):
                    result = self.compare([str(op + offset), '42'], field)
                    self.assertEqual(result[0], int(value is None))
        self.response(dict(zip(DATES, ['a', 'b', 'c'])))
        self.assertEqual(self.compare(['75', '42'], ','.join(DATES))[1], b'a\tb\tc\n')

    def test_run_and_pull_request_views_without_python(self):
        jobs = [
            dict(name='test\\code\tγ', status='completed', conclusion='failure', steps=[
                dict(name='setup\r\n', number=1, status='completed', conclusion='success', ignored=3),
                dict(name='build', number=2, status='completed', conclusion='failure')]),
            dict(name='publish', status='queued', conclusion=None, steps=None),
        ]
        for code, row in [
            (80, dict(status='in_progress', conclusion=None)),
            (81, dict(jobs=jobs)), (83, dict(jobs=jobs)), (81, dict(jobs=[])), (83, dict(jobs=[])),
            (90, dict(body='patch\nnotes\n')), (91, dict(headRefOid='ab' * 20)),
            (92, dict(baseRefName='mañana', headRefName='feature\\β')),
            (98, dict(state='OPEN', headRefOid=None, mergeCommit=None, url='https://example.test')),
            (98, dict(state='MERGED', headRefOid='b', mergeCommit={'oid': 'c'}, url='example.test')),
            (99, dict(mergeCommit=None)), (99, dict(mergeCommit={})), (99, dict(mergeCommit={'oid': 'a'})),
        ]:
            domain = 'run' if code < 90 else 'pr'
            fields = ','.join(row)
            self.response(row)
            with self.subTest(code=code, row=row):
                self.compare([str(code), '42'], fields, domain=domain)
                self.compare([str(500 + code), '-Rteam/repo', '42'], fields, domain=domain, repo='team/repo')

    def test_view_fallback_reuses_the_only_response(self):
        for code, domain, fields in [(81, 'run', 'jobs'), (91, 'pr', 'headRefOid')]:
            with self.subTest(code=code):
                self.env['GH_EXIT'] = '0'
                (self.fixture / 'out').write_bytes(b'{"truncated')
                self.compare([str(code), '42'], fields, domain=domain, standalone=False)
                self.env['GH_EXIT'] = '42'
                (self.fixture / 'err').write_bytes(b'view failed')
                self.compare([str(code), '42'], fields, domain=domain)
                (self.fixture / 'err').write_text('échec')
                self.compare([str(500 + code), '42', '-R', 'a/b'], fields, domain=domain,
                             repo='a/b', standalone=False)
        self.env['GH_EXIT'] = '0'
        self.response({'jobs': [{'name': 'x' * 18000}]})
        self.compare(['581', '42'], 'jobs', domain='run', standalone=False)

    def test_view_defaults(self):
        for domain, obj in [
            ('issue', dict(state='OPEN', title='Test 1', labels=[{'name': 'a"b'}], assignees=[])),
            ('pr', dict(state='OPEN', headRefOid='a', mergeCommit=None, url='test',
                        baseRefName='main', headRefName='fix')),
            ('run', dict(status='completed', conclusion='success', jobs=[])),
        ]:
            self.response(obj)
            self.compare(['68', domain, '42'], ','.join(obj), domain=domain)
            self.compare(['568', domain, '42', '-R', 'a/b'], ','.join(obj), domain=domain, repo='a/b')

    def test_selected_fields_map_nested_arrays_and_deduplicate_roots(self):
        jobs = [{'name': 'test\t1', 'steps': [{'name': 'build'}, {'name': 'go'}]}, {'steps': []}, None]
        self.response({'jobs': jobs, 'status': 'ok\\done\n', 'conclusion': None})
        fields = 'status,jobs,conclusion'
        args = ['run', '42', 'status', 'jobs.0.name', 'jobs.steps.name', 'jobs.name', 'status',
                'jobs.2', 'conclusion', 'jobs.9.name']
        row = self.compare(['68', *args], fields, domain='run')
        expected = rb'ok\\done\n' + b'\t' + rb'test\t1' + b'\t[["build","go"],[],null]\t["test\\t1",null,null]\tnull\tnull\tnull\n'
        self.assertEqual(row, (0, expected, b''))
        self.compare(['568', *args, '-Rx/y'], fields, repo='x/y', domain='run')
        self.compare(['c', 'gh', 'view', '--json', *args], fields, domain='run')
        self.response({'mergeCommit': None, 'headRefOid': 'abcd', 'isDraft': True})
        row = self.compare(['68', 'pr', '42', 'headRefOid', 'mergeCommit.oid', 'isDraft'],
                           'headRefOid,mergeCommit,isDraft', domain='pr')
        self.assertEqual(row, (0, b'abcd\tnull\ttrue\n', b''))

    def test_selected_fields_use_captured_response_on_fallback(self):
        for data in [b'invalid json', b'{}', b'{"body":"x\\u0000y"}', b'{"body":18446744073709551616}']:
            (self.fixture / 'out').write_bytes(data)
            self.compare(['568', 'issue', '42', 'body', '-R', 'a/b'], 'body', repo='a/b', standalone=False)
        self.response({'title': 'a', 'labels': [{'name': 'bug', 'description': 'detail'}]})
        self.compare(['568', 'issue', '42', 'title', 'labels.name', '--save', str(self.fixture / 'copy')],
                     'title,labels', standalone=False)
        self.assertEqual(json.loads((self.fixture / 'copy').read_bytes())['labels'][0]['description'], 'detail')
        self.response({'body': 'long\n' * 4200})
        (status, out, err), calls = self.invoke('native', ['68', 'issue', '42', 'body'])
        self.assertEqual((status, err, calls.count(b'view')), (0, b'', 1))
        self.assertIn(b'Full text: ', out)

    def test_gh_failure_and_invalid_json_execute_once(self):
        self.env['GH_EXIT'] = '37'
        (self.fixture / 'err').write_bytes(b' \n denied \r\n')
        self.assertEqual(self.compare(['71', '42'], 'title'), (2, b'', b'cops: gh issue view: denied\n'))
        (self.fixture / 'err').write_bytes(b'')
        self.assertEqual(self.compare(['71', '42'], 'title')[0], 2)
        (self.fixture / 'err').write_bytes(b'\xff' + 'δ'.encode() * 1300)
        self.compare(['571', '42'], 'title', standalone=False)
        self.env['GH_EXIT'] = '0'
        (self.fixture / 'out').write_bytes(b'{"title": invalid}')
        self.assertEqual(self.compare(['571', '42'], 'title', standalone=False)[0], 2)

    def test_unexpected_shape_uses_reference_diagnostic(self):
        self.response({})
        arguments = ['issue', 'title', '--repo=owner/repo', '42']
        expected = self.invoke('reference', [str(ROOT/'cops.py'), *arguments])
        actual = self.invoke('native', [str(BINARY), *arguments])
        self.assertEqual(actual, expected)
        self.assertEqual(actual[0][0], 1)
        self.assertEqual(actual[1].count(b'view'), 1)
        self.assertIn(b"KeyError: 'title'", actual[0][2])

    def test_save_and_unsupported_options(self):
        self.response({'title': 'saved'})
        dest = self.fixture / 'saved.json'
        self.compare(['571', '42', '--save', str(dest)], 'title', standalone=False)
        self.assertEqual(json.loads(dest.read_text()), {'title': 'saved'})
        for args in (['71', '--repo'], ['71', '0'], ['571', '42', '43'], ['71', '42', '--', '--json']):
            with self.subTest(args=args):
                left = self.invoke('reference', args)
                right = self.invoke('native', args)
                self.assertEqual(right, left)
                self.assertEqual(right[1], [])

    def test_long_body_reuses_first_response(self):
        body = 'α\n' * 4200
        self.response({'body': body})
        self.compare(['570', '42'], 'body', standalone=False)
        for engine in ('reference', 'native'):
            (status, out, err), calls = self.invoke(engine, ['70', '42'])
            self.assertEqual((status, err, calls.count(b'view')), (0, b'', 1))
            preview, path = out.decode().rstrip().rsplit('Full text: ', 1)
            self.assertEqual(Path(path).read_text(), body)
            self.assertIn('8400 characters', preview)
            self.assertEqual(len(out.decode()), 6000)

    def test_graphql_comment_queries_and_results_without_python(self):
        comments = [{'body': 'α🍅\n🎼long', 'url': 'link', 'author': None, 'createdAt': 'day'},
                    {'body': 'abc\t', 'url': 'second', 'createdAt': 'time', 'author': {'login': 'dev'}}]
        issue = dict(number=42, title='Heading', url='issue-url', state='OPEN', body='👩🏾\u200d🔧\nπ body',
                     author=None, comments={'totalCount': 202, 'nodes': comments}, extra={'x': None})
        self.response({'data': {'repository': {'nameWithOwner': 'repo/from-query', 'issue': issue}}})
        for args in (['76', '42'], ['576', '42', '-R', 'example/test', '-n1', '-cu', '-m3'],
                     ['c', 'issue', 'recent', '42', '--count', '--chars=4', '-u'],
                     ['78', '42', '--url'], ['c', 'issue', 'comments', '42', '-Rowner/name', '--count'],
                     ['578', '42'], ['150', '42'], ['650', '42'], ['151', '42'], ['651', '42'],
                     ['79', 'owner/name', '42', '-n2', '-m4'], ['79', '42', '-q'], ['579', '42', '--chars', '3']):
            with self.subTest(args=args):
                expected = self.invoke('reference', args)
                self.assertEqual(expected[0][0], 0)
                self.assertEqual(expected[1].count(b'graphql'), 1)
                if '-q' in args:
                    self.assertTrue(expected[0][1].startswith(b'#42 Heading [OPEN]\n'))
                    self.assertIn(b'comments 2/202\nday  [deleted]\n', expected[0][1])
                self.assertEqual(self.invoke('native', args, standalone=True), expected)

    def test_comment_missing_and_errors_never_repeat_the_request(self):
        issue = {'comments': {'totalCount': 0, 'nodes': []}}
        self.response({'data': {'repository': {'issue': issue}}})
        for args in (['76', '42', '-c'], ['576', '42'], ['78', '42'], ['650', '42'], ['651', '42']):
            self.assertEqual(self.invoke('native', args, standalone=True), self.invoke('reference', args))
        for value in ({'errors': [{'message': 'unknown'}]}, {'data': {'repository': None}}, {'data': None}, []):
            self.response(value)
            for args in (['76', '42', '-uc', '-Rowner/name'], ['150', '42'], ['579', 'owner/name', '42']):
                expected = self.invoke('reference', args)
                self.assertEqual(expected[0][0], 2)
                self.assertNotIn(b'Traceback', expected[0][2])
                self.assertEqual(expected[1].count(b'graphql'), 1)
                self.assertEqual(self.invoke('native', args), expected)

    def test_contents_keep_path_encoding_ranges_and_directory_limit(self):
        text = 'before\r\nπ😀z\n\nno break'
        self.response(dict(type='file', sha='a' * 40, encoding='base64', content=base64.encodebytes(text.encode()).decode()))
        for args in (['62', 'path'], ['562', './ß /./a?#', '--ref', 'a /b+✓', '-R', 'example/test'],
                     ['c', 'gh', 'file', 'file', '2', '4', '-n'], ['562', 'file', '3'], ['62', 'file', '-n'],
                     ['62', 'file', '5', '6'], ['562', 'file', '888', '--ref=x:y']):
            with self.subTest(args=args):
                expected = self.invoke('reference', args)
                self.assertEqual(expected[0][0], 0)
                self.assertEqual(expected[1].count(b'api'), 1)
                self.assertEqual(self.invoke('native', args, standalone=True), expected)
        entries = [dict(type='file', name='tab\tname\nor\\slash'), dict(type='dir', name='src')]
        self.response(dict(type='dir', entries=entries))
        for args in (['61'], ['561', 'dir', '-Ruser/repo', '--ref=test']):
            self.assertEqual(self.invoke('native', args, standalone=True), self.invoke('reference', args))
        self.response(dict(type='dir', entries=entries * 500))
        self.assertEqual(self.invoke('native', ['561'], standalone=True), self.invoke('reference', ['561']))

    def test_contents_reuse_metadata_for_validation_and_raw_blob_fetch(self):
        for value in ({}, [], {'type': 'file'}, {'type': 'dir', 'entries': [{}]}):
            self.response(value)
            args = ['61' if isinstance(value, dict) and value.get('type') == 'dir' else '62', 'name']
            expected = self.invoke('reference', args)
            self.assertEqual(expected[0][0], 2)
            self.assertNotIn(b'Traceback', expected[0][2])
            self.assertEqual(self.invoke('native', args), expected)
        for payload in ('/w==', 'A===', 'YQBi', '!'):
            self.response(dict(type='file', sha='a' * 40, encoding='base64', content=payload))
            expected = self.invoke('reference', ['62', 'name'])
            self.assertEqual(expected[0][0], 2)
            self.assertEqual(expected[1].count(b'api'), 1)
            self.assertEqual(self.invoke('native', ['62', 'name']), expected)
        self.response(dict(type='file', sha='a' * 40, encoding='none'))
        args = ['62', 'file', '1', '--ref', 'topic']
        expected = self.invoke('reference', args)
        self.assertEqual(expected[1].count(b'api'), 2)
        self.assertEqual(self.invoke('native', args), expected)
        for args in (['62', '../file'], ['62', 'file', '6', '1'], ['61', '-Rbad']):
            expected = self.invoke('reference', args)
            self.assertFalse(expected[1])
            self.assertEqual(self.invoke('native', args), expected)

    def test_verbatim_file_preview_keeps_every_original_newline(self):
        for text in ('', 'π' * 6000, 'π' * 6001, 'α\n' * 35000 + '\n'):
            with self.subTest(length=len(text)):
                self.response(dict(type='file', sha='a' * 40, encoding='base64',
                                   content=base64.encodebytes(text.encode()).decode()))
                (code, out, err), calls = self.invoke('native', ['62', 'file'], standalone=True)
                self.assertEqual((code, err, calls.count(b'api')), (0, b'', 1))
                if len(text) <= 6000:
                    self.assertEqual(out, text.encode())
                else:
                    self.assertEqual(len(out.decode()), 6000)
                    prefix, name = out.decode().rstrip().rsplit('Full text: ', 1)
                    self.assertIn(f'{len(text)} characters', prefix)
                    self.assertEqual(Path(name).read_bytes(), text.encode())
