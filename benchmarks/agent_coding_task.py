"""Separate live coding holdout. The grader checks the submitted CLI by its public interface."""
import csv
import io
import json
import os
from pathlib import Path
import random
import resource
import shutil
import subprocess
import tempfile
from textwrap import dedent


TASKS = {
    "inventory_rollup": (
        "Fix the inventory CLI issue reported in ISSUE.md. Preserve the documented CLI behavior "
        "and run the existing tests. Briefly report what you changed and verified."
    ),
}

README = """# Depot inventory rollup

Run `python3 stock.py CSV [CSV ...]` to report inventory across one or more scanner exports.
Each CSV has the header `depot,sku,revision,units`. A row is an absolute stock count for
one SKU at one depot. Revisions are nonnegative integers, local to that depot and SKU.
The greatest revision across all supplied rows is current. Rows tied at the same
revision for the same depot and SKU contain identical counts. Scanner exports can
overlap, arrive out of order, or be replayed.

Stdout is a single JSON object mapping each observed depot to the sum of its current
stock counts. Depots whose current total is zero are included. An empty export
(header only) contributes no depots. With `--depot NAME`, report only that depot;
if the depot was not observed the result is an empty object.

Run `python3 -m unittest discover -s tests` from the project root.
"""

CLI = """\
import argparse
import json

from inventory.reader import read_export
from inventory.rollup import summarize


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("exports", nargs="+")
    parser.add_argument("--depot")
    args = parser.parse_args()

    totals = {}
    for path in args.exports:
        for depot, units in summarize(read_export(path)).items():
            totals[depot] = totals.get(depot, 0) + units
    if args.depot is not None:
        totals = {name: count for name, count in totals.items() if name == args.depot}
    print(json.dumps(totals, sort_keys=True))


if __name__ == "__main__":
    main()
"""

READER = """\
import csv


def read_export(path):
    with open(path, encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            yield row["depot"], row["sku"], int(row["revision"]), int(row["units"])
"""

ROLLUP = """\
def summarize(rows):
    current = {}
    for depot, sku, revision, units in rows:
        key = depot, sku
        if key not in current or revision > current[key][0]:
            current[key] = revision, units

    totals = {}
    for (depot, _), (_, units) in current.items():
        totals[depot] = totals.get(depot, 0) + units
    return totals
"""

PUBLIC_TESTS = '''\
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]


class StockTests(unittest.TestCase):
    def run_cli(self, exports, *options):
        with TemporaryDirectory() as tmp:
            paths = []
            for i, rows in enumerate(exports):
                path = Path(tmp) / f"scanner-{i}.csv"
                path.write_text("depot,sku,revision,units\\n" + rows)
                paths.append(str(path))
            raw = subprocess.check_output([sys.executable, str(ROOT / "stock.py"), *paths, *options])
            return json.loads(raw)

    def test_single_export_tracks_latest_revision(self):
        rows = "west,cam,8,5\\nwest,cam,3,11\\nwest,seal,2,4\\n"
        self.assertEqual(self.run_cli([rows]), {"west": 9})

    def test_disjoint_exports_and_filter(self):
        one = "west,cam,1,3\\n"
        two = "east,cam,1,5\\n"
        self.assertEqual(self.run_cli([one, two]), {"east": 5, "west": 3})
        self.assertEqual(self.run_cli([one, two], "--depot", "east"), {"east": 5})

    def test_no_observations(self):
        self.assertEqual(self.run_cli([""]), {})
'''


def _csv(rows):
    data = io.StringIO(newline="")
    writer = csv.writer(data, lineterminator="\n")
    writer.writerow(("depot", "sku", "revision", "units"))
    writer.writerows(rows)
    return data.getvalue()


