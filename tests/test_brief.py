from contextlib import chdir, redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import cops
from cops_brief import path_lines


def expand(lines):
    result = []
    i = 0
    while i < len(lines):
        line = lines[i]
        i += 1
        if i < len(lines) and lines[i].startswith('\t'):
            start, end = line.split('…')
            while i < len(lines) and lines[i].startswith('\t'):
                middle = lines[i][1:]
                result.append(start + (json.loads(middle) if middle.startswith('"') else middle) + end)
                i += 1
        else:
            result.append(json.loads(line) if line.startswith('"') else line)
    return result


class BriefReads(unittest.TestCase):
    def cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            status = cops.main(list(map(str, argv)))
        return status, out.getvalue(), err.getvalue()

    def test_bare_groups_list_names_and_leaf_commands_still_execute(self):
        for argv, names in [
            ([], ('paths', 'repo', 'ssh')),
            (['repo'], ('lines', 'contains', 'tip')),
            (['pr'], ('files', 'state', 'checks')),
        ]:
            code, out, err = self.cli(*argv)
            self.assertEqual(code, 0, err)
            self.assertTrue(set(names) <= set(out.split()))
            self.assertEqual(len(out.splitlines()), 1)
        with tempfile.TemporaryDirectory() as d, chdir(d):
            self.assertEqual(self.cli('fs', 'count')[:2], (0, '0\n'))

    def test_paths_round_trip_literals_empty_substitution_and_order(self):
        names = [
            'dir/long-stem.txt',
            'dir/long-stem"q".txt',
            'dir/long-stem-b.txt',
            'dir/long-stem-a.txt',
            'plain/a',
            'plain/b',
            'dir/b…c',
            '"quoted"',
            'a\tb',
            'a\nq',
            'foo\\r',
            'uni/ab🧠',
        ]
        lines = list(path_lines(names))
        self.assertIn('\t""', lines)
        self.assertEqual(expand(lines), names)
        self.assertEqual(list(path_lines(['a', 'b', 'c'])), ['a', 'b', 'c'])

    def test_local_tree_returns_the_selected_paths_and_normal_json(self):
        with tempfile.TemporaryDirectory() as d, chdir(d):
            subprocess.run(['git', 'init', '-q'], check=True)
            names = ['test.LongName-' + n + '.py' for n in ('A', 'B', 'Q', 'X')]
            for n in names:
                Path(n).touch()
            subprocess.run(['git', 'add', '.'], check=True)
            tree = subprocess.check_output(['git', 'write-tree'], text=True).strip()
            code, out, err = self.cli('tree', tree)
            self.assertEqual(code, 0, err)
            self.assertEqual(expand(out.splitlines()), names)
            self.assertEqual(json.loads(self.cli('tree', tree, 'Q', '--json')[1]), {'paths': [names[2]]})
            self.assertEqual(self.cli('tree', tree, 'absent')[:2], (0, ''))
            self.assertEqual(self.cli('repo', 'tree-files', tree)[1].splitlines(), names)

    def test_paths_filter_after_pagination_keep_incomplete_flag(self):
        names = [f'dir/{n}' for n in range(3000)]
        pages = '\n'.join(json.dumps(names[i : i + 100]) for i in range(0, len(names), 100))
        with patch(
            'cops_github_reads.run', return_value=subprocess.CompletedProcess([], 0, pages, '')
        ) as call:
            for source, endpoint in [('12', 'pulls/12/files'), ('@42', 'commits/42')]:
                with self.subTest(source=source):
                    code, out, err = self.cli('paths', source, '/2999', '-R', 'a/b', '--json', '--use-rest')
                    self.assertEqual(code, 0, err)
                    self.assertEqual(json.loads(out), {'paths': ['dir/2999'], 'possibly_incomplete': True})
                    self.assertIn('repos/a/b/' + endpoint + '?per_page=100', call.call_args.args[0])
            self.assertEqual(
                json.loads(self.cli('paths', 12, 'none', '--json')[1]),
                {'paths': [], 'possibly_incomplete': True},
            )

    def test_checks_keep_order_duplicate_counts_and_exit_status(self):
        rows = [
            dict(name=n, bucket='pending', state='QUEUED') for n in ['one', 'one', 'two', 'one', 'tab\there']
        ]
        rows.append(dict(name='ok', bucket='pass', state='SUCCESS'))
        with patch(
            'cops_github_reads.run', return_value=subprocess.CompletedProcess([], 8, json.dumps(rows), '')
        ):
            self.assertEqual(
                self.cli('checks', 5, 'pending')[:2], (8, '[pending\tQUEUED]\n2\tone\ntwo\none\ntab\\there\n')
            )
            with tempfile.TemporaryDirectory() as d:
                dest = Path(d) / 'checks.json'
                code, out, _ = self.cli('checks', 5, 'pending', '--save', dest, '--json')
                self.assertEqual(code, 8)
                self.assertEqual(json.loads(out)['rows'], rows[:-1])
                self.assertEqual(json.loads(dest.read_text())['rows'], rows[:-1])
            self.assertEqual(self.cli('checks', 5, 'fail')[:2], (8, ''))

    def test_step_status_runs_retain_gaps_empty_jobs_and_filtered_failures(self):
        steps = [
            {'number': n, 'name': f's{n}', 'status': 'completed', 'conclusion': 'success'} for n in [1, 3, 8]
        ]
        steps.append({'number': 9, 'name': 'late\tstep', 'status': 'completed', 'conclusion': 'failure'})
        jobs = [{'name': 'A', 'steps': steps}, {'name': 'B', 'steps': None}]
        with patch('cops_github_reads.gh_json', return_value={'jobs': jobs}):
            code, out, err = self.cli('steps', 4)
            self.assertEqual(code, 0, err)
            self.assertEqual(
                out,
                'A\n\t[completed\tsuccess]\n\t1\ts1\n\t3\ts3\n\t8\ts8\n\t9\tlate\\tstep\tcompleted\tfailure\nB\n',
            )
            self.assertEqual(
                json.loads(self.cli('steps', 4, 'failure', '--json')[1]),
                {'jobs': [{'name': 'A', 'steps': steps[-1:]}]},
            )
            self.assertEqual(self.cli('steps', 4, 'in_progress')[:2], (0, ''))

    def test_workflow_limit_after_filter_including_later_pages(self):
        rows = [
            {'id': 1, 'name': 'docs', 'state': 'active'},
            {'id': 2, 'name': 'MAIN', 'state': 'disabled_manually'},
        ]
        pages = json.dumps(rows[:1]) + '\n' + json.dumps(rows[1:])
        with patch(
            'cops_github_reads.run', return_value=subprocess.CompletedProcess([], 0, pages, '')
        ) as call:
            self.assertEqual(
                json.loads(self.cli('workflows', 'main', '-n', 1, '--json')[1]), {'rows': rows[1:]}
            )
            self.assertIn('--paginate', call.call_args.args[0])

    def test_body_lines_literal_with_trailing_whitespace_and_no_match(self):
        body = 'literal.*\nnot relevant\n\nliteral.* again  \n'
        with patch('cops_brief.run', return_value=subprocess.CompletedProcess([], 0, json.dumps(body), '')):
            self.assertEqual(self.cli('body', 5, '.*')[:2], (0, '1:literal.*\n4:literal.* again  \n'))
            self.assertEqual(json.loads(self.cli('body', 5, '--json')[1]), {'body': body})
            self.assertEqual(self.cli('body', 5, 'unmatched')[:2], (1, ''))
