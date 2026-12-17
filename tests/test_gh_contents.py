"""Line selections on a fetched file keep the exact revision in the result."""
import base64
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import cops
import cops_github_reads


class ContentRanges(unittest.TestCase):
    def read(self, *args, large=False, valid=True):
        text = 'before\nmiddle\r\n\n🍋\nlast'
        item = dict(type='file', sha='a' * 40, encoding='none' if large else 'base64',
                    content=base64.encodebytes(text.encode()).decode())
        replies = [SimpleNamespace(stdout=json.dumps(item)), SimpleNamespace(stdout=text)]
        with patch.object(cops_github_reads, 'run', side_effect=replies) as gh:
            with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
                code = cops.main(list(args))
            if not valid:
                gh.assert_not_called()
                self.assertEqual(code, 2)
                return err.getvalue()
            self.assertEqual((code, err.getvalue()), (0, ''))
            self.assertEqual(gh.call_count, 2 if large else 1)
            if large:
                self.assertIn('repos/{owner}/{repo}/git/blobs/' + item['sha'], gh.call_args.args[0])
        return out.getvalue()

    def test_lines_and_raw_file(self):
        self.assertEqual(self.read('62', 'file'), 'before\nmiddle\r\n\n🍋\nlast')
        self.assertEqual(self.read('62', 'file', '2', '4', '-n'), '2\tmiddle\r\n3\t\n4\t🍋\n')
        self.assertEqual(self.read('62', 'file', '4'), '🍋\n')
        self.assertEqual(self.read('62', 'file', '5', '20', large=True), 'last\n')
        self.assertEqual(self.read('62', 'file', '8'), '')
        self.assertIn('first line', self.read('62', 'file', '9', '8', valid=False))

    def test_version_and_complete_save(self):
        with tempfile.TemporaryDirectory() as d:
            dst = Path(d) / 'file.json'
            result = json.loads(self.read('562', 'file', '2', '3', '--save', str(dst)))
            self.assertEqual(result['sha'], 'a' * 40)
            self.assertEqual((result['first'], result['lines']), (2, ['middle\r', '']))
            self.assertEqual(json.loads(dst.read_text()), dict(path='file', sha='a' * 40,
                                                              text='before\nmiddle\r\n\n🍋\nlast'))
