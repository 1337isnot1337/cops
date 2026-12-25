"""The build caches bytecode that runs with PYTHONDONTWRITEBYTECODE can only read."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(sys.platform == 'linux' and shutil.which('make') and shutil.which('python3'),
                     'needs Linux and make')
class BuildBytecodeTests(unittest.TestCase):
    def test_bytecode_is_cached_and_a_failed_compile_is_retried(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        shutil.copy(ROOT / 'Makefile', root)
        (root / 'src').mkdir()
        sources = [root / 'cops.py', root / 'src/cops_one.py']
        for path in sources:
            path.write_text('value = 1\n')

        def make(*args):
            return subprocess.run(['make', *args, 'build/bytecode'], cwd=root, capture_output=True,
                                  env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'}).returncode

        def cached():
            # The build uses python3 from PATH, which may differ from the test interpreter.
            return sorted(path.name.split('.')[0] for path in root.glob('**/__pycache__/*.pyc'))

        self.assertEqual(make('-s'), 0)
        self.assertEqual(cached(), ['cops', 'cops_one'])
        self.assertEqual(make('-q'), 0)

        later = (root / 'build/bytecode').stat().st_mtime + 5
        sources[1].write_text('def (\n')
        os.utime(sources[1], (later, later))
        self.assertEqual(make('-s'), 2)
        self.assertEqual(make('-q'), 1)


if __name__ == '__main__':
    unittest.main()
