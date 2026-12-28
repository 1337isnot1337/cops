"""Read fixture bodies and the test outline together, without importing a module."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SOURCE = '''raise RuntimeError("never import a test module")
@pytest.fixture(
    scope="module",
)
def cache():
    return 42

class Tests:
    @mark.use("@fixture")
    @fixture
    async def data(self):
        return 43

    def test_use(self, cache, data):
        assert cache != data

@other.fixture
def alt(): return 44

@fixture_like
def skipped(): return 45

@factory().fixture
def dynamic(): return 46
'''


class DecoratorOutline(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / 'test_api.py').write_bytes(SOURCE.replace('\n', '\r\n').encode())

    def cli(self, *args, status=0):
        env = dict(os.environ, XDG_RUNTIME_DIR=str(self.root), COPS_SOURCE_CACHE='1')
        result = subprocess.run([sys.executable, '-S', ROOT / 'cops.py', *args, 'test_api.py'],
                                cwd=self.root, env=env, capture_output=True, timeout=20)
        self.assertEqual(result.returncode, status, result.stderr)
        return result.stdout.decode().replace('\r\n', '\n')

    def test_invalid_decorator_selectors(self):
        for selector in ('@', '@@test', '@test.', '@.fixture', '@f()', 'name,@x,,other', '@$bad'):
            self.assertEqual(self.cli('28', '-x', selector, status=2), '')
        self.cli('28', '-tx', '@fixture', status=2)
        self.cli('28', '-cx', '@fixture', status=2)

    def test_cached_outline_matches_real_decorators_and_can_mix_names(self):
        plain = self.cli('28')
        text = self.cli('28', '-x', '@fixture')
        self.assertIn('@pytest.fixture(\n    scope="module",\n)\ndef cache():\n    return 42', text)
        self.assertIn('    @mark.use("@fixture")\n    @fixture\n    async def data', text)
        self.assertIn('def alt(): return 44', text)
        self.assertIn(' .test_use(self, cache, data)', text)
        for body in ('assert cache', 'return 45', 'return 46'):
            self.assertNotIn(body, text)
        self.assertEqual(self.cli('28'), plain)
        mixed = json.loads(self.cli('528', '-lx@pytest.fixture,Tests.test_use'))
        self.assertEqual([s['name'] for s in mixed['symbols'] if 'source' in s], ['cache', 'Tests.test_use'])

    def test_paged_outline_saves_all_matching_bodies_on_large_modules(self):
        with (self.root / 'test_api.py').open('ab') as f:
            f.write(b'# one more line\n' * 5000 + b'@fixture\ndef late(): return 99\n')
        page = json.loads(self.cli('528', '-x', '@fixture', '-n1', '--save', 'all.json'))
        self.assertEqual(page['next'], 1)
        self.assertEqual([r['name'] for r in page['symbols']], ['cache'])
        saved = json.loads((self.root / 'all.json').read_bytes())
        self.assertEqual([s['name'] for s in saved['symbols'] if 'source' in s],
                         ['cache', 'Tests.data', 'alt', 'late'])
        self.assertEqual(saved, json.loads(self.cli('528', '--expand=@fixture')))
