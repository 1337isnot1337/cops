"""Actions steps read one jobs endpoint and match the gh run view output."""
from contextlib import chdir, redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import cops
from cops_github_reads import JOBS_FILTER


BINARY = Path(__file__).resolve().parents[1] / 'build/cops'
ENDPOINT = ['api', 'repos/org/r.x/actions/runs/51/jobs', '--paginate', '--jq', JOBS_FILTER]
VIEW = ['run', 'view', '51', '--json', 'jobs']


def step(number, name, status='completed', conclusion='success'):
    return dict(name=name, status=status, conclusion=conclusion, number=number,
                started_at='2026-01-01T00:00:00Z', completed_at=None)


# Two REST pages, with fields that the filter must drop.
PAGES = [
    dict(total_count=4, jobs=[
        dict(id=1, name='build 🚀', status='completed', steps=[
            step(1, 'set\tup'), step(2, 'line\u2028sep'), step(3, 'compile'),
            step(7, 'test', conclusion='failure'), step(8, 'upload', 'queued', None)]),
        dict(id=2, name='empty', status='queued', steps=[]),
    ]),
    dict(total_count=4, jobs=[
        dict(id=3, name='no steps', status='queued', steps=None),
        dict(id=4, name='lint', status='completed', steps=[step(1, 'run', conclusion='failure')]),
    ]),
]


def project(page):
    """The value JOBS_FILTER should produce for one REST page."""
    return dict(jobs=[dict(name=job['name'], steps=[
        dict(number=s['number'], name=s['name'], status=s['status'], conclusion=s['conclusion'] or '')
        for s in job['steps'] or []]) for job in page['jobs']])


def exported(pages):
    """gh run view prints every job at once, with more fields per job and step."""
    jobs = [job for page in pages for job in project(page)['jobs']]
    return dict(jobs=[dict(job, databaseId=1, url='https://example.invalid', steps=[
        dict(s, startedAt='2026-01-01T00:00:00Z') for s in job['steps']]) for job in jobs])


class StepsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(chdir(tmp.name))
        self.enterContext(patch.dict(os.environ, PATH=tmp.name + ':' + os.environ['PATH'],
                                     XDG_STATE_HOME=tmp.name, STATUS='0', NO_COLOR='1'))
        Path('gh').write_text('#!/bin/sh\nprintf "%s\\0" "$@" >> calls\nprintf "\\n" >> calls\n'
                              '/bin/cat "$1"\n/bin/cat diagnostic >&2\nexit "$STATUS"\n')
        Path('gh').chmod(0o700)
        Path('diagnostic').write_text('')
        self.native = (BINARY.is_file() and
                       b'70' in subprocess.check_output([BINARY, '--native-ids']).splitlines())

    def serve(self, pages):
        Path('api').write_text(''.join(json.dumps(project(p), ensure_ascii=False) + '\n' for p in pages))
        Path('run').write_text(json.dumps(exported(pages), ensure_ascii=False) + '\n')

    def calls(self):
        data = Path('calls').read_bytes()
        Path('calls').unlink()
        return [line.decode().split('\0')[:-1] for line in data.split(b'\n')[:-1]]

    def read(self, *args, request):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cops.main(args)
        self.assertEqual(self.calls(), [request], args)
        result = code, out.getvalue(), err.getvalue()
        if self.native:
            p = subprocess.run([BINARY, *args], capture_output=True, timeout=20)
            self.assertEqual(self.calls(), [request], args)
            self.assertEqual((p.returncode, p.stdout.decode(), p.stderr.decode()), result, args)
        return result

    def test_one_request_matches_the_run_view_output(self):
        for pages in (PAGES[:1], PAGES, [dict(jobs=[])]):
            self.serve(pages)
            for code in ('15', '515'):
                for match in ([], ['failure'], ['queued'], ['absent']):
                    old = self.read(code, '51', *match, request=VIEW)
                    new = self.read(code, '-R', 'org/r.x', '0051', *match, request=ENDPOINT)
                    self.assertEqual(new, old)
                    self.assertEqual(new[0], 0)
        self.serve(PAGES)
        jobs = json.loads(self.read('515', '51', '--repo=org/r.x', request=ENDPOINT)[1])['jobs']
        self.assertEqual([job['name'] for job in jobs], ['build 🚀', 'empty', 'no steps', 'lint'])

    def test_other_repository_forms_keep_run_view(self):
        self.serve(PAGES)
        for repo in ('ghe.example/org/r', 'org_x/r', 'org/..'):
            request = ['run', 'view', '51', '-R', repo, '--json', 'jobs']
            self.assertEqual(self.read('15', '51', '-R', repo, request=request)[0], 0)

    def test_full_run_steps_keeps_the_view_request(self):
        self.serve(PAGES)
        request = ['run', 'view', '51', '-R', 'org/r.x', '--json', 'jobs']
        for code in ('81', '581'):
            self.assertEqual(self.read(code, '51', '-R', 'org/r.x', request=request),
                             self.read(code, '51', request=VIEW))

    def test_failed_and_empty_responses_do_not_look_like_empty_runs(self):
        self.serve(PAGES[:1])
        os.environ['STATUS'] = '1'
        Path('diagnostic').write_text('gh: Not Found (HTTP 404)\n')
        code, out, err = self.read('15', '51', '-R', 'org/r.x', request=ENDPOINT)
        self.assertEqual((code, out), (2, ''))
        self.assertEqual(err, 'cops: gh api repos/org/r.x/actions/runs/51/jobs: gh: Not Found (HTTP 404)\n')
        os.environ['STATUS'] = '0'
        Path('diagnostic').write_text('')
        for body in ('', '\n', '{"jobs":[]}\n{'):
            Path('api').write_text(body)
            code, out, _ = self.read('15', '51', '-R', 'org/r.x', request=ENDPOINT)
            self.assertEqual((code, out), (2, ''), body)

    @unittest.skipUnless(shutil.which('jq'), 'jq required')
    def test_filter_selects_the_exported_fields_from_rest_pages(self):
        pages = '\n'.join(map(json.dumps, PAGES))
        out = subprocess.check_output(['jq', '-r', JOBS_FILTER], input=pages, text=True)
        self.assertEqual([json.loads(line) for line in out.split('\n') if line], list(map(project, PAGES)))


if __name__ == '__main__':
    unittest.main()
