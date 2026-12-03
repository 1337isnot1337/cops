import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


RUNNER = Path(__file__).resolve().parents[1] / 'benchmarks' / 'agents.py'
DEFAULT = 'Shell has cops. Run 8 KEYWORDS to find compact operations, 8 ID for operands. Use when helpful.'


class AgentPrimerTests(unittest.TestCase):
    def test_exact_treatment_only_primer_and_resume(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tasks = root / 'fixtures.py'
            tasks.write_text("TASKS = {'demo': 'inspect'}\n"
                             "def build(task, directory, seed): return TASKS[task]\n"
                             "def grade(task, directory, final, *, seed): return True, ''\n")
            adapter = root / 'adapter.py'
            adapter.write_text(
                "import sys\n"
                "def launch(arm, directory, private_directory, prompt, model, effort):\n"
                "    (private_directory / 'prompt').write_bytes(prompt.encode())\n"
                "    return [sys.executable, '-c', 'print(42)'], {}\n"
                "def parse(private_directory, stdout_path): return {'final': stdout_path.read_text()}\n"
            )
            primerfile = root / 'primer'
            primerfile.write_bytes('Taught.\r\nCafé.\r\n'.encode())
            for name, flags, expected in [
                ('default', [], DEFAULT.encode()),
                ('custom', ['--treatment-primer-file', primerfile], primerfile.read_bytes()),
            ]:
                with self.subTest(name=name):
                    out = root / name
                    cmd = [sys.executable, RUNNER, '--out', out, '--tasks-module', tasks,
                           '--adapter', adapter, '--model', 'fixture', '--effort', 'low',
                           '--seeds', '10', *flags]
                    subprocess.run(cmd, check=True, capture_output=True)
                    plan = json.loads((out / 'plan.json').read_text())
                    self.assertEqual(plan['primer'].encode(), expected)
                    self.assertEqual(plan['primer_sha256'], hashlib.sha256(expected).hexdigest())
                    for pos, arm in enumerate(plan['pairs'][0]['arms'], 1):
                        sent = out / 'pairs' / '00001' / str(pos) / 'prompt'
                        self.assertEqual(sent.read_bytes(), (expected + b'\n\n' if arm == 'treatment' else b'') + b'inspect')
                    self.assertEqual(subprocess.run(cmd + ['--resume'], capture_output=True, check=True).stdout, b'')
                    if flags:
                        primerfile.write_bytes(expected + b' ')
                        result = subprocess.run(cmd + ['--resume'], capture_output=True)
                        self.assertEqual(result.returncode, 2)
                        self.assertIn(b'original plan', result.stderr)
