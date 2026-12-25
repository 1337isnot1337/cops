import contextlib
import importlib.util
import io
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import cops

ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / 'build/cops'


@unittest.skipUnless(BINARY.is_file(), 'requires built CLI')
@unittest.skipUnless((ROOT / 'build/grammars/markdown_it').is_dir() or importlib.util.find_spec('markdown_it'),
                     'make parsers for Markdown')
class SectionHandoffTests(unittest.TestCase):
    def setUp(self):
        if '113' not in subprocess.check_output([BINARY, '--native-ids'], text=True).split():
            self.skipTest('requires md4c and utf8proc')
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(contextlib.chdir(tmp.name))

    def compare(self, data, *queries, native):
        Path('guide.md').write_bytes(data)
        # The Python reader needs PATH to start, so an empty one proves a native answer.
        env = {**os.environ, 'PATH': ''} if native else None
        for args in [['113', 'guide.md'], ['613', '-l', 'guide.md'], ['113', '-t', 'guide.md'],
                     *(['613', 'guide.md', *titles] for titles in queries)]:
            with self.subTest(data=data, args=args):
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    status = cops.main(args)
                p = subprocess.run([BINARY, *args], env=env, capture_output=True)
                self.assertEqual((p.returncode, p.stdout, p.stderr),
                                 (status, out.getvalue().encode(), err.getvalue().encode()))

    def test_rules_in_fences_and_below_bullets_stay_native(self):
        for text in [
            # YAML front matter as an example, with a rule after the closing fence.
            '# Üsage\n\n```yaml\n---\nname: x\n---\n# no\n```\n---\n\n## Next\nB\n',
            '# Top\n~~~~md\nTitle\n===\n~~~\n```\nOther\n---\n~~~~  \n## Next\nB\n',
            '# Top\n```\n```\n```\ntext\n---\n```\n## Next\nB\n',
            '# Top\n  ```\n  a\n\n   ---\n  b\n  ---\n  ```\n## Next\nB\n```\nopen\n---\n',
            '# Top\n- one\n- two\n---\n## Next\n*\tthree\n---\n   + four\n---\nB',
            '# Top\n\n- item\n\n  ```\n  a\n  ```\n---\n\n```\nb\n---\n```\n\nNext\n----\nB\n',
        ]:
            for data in [text.encode(), b'\xef\xbb\xbf' + text.replace('\n', '\r\n').encode()]:
                self.compare(data, ['Next'], ['next', 'absent'], native=True)

    def test_many_fences_stay_native(self):
        text = ''.join(f'## Part {i}\n```\nkey: {i}\n---\n```\n' for i in range(200))
        self.compare(text.encode(), ['Part 199'], native=True)

    def test_uncertain_fences_match_the_full_parser(self):
        for text in [
            # MD4C starts a comment at the tab, so it misreads the fences that follow.
            'Guide\n\t<!--\n```\n-->\n```\nBuild\n---\n',
            'Guide\n\t<!--\n\n<pre>\n-->\n```\n</pre>\nBuild\n---\n',
            'Guide\n1.\t\n   <pre>\n```\n</pre>\nBuild\n---\n',
            # The fence closed with its list item. Only MD4C knows that.
            '- a\n  ```\n  x\n\nGuide\n1.\t\n   Build\n---\n',
            # None of these lines is a fence or a bullet with text.
            'Guide\n\t<!--\n``` a`b\nBuild\n---\n',
            'Guide\n\t<!--\n    - Build\n---\n',
            '```\na\n---\n``` b\nc\n---\n    ```\nd\n---\n```\nBuild\n---\n',
        ]:
            self.compare(text.encode(), ['Build'], native=False)

    def test_more_code_blocks_than_the_native_limit(self):
        text = '```\na\n---\n```\n' * 257 + '# Last\n'
        self.compare(text.encode(), ['Last'], native=False)


if __name__ == '__main__':
    unittest.main()
