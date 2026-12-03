"""An unpacked distribution can omit the optional Build field."""

import os
from pathlib import Path
import subprocess
import sys
import zipfile


def test_pack_without_build_header(tmp_path):
    project = Path(__file__).resolve().parents[1]
    with zipfile.ZipFile(project / 'tests/testdata/test-1.0-py2.py3-none-any.whl') as f:
        f.extractall(tmp_path / 'input')
    target = tmp_path / 'out'
    target.mkdir()
    proc = subprocess.run(
        [
            sys.executable,
            '-m',
            'wheel',
            'pack',
            '-d',
            str(target),
            str(tmp_path / 'input'),
        ],
        env={**os.environ, 'PYTHONPATH': str(project / 'src')},
        capture_output=True,
        text=True,
    )
    assert (proc.returncode, proc.stderr) == (0, '')
    assert (target / 'test-1.0-py2.py3-none-any.whl').is_file()
