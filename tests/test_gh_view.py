"""One gh call supplies the selected fields, including array projections."""
import contextlib
import io
import json
import subprocess
import unittest
from unittest.mock import patch

import cops


class ViewTests(unittest.TestCase):
    def invoke(self, args, obj):
        out, err = io.StringIO(), io.StringIO()
        with patch('cops_github.run', return_value=subprocess.CompletedProcess([], 0, json.dumps(obj))) as call:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cops.main(args)
        return code, out.getvalue(), err.getvalue(), call

    def test_issue_defaults(self):
        obj = dict(title='a\nb', state='OPEN', labels=[{'name': 'new'}], assignees=[])
        code, out, err, call = self.invoke(['68', 'issue', '+0042', '-Rteam/code'], obj)
        self.assertEqual((code, out, err), (0, 'OPEN\ta\\nb\t["new"]\t[]\n', ''))
        call.assert_called_once_with(['gh', 'issue', 'view', '42', '-R', 'team/code',
                                      '--json', 'state,title,labels,assignees'])

    def test_index_mapping_and_missing_nested_keys(self):
        obj = {'jobs': [{'name': 'tests', 'steps': [{'name': 'one'}, {}]}, {'steps': []}, None]}
        fields = ['jobs.0.name', 'jobs.steps.name', 'jobs.0.name', 'jobs.1.name', 'jobs.9']
        code, out, err, call = self.invoke(['568', 'run', '42', *fields], obj)
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(list(json.loads(out).items()), [
            ('jobs.0.name', 'tests'), ('jobs.steps.name', [['one', None], [], None]),
            ('jobs.1.name', None), ('jobs.9', None)])
        call.assert_called_once_with(['gh', 'run', 'view', '42', '--json', 'jobs'])

    def test_invalid_fields_are_rejected_before_gh(self):
        for field in ('', 'head.', 'runs..name', '.label', 'title,url', 'a.x,b', 'title\n', 'x.é', '0', 'x.1name'):
            with self.subTest(field=field):
                code, out, err, call = self.invoke(['68', 'pr', '42', 'title', field], {})
                self.assertEqual((code, out), (2, ''))
                self.assertIn('invalid view field', err)
                call.assert_not_called()

    def test_missing_top_level_field(self):
        for obj in ({'name': 'A'}, [], None):
            code, out, err, call = self.invoke(['68', 'issue', '42', 'name', 'title'], obj)
            self.assertEqual((code, out), (2, ''))
            self.assertIn('missing fields', err)
            call.assert_called_once()
