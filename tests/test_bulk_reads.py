"""Boundary cases for compact, read-only projections of Git, files, GitHub and systemd."""

from contextlib import chdir, redirect_stderr, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import cops
import cops_github_reads as github
import cops_local_reads as local
from cops_remote import worker_script


class BulkReads(unittest.TestCase):
    def invoke(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cops.main([str(a) for a in args])
        return code, out.getvalue(), err.getvalue()

    def data(self, *args):
        code, out, err = self.invoke(*args, '--json')
        self.assertEqual(code, 0, err)
        return json.loads(out)

    def git(self, *args):
        return subprocess.run(['git', *args], capture_output=True, check=True).stdout

    def repo(self):
        self.git('init', '-b', 'main')
        self.git('config', 'user.name', 'test')
        self.git('config', 'user.email', 'test@example.invalid')
        self.git('config', 'commit.gpgSign', 'false')

    def test_git_paths_are_nul_framed_and_scoped(self):
        with tempfile.TemporaryDirectory() as d, chdir(d):
            self.repo()
            name = 'sub/first\nsecond\tfile'
            Path('sub').mkdir()
            Path(name).write_text('hi')
            Path('top').write_text('another')
            self.git('add', '.')
            self.git('commit', '-m', 'root commit')
            for cmd in ('commit-files', 'tree-files'):
                self.assertEqual(self.data('repo', cmd)['paths'], [name, 'top'])
            with chdir('sub'):
                self.assertEqual(self.data('repo', 'tree-files')['paths'], [name[4:]])
                self.assertEqual(self.data('repo', 'tracked-count'), {'count': 1})
                other = 'odd\tpath\n'
                Path(other).touch()
                self.assertEqual(self.data('repo', 'untracked'), {'paths': [other]})
            self.assertEqual(self.invoke('repo', 'commit-files', 'main..main')[0], 2)
            self.assertEqual(self.invoke('repo', 'tree-files', '--', '--help')[0], 2)

    def test_git_detached_missing_upstream_and_empty_range(self):
        with tempfile.TemporaryDirectory() as d, chdir(d):
            self.repo()
            self.assertEqual(self.invoke('repo', 'refs')[:2], (0, ''))
            self.assertEqual(self.data('repo', 'refs'), {'branches': []})
            self.git('commit', '--allow-empty', '-m', 'initial')
            self.assertEqual(self.invoke('repo', 'upstream')[0], 2)
            self.git('switch', '--detach', 'HEAD')
            self.assertEqual(self.invoke('repo', 'branch')[:2], (0, ''))
            self.assertEqual(self.data('repo', 'branch'), {'branch': ''})
            self.assertEqual(self.invoke('repo', 'history', '--ref', 'main..main')[:2], (0, ''))
            self.assertEqual(self.data('repo', 'count', 'main..main'), {'count': 0})
            self.assertEqual(self.data('repo', 'sha')['sha'], self.git('rev-parse', 'main').decode().strip())

    def test_blob_lines_read_committed_bytes_and_close_large_stream(self):
        with tempfile.TemporaryDirectory() as d, chdir(d):
            self.repo()
            Path('log').write_bytes(b'first\n\nthird\r\n' + b'data\n' * 150000)
            self.git('add', 'log')
            self.git('commit', '-m', 'log')
            Path('log').write_text('different')
            self.assertEqual(
                self.invoke('repo', 'lines', 'HEAD:log', 2, 3, '-n')[:2], (0, '2\t\n3\tthird\r\n')
            )
            self.assertEqual(self.invoke('repo', 'lines', 'HEAD:log', 200000, 200001)[:2], (0, ''))
            for obj, first, last in [('HEAD:missing', 1, 2), ('HEAD:log', 3, 2), ('HEAD', 1, 2)]:
                self.assertEqual(self.invoke('repo', 'lines', obj, first, last)[0], 2)

    def test_resolve_revisions_in_order_with_one_git_invocation(self):
        with tempfile.TemporaryDirectory() as d, chdir(d):
            self.repo()
            Path('a..b').write_text('value\n')
            self.git('add', 'a..b')
            self.git('commit', '-qm', 'first')
            self.git('commit', '--allow-empty', '-qm', 'second')
            refs = ['HEAD', 'HEAD~1', 'HEAD:a..b', 'HEAD', 'HEAD^{tree}']
            expected = [self.git('rev-parse', '--verify', ref).decode().strip() for ref in refs]
            with patch.object(local, 'run', wraps=local.run) as run:
                self.assertEqual(self.invoke('37', *refs), (0, '\n'.join(expected) + '\n', ''))
                run.assert_called_once()
            self.assertEqual(self.data('repo', 'sha', *refs), {'shas': expected})
            self.assertEqual(self.data('repo', 'sha', 'HEAD'), {'sha': expected[0]})
            for invalid in ['missing', 'HEAD..HEAD', 'HEAD^@', 'HEAD^!', 'HEAD^-1', '^HEAD', '--all']:
                with self.subTest(invalid=invalid):
                    self.assertEqual(self.invoke('37', '--', 'HEAD', invalid)[:2], (2, ''))

    def test_directory_and_file_projections_include_literal_names(self):
        with tempfile.TemporaryDirectory() as d, chdir(d):
            self.assertEqual(self.data('fs', 'count')['count'], 0)
            name = 'line\nbreak'
            Path(name).write_bytes(b'a\0b')
            Path(name).chmod(0o640)
            Path('link').symlink_to(name)
            Path('.hidden').touch()
            self.assertEqual(self.data('fs', 'count')['count'], 1)
            self.assertCountEqual(self.data('fs', 'latest')['names'], [name, 'link'])
            self.assertEqual(self.data('fs', 'size', 'link')['size'], len(os.fsencode(name)))
            self.assertEqual(self.invoke('fs', 'mode', name)[:2], (0, '640\n'))
            self.assertEqual(self.data('fs', 'hash', 'link')['hash'], hashlib.sha256(b'a\0b').hexdigest())
            self.assertEqual(self.invoke('fs', 'size', name, '--save', 'link')[0], 2)
            self.assertEqual(Path(name).read_bytes(), b'a\0b')
            self.assertEqual(self.invoke('fs', 'latest', name)[0], 2)

    def test_source_presets_keep_physical_line_numbers_and_limit(self):
        with tempfile.TemporaryDirectory() as d, chdir(d):
            cases = [
                ('defs', '    def nested():\nasync def visible():\nclass Visible:\n'),
                ('lean', '  theorem nested\nlemma visible\nstructure Row\n'),
                ('headings', '####### too deep\n# Visible\n## Child\n'),
            ]
            for command, source in cases:
                Path('input').write_text(source)
                out = self.data('text', command, 'input', '-n', 1)['matches']
                self.assertEqual([(m['line'], m['text']) for m in out], [(2, source.splitlines()[1])])

    @unittest.skipUnless(os.path.islink('/proc/self/exe') and os.path.islink('/proc/self/cwd'),
                         'process links require Linux procfs')
    def test_process_links_including_packaged_ssh_worker(self):
        with tempfile.TemporaryDirectory() as d, subprocess.Popen(['sleep', '30'], cwd=d) as child:
            try:
                self.assertEqual(self.data('process', 'cwd', child.pid)['cwd'], d)
                args = cops.parser().parse_args(['process', 'exe', str(child.pid), '--host', 'unused'])
                reply = subprocess.run(['sh'], input=worker_script(args), capture_output=True, check=True)
                result = json.loads(reply.stdout)['result']
                self.assertEqual(result['exe'], os.readlink(f'/proc/{child.pid}/exe'))
                self.assertIn('hostname', result['remote'])
            finally:
                child.terminate()

    def test_service_state_exit_codes_and_property_validation(self):
        proc = subprocess.CompletedProcess([], 3, 'inactive\n', '')
        with patch.object(local, 'run', return_value=proc) as call:
            self.assertEqual(self.invoke('service', 'active', 'test.service')[:2], (3, 'inactive\n'))
            self.assertEqual(
                call.call_args.args[0], ['systemctl', '--user', 'is-active', '--', 'test.service']
            )
            self.assertEqual(self.invoke('service', 'props', 'test.service', 'prop,value')[0], 2)
            self.assertEqual(call.call_count, 1)
        with patch.object(local, 'run', return_value=subprocess.CompletedProcess([], 0, 'MainPID=0\n', '')):
            self.assertEqual(self.data('service', 'pid', 'test.service', '--system'), {'pid': 0})

    def test_github_empty_fields_support_json_and_exit_codes(self):
        with patch.object(github, 'gh_json', return_value={'labels': []}):
            self.assertEqual(self.invoke('issue', 'labels', 1)[:2], (0, ''))
            self.assertEqual(self.data('issue', 'labels', 1), {'labels': []})
        with patch.object(github, 'gh_json', return_value=[]):
            self.assertEqual(self.invoke('run', 'latest', 'CI')[:2], (1, ''))
            code, out, _ = self.invoke('run', 'latest', 'CI', '--json')
            self.assertEqual((code, json.loads(out)), (1, {'databaseId': None}))
        with patch.object(
            github, 'run', return_value=subprocess.CompletedProcess([], 0, '{"defaultBranchRef":null}', '')
        ):
            self.assertEqual(self.invoke('gh', 'default')[:2], (1, ''))
        with patch.object(github, 'run') as call:
            self.assertEqual(self.invoke('gh', 'comment', 1, '-R', 'owner/../bad')[0], 2)
            call.assert_not_called()

    def test_review_and_recent_comment_with_deleted_authors(self):
        with patch.object(
            github,
            'gh_json',
            return_value={'reviews': [{'author': None, 'state': 'COMMENTED', 'submittedAt': 'now'}]},
        ):
            self.assertEqual(self.invoke('pr', 'reviews', 1)[:2], (0, '\tCOMMENTED\tnow\n'))
        with patch.object(
            github,
            'read_issue',
            return_value={'comments': {'nodes': [{'createdAt': 'now', 'author': None, 'body': 'a\nb\tc'}]}},
        ) as call:
            self.assertEqual(self.invoke('issue', 'recent', 1)[:2], (0, 'now\t\ta\\nb\\tc\n'))
            self.assertEqual(self.invoke('issue', 'recent', 1, '-n', 101)[0], 2)
            self.assertEqual(call.call_count, 1)

    def test_pr_paths_consume_all_pages_and_preserve_filename(self):
        pages = '\n'.join(json.dumps(page) for page in [['a\tb', 'c'], ['d\ne']])
        with patch.object(github, 'run', return_value=subprocess.CompletedProcess([], 0, pages, '')) as call:
            self.assertEqual(self.data('pr', 'files', 7, '-R', 'owner/repo')['paths'], ['a\tb', 'c', 'd\ne'])
            request = call.call_args.args[0]
            self.assertEqual(request[:4], ['gh', 'api', '--paginate', 'graphql'])
            self.assertIn('files(first:100,after:$endCursor){nodes{path} pageInfo{hasNextPage endCursor}}',
                          request[5])
            self.assertEqual(request[6:-2], ['-f', 'owner=owner', '-f', 'repo=repo', '-F', 'number=7'])
            self.assertEqual(self.data('pr', 'files', 7, '-R', 'owner/repo', '--use-rest')['paths'],
                             ['a\tb', 'c', 'd\ne'])
            self.assertIn('repos/owner/repo/pulls/7/files?per_page=100', call.call_args.args[0])

    def test_grouped_rows_preserve_order_states_and_pending_exit(self):
        rows = [
            {'bucket': bucket, 'state': state, 'name': name}
            for bucket, state, name in [
                ('pass', 'SUCCESS', 'build'),
                ('pass', 'SUCCESS', 'lint'),
                ('pending', 'QUEUED', 'qa\ttests'),
            ]
        ]
        with patch.object(
            github, 'run', return_value=subprocess.CompletedProcess([], 8, json.dumps(rows), '')
        ):
            self.assertEqual(
                self.invoke('pr', 'checks', 1)[:2],
                (8, '[pass\tSUCCESS]\nbuild\nlint\n[pending\tQUEUED]\nqa\\ttests\n'),
            )
            code, out, _ = self.invoke('pr', 'checks', 1, '--json')
            self.assertEqual((code, json.loads(out)['rows']), (8, rows))
        with patch.object(github, 'gh_json', return_value={'jobs': [{'name': 'waiting', 'steps': None}]}):
            self.assertEqual(self.data('run', 'steps', 1)['jobs'], [{'name': 'waiting', 'steps': []}])

    def test_missing_remote_unit_returns_single_state(self):
        def transport(host, worker, *, on_line, **kwargs):
            on_line(
                json.dumps({'cops_packet': 1, 'result': {'enabled': 'not-found'}, 'lines': ['not-found']})
            )
            return {'exit_code': 4, 'timed_out': False, 'stderr': ''}

        with patch('cops_remote.transport', side_effect=transport):
            self.assertEqual(
                self.invoke('service', 'enabled', 'absent.service', '--host', 'fixture')[:2],
                (4, 'not-found\n'),
            )

    def test_remote_text_bytes_ref_escaping_and_file_type(self):
        def response(obj):
            return subprocess.CompletedProcess([], 0, json.dumps(obj), '')

        obj = {'type': 'file', 'sha': '0' * 40, 'encoding': 'base64', 'content': 'YWJj'}
        with patch.object(github, 'run', return_value=response(obj)) as call:
            self.assertEqual(self.invoke('gh', 'file', 'space #/a?', '--ref', 'topic/test')[:2], (0, 'abc'))
            self.assertIn(
                'repos/{owner}/{repo}/contents/space%20%23/a%3F?ref=topic%2Ftest', call.call_args.args[0]
            )
            self.assertEqual(self.invoke('gh', 'dir', 'file')[0], 2)
        for payload in ('AP8=', '/w=='):
            with patch.object(github, 'run', return_value=response({**obj, 'content': payload})):
                self.assertEqual(self.invoke('gh', 'file', 'bytes')[0], 2)
        with patch.object(github, 'run') as call:
            self.assertEqual(self.invoke('gh', 'file', '../private')[0], 2)
            call.assert_not_called()
        with patch.object(
            github,
            'run',
            side_effect=[
                response({**obj, 'encoding': 'none'}),
                subprocess.CompletedProcess([], 0, 'abc\n\n', ''),
            ],
        ) as call:
            self.assertEqual(self.invoke('gh', 'file', 'source')[:2], (0, 'abc\n\n'))
            self.assertIn('repos/{owner}/{repo}/git/blobs/' + '0' * 40, call.call_args.args[0])

    def test_github_api_limits_flag_possible_partial_results(self):
        entries = [{'type': 'file', 'name': str(n)} for n in range(1000)]
        with patch.object(
            github,
            'run',
            return_value=subprocess.CompletedProcess(
                [], 0, json.dumps({'type': 'dir', 'entries': entries}), ''
            ),
        ):
            result = self.data('gh', 'dir')
            self.assertTrue(result['possibly_incomplete'])
            self.assertEqual(result['entries'], entries)
        paths = [str(n) for n in range(3000)]
        pages = '\n'.join(json.dumps(paths[i : i + 100]) for i in range(0, 3000, 100))
        with patch.object(github, 'run', return_value=subprocess.CompletedProcess([], 0, pages, '')) as call:
            result = self.data('gh', 'commit-files', 'topic/test')
            self.assertEqual(result['paths'], paths)
            self.assertTrue(result['possibly_incomplete'])
            self.assertIn('repos/{owner}/{repo}/commits/topic%2Ftest?per_page=100', call.call_args.args[0])
