"""Grade a completed source snapshot with a frozen private grader outside the model session."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
from unittest.mock import patch

from preflight import sha
from wheel_ordinary import installed_context
from agent_adapter import shell_probe
from agents import fixture_hash


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for arg in ("prepared", "submission", "grader", "manifest", "out"):
        p.add_argument("--" + arg, type=Path, required=True)
    p.add_argument("--stage", type=int, choices=(1, 2, 3), required=True)
    a = p.parse_args()
    reg = json.loads(a.manifest.read_text())
    if sha(a.grader) != reg["submissions_grader"]:
        raise ValueError("frozen grader digest differs")
    out = a.out.resolve()
    out.mkdir(mode=0o700)
    work = out / "work"
    work.mkdir()
    shutil.copytree(a.submission.resolve() / "src", work / "src", symlinks=True,
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copyfile(a.grader, work / "grader.py")
    blank = out / "empty"
    blank.mkdir()
    ctx = installed_context(out, a.prepared.resolve() / "runtime/shell", True)
    with patch.dict(os.environ, {"CODEX_HOME":str(blank)}):
        cmd, env = shell_probe("control", work, out, f"python -I -B /work/grader.py /work {a.stage}", context=ctx)
        run = subprocess.run(cmd, env=env, capture_output=True, timeout=90)
    (out / "stderr.log").write_bytes(run.stderr)
    report = json.loads(run.stdout)
    if (report["stage"] != a.stage or run.returncode not in (0,1) or
        (run.returncode == 0) != (report["passed"] == report["total"])):
        raise ValueError("unexpected grading receipt")
    report["submission_sha256"] = fixture_hash(a.submission.resolve())
    report["grader_sha256"] = reg["submissions_grader"]
    (out / "grade.json").write_text(json.dumps(report, indent=2)+"\n")
    print(f'{report["passed"]}/{report["total"]}')
    return run.returncode


if __name__ == "__main__":
    raise SystemExit(main())
