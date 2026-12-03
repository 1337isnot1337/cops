import json
import os
import subprocess
import sys

import pytest


def command(args, data=b""):
    return subprocess.run([sys.executable, "-m", "packaging.marker_report", *args],
                          input=data, capture_output=True, timeout=10, env=dict(os.environ))


@pytest.mark.parametrize("mode", ["implicit", "dash", "file"])
def test_cli_valid_input(tmp_path, mode):
    document = {"targets": {"révision": {"extras": ["Fast.IO"]}}, "requirements": ['Example; extra == "fast-io"']}
    data = json.dumps(document, ensure_ascii=False).encode()
    path = tmp_path / "matrix.json"
    path.write_bytes(data)
    args = [] if mode == "implicit" else ["-"] if mode == "dash" else [str(path)]
    proc = command(args, data if mode != "file" else b"unused stdin")
    assert (proc.returncode, proc.stderr) == (0, b"")
    assert proc.stdout.endswith(b"\n")
    assert json.loads(proc.stdout) == {"targets": ["révision"], "requirements": [{
        "line": 1, "name": "example", "text": document["requirements"][0], "targets": ["révision"]}], "issues": []}


def test_cli_bad_requirement_still_reports_later_rows():
    proc = command([], b'{"targets":{},"requirements":["bad =>","okay"]}')
    assert (proc.returncode, proc.stderr) == (1, b"")
    report = json.loads(proc.stdout)
    assert report["issues"] == [{"line": 1, "text": "bad =>", "error": "invalid requirement"}]
    assert report["requirements"] == [{"line": 2, "text": "okay", "name": "okay", "targets": []}]


@pytest.mark.parametrize("data", [b"[", b'[]', b'{"targets":{}}', b'{"targets":{},"requirements":"x"}',
    b'{"targets":{},"requirements":[false]}', b'{"targets":[],"requirements":[]}',
    b'{"targets":{"a":[]},"requirements":[]}', b'{"targets":{"a":{"extras":[1]}},"requirements":[]}',
    b'{"targets":{"a":{"environment":{"os_name":1}}},"requirements":[]}', b'\xff'])
def test_invalid_documents(data):
    proc = command(["-"], data)
    assert proc.returncode == 2 and proc.stdout == b"" and proc.stderr.startswith(b"marker-report:")
    assert b"Traceback" not in proc.stderr


def test_missing_file(tmp_path):
    proc = command([str(tmp_path / "missing.json")])
    assert proc.returncode == 2 and proc.stdout == b"" and proc.stderr.startswith(b"marker-report:")
    assert b"Traceback" not in proc.stderr
