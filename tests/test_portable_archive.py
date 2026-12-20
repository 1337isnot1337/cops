"""Offline checks for the Python-only COPS distribution."""
import ast
import hashlib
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
    archive_bytes = None

    def invoke(self, script, *args, status=0):
        # Ignore site packages and PYTHONPATH. No Git, native reader or other
        # command on PATH should be needed to build or read Python sources.
        env = {'PATH': '', 'HOME': str(self.work)}
        if 'SystemRoot' in os.environ:
            env['SystemRoot'] = os.environ['SystemRoot']
        result = subprocess.run([sys.executable, '-EBS', script, *args], cwd=self.work,
                                env=env, capture_output=True, text=True, encoding='utf-8', timeout=20)
        self.assertEqual(result.returncode, status, result.stderr)
        return result.stderr if status else result.stdout

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='portable cops ')
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.archive = self.work / 'python only.zip'
        # Only the original ZIP bytes are shared. Tests edit their own copies.
        if self.archive_bytes is None:
            self.invoke(ROOT / 'tools/portable.py', self.archive)
            type(self).archive_bytes = self.archive.read_bytes()
            self.addClassCleanup(setattr, type(self), 'archive_bytes', None)
        else:
            self.archive.write_bytes(self.archive_bytes)
        with ZipFile(self.archive) as bundle:
            bundle.extractall(self.work)

    def copy_builder(self):
        for name in ('tools/portable.py', 'native/worker_index.py'):
            (self.work / name).parent.mkdir(exist_ok=True)
            shutil.copyfile(ROOT / name, self.work / name)

    def test_reproducible_public_sources_and_worker_index(self):
        index = 'build/worker-index.json'
        sources = cli_sources()
        with ZipFile(self.archive) as bundle:
            self.assertEqual(bundle.namelist(), sorted([*sources, 'LICENSE.md', 'NOTICE',
                                                        'native/install_parsers.py', 'requirements-parsers.txt',
                                                        'tools/checked_task.py', 'tools/checked_patch.py',
                                                        'tools/codex_reply.py', 'tools/read_batch.py', index]))
            for info in bundle.infolist():
                self.assertEqual(info.compress_type, ZIP_DEFLATED)
                self.assertEqual(info.date_time, (1980, 1, 1, 0, 0, 0))
                self.assertEqual(info.external_attr >> 16, 0o100644)
                if info.filename != index:
                    self.assertEqual(bundle.read(info), (ROOT / info.filename).read_bytes())
            plans = json.loads(bundle.read(index))
        self.assertIn('cops.job_status', plans)
        self.assertIn('cops_inspect.service_log', plans)
        for plan in plans.values():
            for name, (digest, spans) in plan.items():
                path = 'src/cops_core.py' if name == 'cops' else f'src/{name}.py'
                self.assertIn(path, sources)
                text = (self.work / path).read_text(encoding='utf-8')
                expected = hashlib.sha256(text.encode() + json.dumps(spans).encode()).hexdigest()
                self.assertEqual(digest, expected)

        # Rebuild from the extracted files with different metadata and local extras.
        self.copy_builder()
        os.utime(self.work / 'cops.py', (1000000000, 1000000000))
        (self.work / 'cops_personal.py').write_text('raise RuntimeError()')
        (self.work / 'src/cops_private.py').write_text('raise RuntimeError()')
        (self.work / 'src/shlex.py').write_text('raise RuntimeError("local import")')
        (self.work / index).write_text('stale')
        (self.work / 'build/cops.py').write_text('stale')
        second = self.work / 'second.zip'
        self.invoke('tools/portable.py', second)
        self.assertEqual(self.archive.read_bytes(), second.read_bytes())

    @unittest.skipUnless(os.name == 'posix', 'requires unprivileged symlinks')
    def test_symlinked_inputs_do_not_replace_archive(self):
        self.copy_builder()
        before = self.archive.read_bytes()
        for name in ('src', 'native', 'cops.py', 'LICENSE.md', 'NOTICE'):
            source = self.work / name
            target = source.rename(self.work / (name + '.original'))
            source.symlink_to(target)
            error = self.invoke('tools/portable.py', self.archive, status=2)
            self.assertIn('expected a regular file', error)
            self.assertEqual(self.archive.read_bytes(), before)
            source.unlink()
            target.rename(source)

    def test_offline_source_reads(self):
        self.assertIn('--check', self.invoke('tools/checked_task.py', '--help'))
        (self.work / 'api.h').write_text('int read(void);')
        error = self.invoke('cops.py', '28', '-p', 'api.h', status=2)
        self.assertIn('native/install_parsers.py', error)
        self.assertFalse((self.work / 'build/grammars').exists())
        source = self.work / 'sample file.py'
        body = 'def square(x):\n    return x * x'
        source.write_text(body + '\n\nvalue = square(3)\n', encoding='utf-8')
        self.assertEqual(self.invoke('cops.py', '27', 'square', source.name), f'1-2\n{body}\n')
        self.assertEqual(self.invoke('tools/read_batch.py', '27', 'square', source.name,
                                     '::', '11', source.name, '4'), f'1-2\n{body}\nvalue = square(3)\n')
        self.assertEqual(self.invoke('cops.py', '55', '54', 'square', source.name, '::', '11', source.name, '4'),
                         'square=2\n1:def square(x):\nvalue = square(3)\n')
        result = json.loads(self.invoke('cops.py', '529', 'square', source.name))
        self.assertEqual(result['definitions'][0]['source'], body)
        self.assertEqual(result['references'][0]['line'], 4)
        self.assertEqual(self.invoke('cops.py', '114', '-C0', source.name + ':1,4'),
                         '@@1-1\ndef square(x):\n@@4-4\nvalue = square(3)\n')
        self.assertIn('task_context', self.invoke('cops.py', '28', '-l', 'src/cops_brief.py'))
