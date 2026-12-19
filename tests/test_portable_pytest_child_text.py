"""Keep distinct child errors separate in the compact pytest report."""
from importlib.util import find_spec
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(find_spec('pytest'), 'pytest is optional')
class ChildTextTests(unittest.TestCase):
    def test_same_child_exception_with_different_causes(self):
        self.check_child_causes(
            'try:\n    address = config["host"], config["port"]\n'
            'except KeyError as exc:\n    raise RuntimeError("invalid config") from exc\n')

    def test_same_child_wrapper_with_different_root_causes(self):
        self.check_child_causes(
            'def address():\n'
            '    try:\n        return config["host"], config["port"]\n'
            '    except KeyError as exc:\n        raise ValueError("invalid address") from exc\n'
            'try:\n    address()\n'
            'except ValueError as exc:\n    raise RuntimeError("invalid config") from exc\n')

    def check_child_causes(self, worker):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / 'worker.py').write_text(
                'import json, sys\nconfig = json.loads(sys.argv[1])\n' + worker)
            (folder / 'test_config.py').write_text(
                'import json, pytest, subprocess, sys\n'
                'a, b = {"port": 443}, {"host": "server"}\n'
                '@pytest.mark.parametrize("config,status", [\n'
                '    (a, False), (b, False), (a, True), (b, True), (a, False)])\n'
                'def test_config(config, status):\n'
                '    cmd = [sys.executable, "worker.py", json.dumps(config)]\n'
                '    p = subprocess.run(cmd, capture_output=True, text=True)\n'
                '    if status:\n        assert p.returncode == 0, p.stderr\n'
                '    else:\n        assert p.stderr == ""\n')
            env = dict(os.environ, PYTEST_ADDOPTS='', PYTEST_PLUGINS='', PYTEST_DISABLE_PLUGIN_AUTOLOAD='1',
                       TMPDIR=tmp, TMP=tmp, TEMP=tmp)
            for command in ('26', '526'):
                with self.subTest(command=command):
                    p = subprocess.run([sys.executable, str(ROOT / 'cops.py'), command, '-q'],
                                       cwd=folder, env=env, capture_output=True, text=True, timeout=30)
                    self.assertEqual(p.returncode, 1, p.stderr)
                    fields = ('host', 'port') * 2
                    if command == '526':
                        rows = json.loads(p.stdout)['failures']
                        details = [row.get('child_traceback', row['message']) for row in rows]
                        fields += ('host',)
                    else:
                        details = p.stdout.splitlines()[:-2]
                        self.assertIn('2x ', details[0])
                    self.assertEqual(len(details), len(fields))
                    for detail, field in zip(details, fields):
                        self.assertIn('RuntimeError: invalid config', detail)
                        self.assertIn(f"KeyError: '{field}'", detail)

    def test_long_child_errors_group_before_clipping(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / 'worker.py').write_text(
                'import sys\n'
                'code = \'raise RuntimeError("field " + "address." * 50 + sys.argv[1])\'\n'
                'exec(compile(code, "generated/" * 36 + "validate.py", "exec"))\n')
            (folder / 'test_child.py').write_text(
                'import subprocess, sys, pytest\n'
                '@pytest.mark.parametrize("kind", ["stderr", "status"])\n'
                '@pytest.mark.parametrize("field", ["postal_code", "postal_code", "vat_number"], ids=["a", "b", "c"])\n'
                'def test_validate(kind, field):\n'
                '    p = subprocess.run([sys.executable, "worker.py", field], capture_output=True, text=True)\n'
                '    if kind == "stderr":\n'
                '        assert p.stderr == ""\n'
                '    else:\n'
                '        assert p.returncode == 0, p.stderr\n')
            env = dict(os.environ, PYTHONPATH=str(ROOT / 'src'), PYTEST_ADDOPTS='',
                       PYTEST_DISABLE_PLUGIN_AUTOLOAD='1', PYTEST_PLUGINS='', COPS_PYTEST='1',
                       TMPDIR=tmp, TMP=tmp, TEMP=tmp)
            for cli in (['-m', 'pytest', '-p', 'cops_pytest_agent'], [str(ROOT / 'cops.py'), '26']):
                with self.subTest(cli=cli):
                    result = subprocess.run([sys.executable, *cli, '-q'], cwd=folder, env=env,
                                            capture_output=True, text=True, timeout=30)
                    self.assertEqual(result.returncode, 1, result.stderr)
                    for kind in ('stderr', 'status'):
                        self.assertIn(f'2x test_child.py::test_validate[a-{kind}] [b-{kind}]', result.stdout)
                        self.assertIn(f'test_validate[c-{kind}]', result.stdout)
                    self.assertEqual(result.stdout.count('postal_code'), 2)
                    self.assertEqual(result.stdout.count('validate.py:1 in <module> RuntimeError:'), 4)
                    self.assertEqual(result.stdout.count('vat_number'), 2)
                    self.assertNotIn('address.' * 50, result.stdout)
