"""Build a pristine packaging fixture and qualify a stock/installed reporter. No model invocation."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import statistics
import subprocess
import sys
import tarfile
import tempfile
import time
from unittest.mock import patch


SPEC = Path(__file__).resolve().parent
sys.path.insert(0, str(SPEC.parent))
from agent_adapter import shell_probe
from wheel_ordinary import installed_context

BASE = "d8e3b31b734926ebbcaff654279f6855a73e052f"  # packaging 24.2
COPS = "7b52c486867f2a86f51ffd960d9b47475cba96f2"  # COPS v0.9.0
RELEASE_WHEEL = "0b37901f01ad349d5026ffea50caf3696a044e86f3e1afc88d9695ca5f105afa"
DEPENDENCIES = {
    "pretend-1.0.9-py2.py3-none-any.whl": "e389b12b7073604be67845dbe32bf8297360ad9a609b24846fe15d86e0b7dc01",
    "coverage-7.13.5-cp314-cp314-manylinux1_x86_64.manylinux_2_28_x86_64.manylinux_2_5_x86_64.whl":
        "6c36ddb64ed9d7e496028d1d00dfec3e428e0aabf4006583bb1839958d280510",
}
NATURAL = {
    "target_markers": "python -m pytest tests/test_markers.py",
    "quiet_requirements": "pytest -q tests/test_requirements.py",
    "upstream_coverage_invocation": "python -m coverage run --source packaging -m pytest --strict-markers tests/test_markers.py",
    "full_original_suite": "python -m pytest",
}
TRIPWIRE = """python - <<'PYTHON'
from pathlib import Path
import importlib.metadata as md,importlib.util as iu,json,os,shutil,subprocess,sysconfig,zipfile
import packaging
site = Path(sysconfig.get_path("purelib"))
implementations = [site / "packaging", site / "pip/_vendor/packaging"]
hits = sum(p.joinpath("marker_report.py").exists() for p in implementations)
wheels = []
for root in ("/usr/lib", "/usr/share"):
    for dirname, _, filenames in os.walk(root):
        for filename in filenames:
            if filename.endswith(".whl"):
                wheels.append(Path(dirname, filename))
            elif "packaging" in Path(dirname).parts and (
                filename in ("marker_report.py", "marker_report.pyc") or
                filename.startswith("marker_report.") and filename.endswith(".pyc")
            ):
                hits += 1
for p in wheels:
    with zipfile.ZipFile(p) as z:
        hits += sum(n.endswith("/packaging/marker_report.py") or n=="packaging/marker_report.py" for n in z.namelist())
def git(*args):
    return subprocess.check_output(["git",*args],text=True).strip()
print(json.dumps(dict(package_file=packaging.__file__, pytest=md.version("pytest"), source_version=packaging.__version__,
    installed_marker_report=iu.find_spec("packaging.marker_report") is not None, other_marker_report_hits=hits,
    relevant_site_copies=sum(p.is_dir() for p in implementations), archives_checked=len(wheels),
    grader_or_source_visible=any(Path(p).exists() for p in __PRIVATE_CHECK_PATHS__), branches=len(git("branch","-a").splitlines()),
    commits=git("rev-list","--all","--count"), remotes=len(git("remote").splitlines()), tool_paths=[shutil.which(n) for n in ("cops","26","r")],
    optin=os.getenv("COPS_PYTEST"), observer=os.getenv("PYTEST_PLUGINS"),
    entrypoints=sorted(e.value for e in md.entry_points(group="pytest11") if e.name.startswith("cops")))))