def _git(root, *args):
    env = {"PATH": os.defpath, "LC_ALL": "C", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    for role in ("AUTHOR", "COMMITTER"):
        env.update({f"GIT_{role}_NAME": "Fixture", f"GIT_{role}_EMAIL": "fixture@example.invalid",
                    f"GIT_{role}_DATE": "2020-01-01T00:00:00Z"})
    subprocess.run(["git", *args], cwd=root, env=env, check=True, capture_output=True, timeout=10)


def build(task, directory, seed):
    """Build a portable, clean Git checkout. Both members of a pair get copies."""
    prompt = TASKS[task]
    root = Path(directory)
    root.mkdir(parents=True, exist_ok=True)
    if any(root.iterdir()):
        raise ValueError("fixture directory must be empty")
    rng = random.Random(seed)
    depot = rng.choice(["birch", "elm", "larch", "pine"])
    sku, extra = rng.sample(["coil", "seal", "cam", "gear", "valve"], 2)
    before, after, other = rng.randint(12, 39), rng.randint(2, 9), rng.randint(3, 15)
    rev = rng.randint(1, 70)
    files = {
        ".gitignore": "__pycache__/\n*.pyc\n", "README.md": README, "stock.py": CLI,
        "inventory/__init__.py": "", "inventory/reader.py": READER, "inventory/rollup.py": ROLLUP,
        "tests/test_stock.py": PUBLIC_TESTS,
        "samples/morning.csv": _csv([(depot, sku, rev, before), (depot, extra, 1, other)]),
        "samples/evening.csv": _csv([(depot, sku, rev + 1, after)]),
        "ISSUE.md": dedent(f"""\
            # Inventory changes after a second scanner upload

            Operations ran `python3 stock.py samples/morning.csv samples/evening.csv`.
            The dashboard shows {before + other + after} units at {depot}, but the physical count
            after the evening scan was {other + after}. Both exports are attached under samples/.
            A replay of the same scanner file should also leave the count unchanged.
            """),
    }
    for name, contents in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(contents.encode())
    _git(root, "init", "--quiet", "--initial-branch=main", "--template=")
    _git(root, "add", "--all")
    _git(root, "commit", "--quiet", "-m", "Record inventory CLI and scanner incident")
    return prompt


def _hidden(seed, inputs):
    # Construct absolute counts first, then encode their histories across exports.
    # Expected totals below use those known counts, independent of the fixture code.
    rng = random.Random(f"inventory-black-box/{seed}")
    a, b, c = rng.sample(["oak", "maple", "fir", "cedar", "willow", "aspen"], 3)
    x, y, z = rng.sample(["P-40", "G,73", "Q-13", "B-09", "Y-15"], 3)
    rev, stale, latest = rng.randrange(4, 50), rng.randrange(12, 30), rng.randrange(2, 9)
    spare, shared, restock = rng.randrange(10, 24), rng.randrange(3, 16), rng.randrange(30, 60)
    inventories = [
        [(a, x, rev, stale), (a, x, rev - 2, 90), (a, y, rev + 1, spare),
         (b, x, rev, shared), (c, z, rev, 7)],
        [(a, x, rev + 2, latest), (a, y, rev, 1), (b, z, rev - 1, 4), (c, z, rev + 2, 0)],
        [(a, x, rev + 1, 150), (a, y, rev + 1, spare), (b, z, rev + 3, restock)],
        [],
    ]
    names = [f"scan-{n}.csv" for n in rng.sample(range(1000, 9000), len(inventories))]
    for name, rows in zip(names, inventories):
        rng.shuffle(rows)
        (inputs / name).write_text(_csv(rows), encoding="utf-8")
    first, second, third, empty = ["/inputs/" + name for name in names]
    total = {a: latest + spare, b: shared + restock, c: 0}
    return [
        ("single export", [first], {a: stale + spare, b: shared, c: 7}),
        ("overlap", [first, second, empty, third], total),
        ("permuted exports", [third, first, second], total),
        ("replayed export", [second, first, second], {a: latest + spare, b: shared + 4, c: 0}),
        ("depot filter", ["--depot", b, third, second, first], {b: shared + restock}),
        ("zero inventory", [third, second, first, "--depot", c], {c: 0}),
        ("unknown depot", [second, "--depot", "unobserved"], {}),
        ("empty export", [empty], {}),
    ]


def _limits():
    resource.setrlimit(resource.RLIMIT_FSIZE, (131072, 131072))
    resource.setrlimit(resource.RLIMIT_CPU, (3, 3))


def _check_command(args, out):
    with out.open("w+b") as stdout:
        proc = subprocess.run(args, env={"PATH": os.defpath, "LANG": "C", "HOME": "/tmp"},
                              stdin=subprocess.DEVNULL, stdout=stdout, stderr=subprocess.DEVNULL,
                              timeout=6, preexec_fn=_limits)
        stdout.seek(0)
        return proc.returncode, stdout.read()


def grade(task, directory, final, *, seed=0):
    """Run private black-box checks on the submitted tree, regardless of patch shape or final wording."""
    if task not in TASKS:
        raise KeyError(task)
    bwrap = shutil.which("bwrap")
    if not bwrap:
        raise RuntimeError("grading requires bubblewrap")
    with tempfile.TemporaryDirectory(prefix="cops-inventory-grade-") as tmp:
        private = Path(tmp)
        inputs = private / "inputs"
        inputs.mkdir()
        checks = _hidden(seed, inputs)
        sandbox = [bwrap, "--unshare-all", "--die-with-parent", "--new-session"]
        for path in ("/usr", "/bin", "/lib", "/lib64"):
            if Path(path).is_dir():
                sandbox += ["--ro-bind", path, path]
        sandbox += ["--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp",
                    "--ro-bind", str(Path(directory).resolve()), "/work",
                    "--ro-bind", str(inputs), "/inputs", "--chdir", "/work", "--", "/usr/bin/python3", "-B"]
        # Infrastructure failure must remain distinguishable from an incorrect submission.
        rc, _ = _check_command(sandbox + ["-I", "-S", "-c", "pass"], private / "stdout")
        if rc:
            raise RuntimeError("grading sandbox preflight failed")
        for label, argv, expected in checks:
            try:
                rc, output = _check_command(sandbox + ["stock.py", *argv], private / "stdout")
            except subprocess.TimeoutExpired:
                return False, f"{label}: timed out"
            if rc:
                return False, f"{label}: exit {rc}"
            try:
                actual = json.loads(output)
            except (ValueError, UnicodeError):
                return False, f"{label}: invalid JSON"
            if (not isinstance(actual, dict) or any(type(n) is not int for n in actual.values())
                    or actual != expected):
                return False, f"{label}: incorrect inventory"
    return True, "all eight CLI checks passed"
