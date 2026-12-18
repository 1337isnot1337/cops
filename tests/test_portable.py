"""Exercise the Python CLI as a subprocess without a compiler or optional packages."""
import hashlib
from importlib.util import find_spec
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

CLI = Path(__file__).resolve().parents[1] / 'cops.py'


class PortableTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='cops cli ')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def cli(self, *args, status=0):
        env = dict(os.environ, XDG_STATE_HOME=str(self.root), XDG_RUNTIME_DIR=str(self.root), NO_COLOR='1',
                   TEMP=str(self.root), TMPDIR=str(self.root), TMP=str(self.root),
                   PYTEST_DISABLE_PLUGIN_AUTOLOAD='1', PYTEST_PLUGINS='', PYTEST_ADDOPTS='')
        p = subprocess.run([sys.executable, '-S', CLI, *map(str, args)], cwd=self.root, env=env,
                           capture_output=True, timeout=20)
        self.assertEqual(p.returncode, status, (args, p.stderr))
        return p.stdout

    def test_isolated_source_read_can_recover_large_output(self):
        body = 'def example():\n' + '    expression()\n' * 500
        (self.root / 'large.py').write_bytes(body.encode())
        env = dict(os.environ, XDG_STATE_HOME=str(self.root), COPS_TEXT_GZIP='0')
        result = subprocess.run([sys.executable, '-IBS', CLI, '29', '-r0', 'example', 'large.py'],
                                env=env, cwd=self.root, capture_output=True, timeout=20)
        self.assertEqual((result.returncode, result.stderr), (0, b''))
        self.assertIn(b'Full text: ', result.stdout)
        saved = Path(result.stdout.decode().split('Full text: ')[-1].strip())
        self.assertTrue(saved.is_relative_to(self.root))
        self.assertEqual(saved.read_text(encoding='utf-8'), '1-501\n' + body.rstrip())

    @unittest.skipUnless(os.name == 'posix', 'POSIX control sockets')
    def test_ssh_sharing_only_with_short_socket_paths(self):
        with patch.object(sys, 'path', [str(CLI.parent), str(CLI.parent / 'src'), *sys.path]):
            import cops_remote
        with patch.dict(os.environ, XDG_RUNTIME_DIR='/tmp'), patch.object(cops_remote, 'private_dir') as private:
            argv, reuse = cops_remote.ssh_argv('fixture')
        self.assertTrue(reuse)
        self.assertIn('ControlMaster=auto', argv)
        private.assert_called_once()
        runtime = self.root / ('x' * 70)
        with patch.dict(os.environ, XDG_RUNTIME_DIR=str(runtime)):
            argv, reuse = cops_remote.ssh_argv('fixture')
        self.assertFalse(reuse)
        self.assertFalse(runtime.exists())
        self.assertIn('ControlMaster=no', argv)
        self.assertIn('ControlPath=none', argv)

    @unittest.skipUnless(find_spec('pytest'), 'pytest is optional')
    def test_pytest_status_and_logs(self):
        (self.root / 'test_sample.py').write_text(
            'def test_ok(): pass\ndef test_bad(): assert False, "failure marker"\n', encoding='utf-8')
        ok = json.loads(self.cli(526, '-q', 'test_sample.py::test_ok'))
        self.assertEqual(ok['exit_code'], 0)
        self.assertNotIn('log', ok)
        self.assertFalse(list(self.root.glob('cops-pytest-*')))

        failed = json.loads(self.cli(526, '-q', 'test_sample.py::test_bad', status=1))
        self.assertEqual(failed['exit_code'], 1)
        log = Path(failed['log'])
        self.assertEqual(log.parent.resolve(), self.root.resolve())
        self.assertIn(b'failure marker', log.read_bytes())

    def test_optional_positional_after_flags(self):
        (self.root / 'data').write_text('{"items":[{"name":"a"},{"name":"b"}]}')
        self.assertEqual(self.cli(117, 'data', '-p', 'items', 'name'),
                         self.cli(117, 'data', 'name', '-p', 'items'))
        self.assertEqual(json.loads(self.cli('fs', 'latest', '.', '--json', '1'))['names'], ['data'])
        self.cli(117, 'data', '-p', 'items', 'name', 'extra', status=2)

    def test_binary_metadata_and_directory(self):
        data = b'\x00\x1a\r\n\xff'
        (self.root / 'a file').write_bytes(data)
        (self.root / '.private').touch()
        self.assertEqual(json.loads(self.cli(621))['names'], ['a file'])
        row, = json.loads(self.cli(626, '-lH', 'a file'))['files']
        self.assertEqual((row['lines'], row['size'], row['hash']),
                         (2, len(data), hashlib.sha256(data).hexdigest()))
        self.assertEqual(self.cli(114, '-b', 'a file:2'), b'\\udcff\n')

    def test_tail_absolute_numbers_bytes_and_save(self):
        path = self.root / 'log text'
        last = 'café 🎉'.encode()
        path.write_bytes(b'x\n' * 80000 + b'a\r\n\n' + last)
        self.assertEqual(self.cli(11, '-t3', path), b'a\r\n\n' + last + b'\n')
        self.assertEqual(self.cli(11, '-nt1', path), b'80003\t' + last + b'\n')
        self.assertEqual(self.cli(19, '-C0', f'{path}:80003'), b'80003:' + last + b'\n')
        self.assertEqual(json.loads(self.cli(519, f'{path}:90000', status=1))['line_count'], 80003)
        self.cli(11, '-t2', path, '--save', 'saved.json')
        self.assertEqual(json.loads((self.root / 'saved.json').read_bytes())['first'], 80002)
        self.assertEqual(self.cli(114, '-b', f'{path}:-1'), last + b'\n')
        preview = self.cli(114, '-p1', f'{path}:1-80003')
        self.assertEqual(preview, b'@@1-1\nx\n... 2-80002\n@@80003-80003\n' + last + b'\n')
        row, = json.loads(self.cli(614, '-b', f'{path}:-1'))['blocks']
        self.assertEqual((row['first'], row['lines']), (80003, [last.decode()]))

    def test_suffix_across_block_boundaries(self):
        path = self.root / 'events'
        for n in (65535, 65536, 65537):
            path.write_bytes(b'x\n' * 55000 + b'y' * n + b'\nend\n')
            self.assertEqual(self.cli(11, '-t1', path), b'end\n')
            doc = json.loads(self.cli(511, '-t2', path))
            self.assertEqual((doc['first'], doc['lines']), (55001, ['y' * n, 'end']))

    def test_notes_source_and_jsonl(self):
        (self.root / 'a.md').write_text('Café test\n', encoding='utf-8')
        self.assertIn('Café'.encode(), self.cli(4, '--dir', '.', 'test'))
        (self.root / 'source.py').write_bytes(b'def target():\n    return 123\n')
        self.assertIn(b'return 123', self.cli(27, 'target', 'source.py'))
        (self.root / 'data.jsonl').write_bytes(b'{"a":1}\r\n{"a":2}')
        self.assertEqual(json.loads(self.cli(616, '-tn1', 'data.jsonl', 'a'))['rows'], [{'a': 2}])

    def test_full_output_is_recoverable(self):
        data = ('🎉' * 6200 + '\r\nend').encode()
        (self.root / 'long').write_bytes(data)
        out = self.cli(11, 'long').decode()
        self.assertLessEqual(len(out), 6000)
        full = Path(out.rsplit('Full text: ', 1)[1].rstrip('\n'))
        self.assertEqual(full.read_bytes(), data)


if __name__ == '__main__':
    unittest.main()