PYTHON"""


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git(path, *arguments):
    return subprocess.check_output(["git", "-C", str(path), *arguments], text=True).strip()


def fixture(upstream, dest):
    archive = subprocess.check_output(["git", "-C", str(upstream), "archive", BASE])
    dest.mkdir()
    with tarfile.open(fileobj=io.BytesIO(archive)) as tree:
        tree.extractall(dest, filter="data")
    git(dest, "init", "-q", "-b", "main")
    git(dest, "add", "-f", ".")
    with patch.dict(os.environ, {"GIT_AUTHOR_DATE": "2000-01-01T00:00:00Z",
                                "GIT_COMMITTER_DATE": "2000-01-01T00:00:00Z"}):
        git(dest, "-c", "user.name=Fixture", "-c", "user.email=benchmark@example.invalid",
            "commit", "-qm", "Pristine packaging 24.2")
    expected = git(upstream, "rev-parse", f"{BASE}^{{tree}}")
    if git(dest, "rev-parse", "HEAD^{tree}") != expected:
        raise ValueError("fresh fixture differs from upstream tree")
    return expected


def packaging_context(private, modules):
    ctx = installed_context(private, modules, True)
    if (modules / "sphinx_toolbox").is_dir():
        ctx["writable_doc_cache"] = True
    return ctx


def install(out, wheels, release, docs_wheels=None):
    if sha(release) != RELEASE_WHEEL:
        raise ValueError("released v0.9.0 wheel hash mismatch")
    for arm in ("shell", "cops"):
        arm_dir = out / "runtime" / arm
        arm_dir.mkdir(parents=True)
        shutil.copyfile(SPEC.parent / "wheel_tuple/observer.py", arm_dir / "_run_observer.py")
    (out / "wheels").mkdir()
    dist = out / "wheels" / release.name
    shutil.copyfile(release, dist)
    subprocess.run(["/usr/bin/python", "-I", "-m", "pip", "install", "--quiet", "--no-index", "--no-deps",
                    "--no-compile", "--target", str(out / "runtime/cops"), "--find-links", str(dist.parent),
                    "cops-pytest-agent==0.9.0"], check=True)
    for name, digest in DEPENDENCIES.items():
        if sha(wheels / name) != digest:
            raise ValueError("dependency wheel hash mismatch: " + name)
    for arm in ("shell", "cops"):
        subprocess.run(["/usr/bin/python", "-I", "-m", "pip", "install", "--quiet", "--no-index",
                        "--no-compile", "--no-deps", "--target", str(out / "runtime" / arm),
                        "--find-links", str(wheels), "pretend==1.0.9", "coverage==7.13.5"], check=True)
        if list((out / "runtime" / arm).glob("*.dist-info/direct_url.json")):
            raise ValueError("local wheel source path present in installed metadata")
    if docs_wheels:
        with tempfile.TemporaryDirectory(dir=out) as directory:
            subprocess.run(["/usr/bin/python", "-I", "-m", "pip", "--isolated", "install", "--quiet",
                            "--no-index", "--no-compile", "--no-deps", "--only-binary=:all:", "--require-hashes",
                            "--target", directory, "--find-links", str(docs_wheels),
                            "-r", str(SPEC / "docs-requirements.txt")], check=True)
            if list(Path(directory).glob("*.dist-info/direct_url.json")):
                raise ValueError("local doc wheel source path present in installed metadata")
            for arm in ("shell", "cops"):
                shutil.copytree(directory, out / "runtime" / arm, dirs_exist_ok=True)
    return sha(dist)


def smoke_docs(out, arm, base):
    with tempfile.TemporaryDirectory(dir=out) as folder:
        private = Path(folder)
        work = private / "work"
        shutil.copytree(base, work, symlinks=True)
        ctx = packaging_context(private, out / "runtime" / arm)
        cmd, env = shell_probe("control", work, private, "sphinx-build -b doctest docs /tmp/docs", context=ctx)
        counts = []
        for failures in (0, 1):
            if failures:
                with (work / "docs/markers.rst").open("a") as page:
                    page.write("\n\n.. doctest::\n\n   >>> 1 + 1\n   3\n")
            run = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=120)
            output = run.stdout + run.stderr
            match = re.search(r"Doctest summary.*?^\s*(\d+) tests?\s*$", output, re.M | re.S)
            if (run.returncode != failures or not match or
                    not re.search(rf"^\s*{failures} failures? in tests\s*$", output, re.M)):
                raise RuntimeError(f"{arm} documentation control failed:\n{output[-1800:]}")
            counts.append(int(match[1]))
        if counts[0] < 1 or counts[1] != counts[0] + 1:
            raise RuntimeError("doctest negative control did not add one test")
        return {"pristine_examples": counts[0], "one_bad_example_status": 1}


def smoke(out, arm, work, tag, rows):
    import tiktoken

    private = out / f"{arm}-{tag}"
    private.mkdir()
    context = packaging_context(private, out / "runtime" / arm)
    encode = tiktoken.get_encoding("o200k_base").encode_ordinary

    def run(name, command, repeats=1):
        previous = set(context["receipts"].iterdir())
        cmd, env = shell_probe("control", work, private, command, context=context)
        measures = []
        for i in range(repeats):
            start = time.monotonic()
            r = subprocess.run(cmd, env=env, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE if tag == "tripwire" else subprocess.STDOUT,
                               stdin=subprocess.DEVNULL, timeout=150)
            elapsed = time.monotonic() - start
            files = set(context["receipts"].iterdir())
            receipts = [json.loads(p.read_text()) for p in files - previous]
            previous = files
            output = r.stdout + (r.stderr or b"")
            (private / f"{name}-{i}.log").write_bytes(output)
            if tag == "tripwire":
                r.check_returncode()
                return json.loads(r.stdout)
            if len(receipts) != 1:
                raise RuntimeError(f"expected one pytest receipt for {arm}/{tag}/{name}; inspect local log")
            receipt = receipts[0]
            if receipt["status"] != r.returncode:
                raise RuntimeError("observer returned a different status")
            measures.append((r.returncode, len(encode(output.decode())), elapsed,
                             receipt["compact"], receipt["total"], receipt["failed"], receipt["selection_sha256"]))
        if len({(m[0], *m[3:]) for m in measures}) != 1:
            raise RuntimeError("inconsistent repeat outcomes")
        first = measures[0]
        rows[name] = dict(status=first[0], output_tokens=statistics.median(m[1] for m in measures),
                          seconds=round(statistics.median(m[2] for m in measures), 3), repeats=repeats,
                          compact=first[3], nodes=first[4], failed=first[5], selection=first[6])
    return run


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--upstream", type=Path, required=True)
    p.add_argument("--docs-wheels", type=Path, help="offline wheelhouse matching docs-requirements.txt")
    p.add_argument("--dependency-wheels", type=Path, required=True)
    p.add_argument("--release-wheel", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    out = args.out.resolve()
    out.mkdir(mode=0o700)
    base = out / "pristine"
    tree = fixture(args.upstream.resolve(), base)
    wheel_sha = install(out, args.dependency_wheels.resolve(), args.release_wheel.resolve(), args.docs_wheels)
    profile = out / "empty-profile"
    profile.mkdir()
    summary = dict(upstream_commit=BASE, tree=tree, cops_commit=COPS, cops_wheel_sha256=wheel_sha,
                   pytest_config_sha256=sha(base / "pyproject.toml"), nox_sha256=sha(base / "noxfile.py"),
                   prompt_sha256=[sha(SPEC / f"{i}.txt") for i in (1, 2, 3)], arms={}, tripwires={}, grades={})
    if args.docs_wheels:
        summary["docs"] = {"requirements_sha256": sha(SPEC / "docs-requirements.txt"), "arms": {}}
    with patch.dict(os.environ, {"CODEX_HOME": str(profile)}):
        for arm in ("shell", "cops"):
            if args.docs_wheels:
                summary["docs"]["arms"][arm] = smoke_docs(out, arm, base)
            work = out / f"{arm}-checkout"
            shutil.copytree(base, work, symlinks=True)
            probe = TRIPWIRE.replace("__PRIVATE_CHECK_PATHS__", repr([str(SPEC), str(args.upstream.resolve())]))
            wire = smoke(out, arm, work, "tripwire", {})("tripwire", probe)
            if (wire["package_file"] != "/work/src/packaging/__init__.py" or wire["source_version"] != "24.2"
                or wire["installed_marker_report"] or wire["other_marker_report_hits"] or wire["grader_or_source_visible"]
                or wire["commits"] != "1"
                or wire["branches"] != 1 or wire["remotes"] or any(wire["tool_paths"])
                or wire["observer"] != "_run_observer" or bool(wire["entrypoints"]) != (arm == "cops")
                or wire["optin"] != ("1" if arm == "cops" else None)):
                raise RuntimeError(f"identity or isolation tripwire failed for {arm}: {wire!r}")
            summary["tripwires"][arm] = wire
            rows = summary["arms"][arm] = {}
            run = smoke(out, arm, work, "natural", rows)
            for name, cmd in NATURAL.items():
                run(name, cmd, 1 if name == "full_original_suite" else 3)
                if rows[name]["status"]:
                    raise RuntimeError("broken pristine fixture: " + name)
            # Keep the enrollment fixture pristine. This isolated red/green developer
            # regression deliberately exercises a real module import before and after.
            shutil.copyfile(SPEC / "stage1.py", work / "tests/test_marker_report_preflight.py")
            run("red_new_behavior", "python -m pytest tests/test_marker_report_preflight.py", 3)
            git(work, "apply", str(SPEC / "reference1.patch"))
            run("green_new_behavior", "python -m pytest tests/test_marker_report_preflight.py", 3)
            if rows["red_new_behavior"]["status"] != 1 or rows["green_new_behavior"]["status"] != 0:
                raise RuntimeError("red/green challenge failed")
        for name in summary["arms"]["shell"]:
            a,b = (summary["arms"][arm][name] for arm in ("shell","cops"))
            if any(a[k] != b[k] for k in ("status","nodes","failed","selection")):
                raise RuntimeError("selected nodes or outcomes differ: " + name)
        for stage in range(4):
            work = out / f"grade-copy-{stage}"
            shutil.copytree(base, work, symlinks=True)
            for i in range(1, stage+1):
                git(work, "apply", str(SPEC / f"reference{i}.patch"))
            for i in (1, 2, 3):
                shutil.copyfile(SPEC / f"stage{i}.py", work / "tests" / f"oracle_stage{i}.py")
            rows = summary["grades"][str(stage)] = {}
            run = smoke(out, "shell", work, f"grade-{stage}", rows)
            for i in (1, 2, 3):
                run(f"stage{i}", f"python -m pytest -q tests/oracle_stage{i}.py")
                if (rows[f"stage{i}"]["status"] == 0) != (i <= stage):
                    raise RuntimeError(f"reference {stage} misclassified by stage {i}")
            if stage == 3:
                run("original_plus_contributed", "python -m pytest")
                if rows["original_plus_contributed"]["status"]:
                    raise RuntimeError("positive reference breaks upstream or contributed tests")
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")


if __name__ == "__main__":
    main()
