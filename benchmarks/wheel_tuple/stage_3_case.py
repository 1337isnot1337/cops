"""Subtracting a missing tag is a no-op on a valid wheel."""

import os
from pathlib import Path
import shutil
import subprocess
import sys


def test_subtract_absent_python_tag(tmp_path):
    project = Path(__file__).resolve().parents[1]
    wheel = tmp_path / 'test-1.0-py2.py3-none-any.whl'
    shutil.copyfile(project / 'tests/testdata' / wheel.name, wheel)
    original = wheel.read_bytes()
    proc = subprocess.run(
        [sys.executable, '-m', 'wheel', 'tags', '--python-tag=-py7', str(wheel)],
        env={**os.environ, 'PYTHONPATH': str(project / 'src')},
        capture_output=True,
    )
    assert (proc.returncode, proc.stderr) == (0, b'')
    assert wheel.read_bytes() == original
