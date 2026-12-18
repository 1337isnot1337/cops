"""Read projections, pages and exact request counts using synthetic Git and gh output."""
from contextlib import chdir, redirect_stdout, redirect_stderr
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import cops


BINARY = Path(__file__).resolve().parents[1] / 'build/cops'


class ListTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(chdir(directory))
        self.root = Path(directory)
        self.enterContext(patch.dict(os.environ, PATH=directory + ':' + os.environ['PATH'],
                                     XDG_STATE_HOME=directory, NO_COLOR='1', COLUMNS='80', STATUS='0'))
        for tool in ('gh', 'git'):
            script = Path(tool)
            script.write_text('#!/bin/sh\nprintf "%s\\0" "$@" >> calls\n/bin/cat data\n'
                              '/bin/cat diagnostic >&2\nexit "$STATUS"\n')
            script.chmod(0o700)
        Path('diagnostic').touch()
        self.ids = subprocess.check_output([BINARY, '--native-ids'], text=True).split() if BINARY.is_file() else []

    def compare(self, *args, direct=True, status=0):
        calls = Path('calls')
        calls.write_bytes(b'')
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = cops.main(list(args))
        self.assertEqual(rc, status, err.getvalue())
        expected = calls.read_bytes()
        self.assertTrue(expected)
        if self.ids:
            calls.write_bytes(b'')
            standalone = direct and ('70' in self.ids or int(args[0]) % 500 == 13)
            env = dict(os.environ, PATH=str(self.root)) if standalone else os.environ
            p = subprocess.run([BINARY, *args], capture_output=True, env=env, timeout=20)
            self.assertEqual((p.returncode, p.stdout, p.stderr),
                             (rc, out.getvalue().encode(), err.getvalue().encode()), args)
            self.assertEqual(calls.read_bytes(), expected)
        return out.getvalue()

    def test_paginated_api_ref_and_file_limit(self):
        paths = [f'long/path/to/test_{n:04}.py' for n in range(2999)] + ['docs/β\n" file']
        Path('data').write_text('\n'.join(json.dumps(paths[i:i+100]) for i in range(0, 3000, 100)))
        args = ('@feature/a b+β', '-R', 'owner/name', '-s', '97', '-n5')
        doc = json.loads(self.compare('512', *args))
        self.assertEqual(doc, dict(paths=paths[97:102], total=3000, next=102, possibly_incomplete=True))
        self.assertIn(b'repos/owner/name/commits/feature%2Fa%20b%2B%CE%B2?per_page=100', Path('calls').read_bytes())
        self.assertEqual(self.compare('12', '52', 'β', '-n0', '--use-rest'), '1 path\n[GitHub file limit reached]\n')
        self.assertIn(b'repos/{owner}/{repo}/pulls/52/files?per_page=100', Path('calls').read_bytes())
        self.assertEqual(json.loads(self.compare('512', '52', 'not found')),
                         dict(paths=[], possibly_incomplete=True))
        self.assertEqual(json.loads(self.compare('560', 'patch'))['paths'], paths)
        self.assertEqual(json.loads(self.compare('593', '-Rowner/name', '52'))['paths'], paths)

    def test_pr_count_only_skips_path_pages_unless_needed(self):
        for count in (0, 1, 2, 3001):
            Path('data').write_text(str(count) + '\n')
            noun = 'path' if count == 1 else 'paths'
            self.assertEqual(self.compare('12', '7', '-n0'), f'{count} {noun}\n')
            self.assertEqual(json.loads(self.compare('512', '-Rowner/007', '7', '-s5', '-n0')),
                             dict(paths=[], total=count))
            args = Path('calls').read_bytes().split(b'\0')
            self.assertEqual(args[:3], [b'api', b'graphql', b'-f'])
            self.assertIn(b'{changedFiles}', args[3])
            self.assertEqual(args[4:10], [b'-f', b'owner=owner', b'-f', b'repo=007', b'-F', b'number=7'])
        Path('data').write_text('["a","b"]\n["src/c"]\n')
        self.assertEqual(self.compare('12', '7', 'src/', '-n0'), '1 path\n')
        self.assertIn(b'--paginate\0graphql\0', Path('calls').read_bytes())
        self.assertEqual(self.compare('12', '7', '-n0', '--use-rest'), '3 paths\n')
        self.assertIn(b'pulls/7/files?', Path('calls').read_bytes())
        self.assertEqual(self.compare('12', '@main', '-n0'), '3 paths\n')
        self.assertIn(b'commits/main?', Path('calls').read_bytes())
        result = json.loads(self.compare('512', '7', '-n0', '--save', 'full', direct=False))
        self.assertEqual(result['total'], 3)
        self.assertEqual(json.loads(Path('full').read_bytes()), dict(paths=['a', 'b', 'src/c'], total=3))
        self.assertIn(b'--paginate\0graphql\0', Path('calls').read_bytes())

    def test_local_tree_count_and_page_preserve_original_order(self):
        files = ['lib/common-prefix-1.py', 'new.md', 'lib/common-prefix-3.py', 'lib/common-prefix-2.py']
        Path('data').write_bytes(b''.join(p.encode() + b'\0' for p in files))
        self.assertEqual(self.compare('13', '-n0'), '4 paths\n')
        self.assertEqual(Path('calls').read_bytes(), b'ls-tree\0-rz\0--name-only\0HEAD\0')
        self.assertEqual(self.compare('13', 'HEAD', '.py', '-s1', '-n1'),
                         '3 paths\nlib/common-prefix-3.py\n+ -s 2\n')
        self.assertEqual(json.loads(self.compare('513', 'HEAD', '.py', '-s', '3')), dict(paths=[], total=3))
        self.assertEqual(json.loads(self.compare('513', 'HEAD')), dict(paths=files))

    def test_missing_or_invalid_page_cannot_replace_saved_paths(self):
        saved = Path('saved')
        saved.write_bytes(b'previous')
        for data in ['', '\n\n', '["ok"]\n[null]', '[""]', '["a\\u0000b"]', '{"paths":[]}']:
            with self.subTest(data=data):
                Path('data').write_text(data)
                self.compare('593', '7', direct=False, status=2)
                self.compare('512', '7', '--save', str(saved), direct=False, status=2)
                self.assertEqual(saved.read_bytes(), b'previous')
        Path('data').write_text('[]\n')
        self.assertEqual(self.compare('12', '7'), '')
        for malformed in ['-1', 'true', '[]', 'null']:
            Path('data').write_text(malformed)
            self.compare('512', '7', '-n0', direct=False, status=2)

    def test_page_save_keeps_all_matching_paths(self):
        paths = ['src/one', 'src/two', 'readme', 'src/three']
        Path('data').write_text(json.dumps(paths))
        result = json.loads(self.compare('512', '7', 'src/', '-n1', '--save', 'full', direct=False))
        self.assertEqual(result['paths'], ['src/one'])
        self.assertEqual(result['next'], 1)
        self.assertEqual(json.loads(Path('full').read_bytes()), dict(paths=['src/one', 'src/two', 'src/three'], total=3))

    def test_ordinary_lists_and_failed_commands_reuse_the_first_response(self):
        Path('data').write_text('["notes/a","b","ç","tab\\tname"]\n\n["tail"]\n')
        for args in [('12', '@main'), ('60', 'main'), ('93', '7'), ('12', '7', 'no matches')]:
            self.compare(*args)
        Path('data').write_text('["ok"]\n{broken\n')
        self.compare('12', '9', direct=False, status=2)
        os.environ['STATUS'] = '1'
        Path('diagnostic').write_text('request failed')
        self.compare('93', '9', status=2)

    def test_issue_and_pr_queries_reviewers_and_empty_results(self):
        data = [dict(title='fix\t\\line\n🐦', number=77, state='OPEN'), dict(title='next', number=2, state='MERGED')]
        Path('data').write_text(json.dumps(data))
        for args in [('77', 'is:open sort:updated', '--show-state'), ('577', '-n2', '-Ro/r'),
                     ('97', '--state=merged', '--limit', '3', '--repo', 'o/r'),
                     ('597', 'CI', '--show-state'), ('96', 'topic/a', '-n5'), ('596', 'main')]:
            self.compare(*args)
        Path('data').write_text('[]')
        self.assertEqual(self.compare('97'), '')
        reviews = [dict(author=author, state='COMMENTED', submittedAt='now', body='skip')
                   for author in [None, dict(login='dev')]]
        Path('data').write_text(json.dumps(dict(reviews=reviews)))
        self.assertEqual(self.compare('94', '42'), '\tCOMMENTED\tnow\ndev\tCOMMENTED\tnow\n')
        self.compare('594', '42', '-Rowner/name')

    def test_workflow_filter_after_pagination_and_grouping(self):
        data = [dict(id=i, name=f'Check\tCI-{i}', state='active' if i < 3 else 'disabled_manually') for i in range(6)]
        Path('data').write_text(json.dumps(data))
        for args in [('16',), ('516', '-n6', '-R', 'owner/name'), ('66',), ('566', '-n', '9')]:
            self.compare(*args)
        Path('data').write_text(json.dumps(data[:2]) + '\n' + json.dumps(data[2:]))
        self.assertEqual(self.compare('16', 'ci-5'), '[disabled_manually]\n5\tCheck\\tCI-5\n')
        self.compare('516', 'CI', '-n3')
        Path('data').write_text(json.dumps([dict(id=1, name='Straße', state='active')]))
        self.compare('16', 'STRASSE', direct=False)

    def test_repository_and_comment_fields_and_body_lines(self):
        Path('data').write_text(json.dumps(dict(defaultBranchRef=dict(name='main'), nameWithOwner='o/r')))
        for args in [('63',), ('564', '-Ro/r'), ('563', '--repo=o/r'), ('64',)]:
            self.compare(*args)
        Path('data').write_text('{"defaultBranchRef":null}')
        self.compare('563', status=1)
        Path('data').write_text(json.dumps('word\n\nword 2\r\n测试\n'))
        for args in [('17', '31'), ('517', '31', 'word'), ('17', '31', ''), ('17', '31', '测', '-Ro/r'),
                     ('65', '200'), ('565', '200', '-R', 'o/r')]:
            self.compare(*args)
        self.compare('517', '31', 'absent', status=1)
        os.environ['STATUS'] = '1'
        Path('diagnostic').write_text('failed')
        self.compare('17', '31', direct=False, status=2)

    def test_rate_resources_and_order(self):
        groups = {name: dict(limit=500, used=i, remaining=500-i, reset=123456)
                  for i, name in enumerate(['core', 'graphql', 'search'])}
        Path('data').write_text(json.dumps(dict(resources=groups)))
        for args in [('67',), ('567', 'graphql', 'core'), ('67', 'core', '--remaining'),
                     ('567', 'search', 'search', '--remaining')]:
            self.compare(*args)
        self.compare('67', 'unknown', direct=False, status=2)
