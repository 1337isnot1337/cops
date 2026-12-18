"""Check source windows even on platforms without ripgrep or native parsers."""
import contextlib
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import cops
import cops_source


class ScopeContextTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(contextlib.chdir(directory))
        self.enterContext(patch.dict(os.environ, COPS_SOURCE_CACHE='0'))
        Path('code.py').write_bytes(b'class Client:\r\n    def get(self):\r\n        retry()\r\n'
                                    b'        return retry()\r\n    def other(self): pass\r\n')

    def test_context_stays_in_the_smallest_declaration(self):
        blocks, errors = cops_source.scope_blocks({'code.py': [(3, 3), (4, 4)]}, True, mark=True, context=8)
        self.assertEqual(errors, [])
        self.assertEqual(list(cops_source.render_scopes(blocks, True)),
                         ['2-4 Client.get', '@@2-4:3,4', '    def get(self):', '        retry()',
                          '        return retry()'])

    def test_explicit_zero_is_different_from_the_whole_declaration(self):
        parser = cops.parser('match')
        for flags, expect in (('-S', None), ('-SC0', 0)):
            args = parser.parse_args(['match', flags, 'retry', 'code.py'])
            self.assertEqual(args.context, expect)
            blocks, errors = cops_source.scope_blocks({'code.py': [(4, 4)]}, True, mark=True, context=args.context)
            self.assertFalse(errors)
            text = list(cops_source.render_scopes(blocks, True))
            if expect is None:
                self.assertIn('    def get(self):', text)
            else:
                self.assertEqual(text, ['2-4 Client.get', '4:        return retry()'])
