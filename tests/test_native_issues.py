"""Compare issue projections with the Python CLI against a recording gh fixture."""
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
            for alias in ['c', *map(str, range(70, 76)), *map(str, range(570, 576))]:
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

    def compare(self, argv, fields, *, repo=None, standalone=True):
        expected, calls = self.invoke('reference', argv)
        actual, native_calls = self.invoke('native', argv, standalone=standalone)
        self.assertEqual(actual, expected, argv)
        self.assertEqual(native_calls, calls)
        gh_args = [str(self.fixture), 'cloud/acme', 'example.test', 'issue', 'view', '42']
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
