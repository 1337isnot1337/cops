"""A nested member in the upstream example wheel must unpack via the real CLI."""

import os
from pathlib import Path
import subprocess
import sys


def test_unpack_nested_archive(tmp_path):
    project = Path(__file__).resolve().parents[1]
    wheel = project / 'tests/testdata/test-1.0-py2.py3-none-any.whl'
    proc = subprocess.run(
        [sys.executable, '-m', 'wheel', 'unpack', '-d', str(tmp_path), str(wheel)],
        env={**os.environ, 'PYTHONPATH': str(project / 'src')},
        capture_output=True,
    )
    assert (proc.returncode, proc.stderr) == (0, b'')
    assert (tmp_path / 'test-1.0/hello/hello.py').is_file()
