"""A bounded comment tail and its total must come from the same response."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import cops
import cops_github


class CommentTail(unittest.TestCase):
    def read(self, rows, *args):
        issue = {'comments': {'totalCount': 310 if rows else 0, 'nodes': rows}}
        reply = SimpleNamespace(stdout=json.dumps({'data': {'repository': {'issue': issue}}}))
        with patch.object(cops_github, 'run', return_value=reply) as gh, redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cops.main(list(args)), 0)
            gh.assert_called_once()
            self.assertIn('last=2', gh.call_args.args[0])
        return out.getvalue(), gh.call_args.args[0][4]

    def test_compact_tail_and_full_receipt(self):
        rows = [dict(createdAt='then', author=None, url='first', body='🍋a\nlong'),
                dict(createdAt='now', author={'login': 'dev'}, url='second', body='ok')]
        text, query = self.read(rows, '76', '1', '-cu', '-n2', '--chars', '3')
        self.assertEqual(text, '310 comments\nthen\t\tfirst\t🍋a\\n…\nnow\tdev\tsecond\tok\n')
        self.assertIn('totalCount', query)
        self.assertIn('url', query)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'comments.json'
            data, _ = self.read(rows, '576', '1', '-cu', '-n2', '--chars', '3', '--save', str(path))
            result = json.loads(data)
            self.assertEqual(result['total'], 310)
            self.assertEqual(result['rows'][0]['body'], '🍋a\n')
            self.assertTrue(result['rows'][0]['body_truncated'])
            self.assertFalse(result['rows'][1]['body_truncated'])
            self.assertEqual(json.loads(path.read_text())['rows'][0]['body'], '🍋a\nlong')

    def test_empty_tail_and_optional_fields(self):
        text, query = self.read([], '76', '1', '-n2')
        self.assertEqual(text, '')
        self.assertNotIn('totalCount', query)
        self.assertNotIn('url', query)
        self.assertEqual(self.read([], '76', '1', '-n2', '-c')[0], '0 comments\n')
