"""Offline checks for the Python-only COPS distribution."""
import ast
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parents[1]


def cli_sources():
    """Follow even lazy imports so a new command can't silently miss a dependency."""
    pending = {'cops', 'cops_core'}
    sources = {}
    while pending:
        module = pending.pop()
        sources[module] = 'cops.py' if module == 'cops' else f'src/{module}.py'
        tree = ast.parse((ROOT / sources[module]).read_bytes())
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                pending.update(item.name for item in node.names if item.name.startswith('cops_'))
            elif isinstance(node, ast.ImportFrom) and (node.module or '').startswith('cops_'):
                pending.add(node.module)
        pending.difference_update(sources)
    return sorted(sources.values())


class PortableArchiveTests(unittest.TestCase):
    def invoke(self, script, *args):
        # Ignore site packages and PYTHONPATH. No Git, native reader or other
        # command on PATH should be needed to build or read Python sources.
        env = {'PATH': '', 'HOME': str(self.work)}
        if 'SystemRoot' in os.environ:
            env['SystemRoot'] = os.environ['SystemRoot']
        result = subprocess.run([sys.executable, '-EBS', script, *args], cwd=self.work,
                                env=env, capture_output=True, text=True, encoding='utf-8', timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='portable cops ')
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.archive = self.work / 'python only.zip'
        self.invoke(ROOT / 'tools/portable.py', self.archive)
        with ZipFile(self.archive) as bundle:
            bundle.extractall(self.work)

    def test_reproducible_public_sources_only(self):
        with ZipFile(self.archive) as bundle:
            self.assertEqual(bundle.namelist(), cli_sources())
            for info in bundle.infolist():
                self.assertEqual(info.compress_type, ZIP_DEFLATED)
                self.assertEqual(bundle.read(info), (ROOT / info.filename).read_bytes())

        # Rebuild from the extracted files with different metadata and local extras.
        (self.work / 'tools').mkdir()
        shutil.copyfile(ROOT / 'tools/portable.py', self.work / 'tools/portable.py')
        os.utime(self.work / 'cops.py', (1000000000, 1000000000))
        (self.work / 'cops_personal.py').write_text('raise RuntimeError()')
        (self.work / 'src/cops_private.py').write_text('raise RuntimeError()')
        (self.work / 'build').mkdir()
        (self.work / 'build/cops.py').write_text('stale')
        second = self.work / 'second.zip'
        self.invoke('tools/portable.py', second)
        self.assertEqual(self.archive.read_bytes(), second.read_bytes())

    def test_offline_source_reads(self):
        source = self.work / 'sample file.py'
        body = 'def square(x):\n    return x * x'
        source.write_text(body + '\n\nvalue = square(3)\n', encoding='utf-8')
        self.assertEqual(self.invoke('cops.py', '27', 'square', source.name), f'1-2\n{body}\n')
        result = json.loads(self.invoke('cops.py', '529', 'square', source.name))
        self.assertEqual(result['definitions'][0]['source'], body)
        self.assertEqual(result['references'][0]['line'], 4)
        self.assertEqual(self.invoke('cops.py', '114', '-C0', source.name + ':1,4'),
                         '@@1-1\ndef square(x):\n@@4-4\nvalue = square(3)\n')
