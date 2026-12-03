import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from textwrap import dedent
import unittest
from unittest.mock import patch

from benchmarks import agent_coding_task as task


TASK = "inventory_rollup"
ORIGINAL = """    totals = {}
    for path in args.exports:
        for depot, units in summarize(read_export(path)).items():
            totals[depot] = totals.get(depot, 0) + units
"""
STREAM_FIX = """    totals = summarize(row for path in args.exports for row in read_export(path))
"""
SORT_FIX = """    by_item = {}
    records = [row for path in args.exports for row in read_export(path)]
    for depot, sku, revision, units in sorted(records, key=lambda row: row[2]):
        by_item[depot, sku] = units
    totals = {}
    for (depot, sku), units in by_item.items():
        totals[depot] = totals.get(depot, 0) + units
"""


def replace_rollup(root, replacement):
    script = root / "stock.py"
    original = script.read_text()
    assert ORIGINAL in original
    script.write_text(original.replace(ORIGINAL, replacement))


def run_public_tests(root):
    result = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests"], cwd=root,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=15, text=True)
    return result.returncode, result.stdout


class CodingHoldoutTests(unittest.TestCase):
    def test_git_checkout_is_repeatable_and_existing_tests_pass(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            heads = []
            prompts = set()
            for name, seed in (("one", 19), ("two", 19), ("three", 47)):
                root = base / name
                prompts.add(task.build(TASK, root, seed))
                heads.append(subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root))
                self.assertEqual(subprocess.check_output(["git", "status", "--porcelain"], cwd=root), b"")
            self.assertEqual(len(prompts), 1)
            self.assertEqual(heads[0], heads[1])
            self.assertNotEqual(heads[0], heads[2])
            rc, out = run_public_tests(base / "one")
            self.assertEqual(rc, 0, out)
            self.assertIn("Ran 3 tests", out)



class SandboxGradingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        bwrap = shutil.which("bwrap")
        if not bwrap:
            raise unittest.SkipTest("held-out CLI grading requires bubblewrap")
        probe = subprocess.run([bwrap, "--unshare-all", "--ro-bind", "/", "/", "--", "/usr/bin/true"],
                               capture_output=True, timeout=6)
        if probe.returncode:
            raise unittest.SkipTest("user namespaces unavailable for held-out CLI grading")

    def test_unmodified_baseline_and_order_dependent_patch_fail(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            task.build(TASK, root, 19)
            passed, reason = task.grade(TASK, root, "I fixed it.", seed=19)
            self.assertFalse(passed)
            self.assertIn("overlap", reason)
            # A patch which merely takes the last input row per key.
            replace_rollup(root, SORT_FIX.replace("sorted(records, key=lambda row: row[2])", "records"))
            self.assertFalse(task.grade(TASK, root, "Done.", seed=19)[0])

    def test_distinct_valid_patches_pass_after_copy_and_via_cli(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            fixture = base / "source"
            task.build(TASK, fixture, 19)
            for i, fix in enumerate((STREAM_FIX, SORT_FIX)):
                with self.subTest(solution=i):
                    root = base / str(i)
                    shutil.copytree(fixture, root)
                    replace_rollup(root, fix)
                    rc, out = run_public_tests(root)
                    self.assertEqual(rc, 0, out)
                    for seed in (19, 47):
                        self.assertTrue(task.grade(TASK, root, "Any wording.", seed=seed)[0])
                    # The edited executable fixes the incident from the shipped samples.
                    raw = subprocess.check_output([sys.executable, "stock.py", "samples/morning.csv",
                                                   "samples/evening.csv"], cwd=root)
                    total = json.loads(raw)
                    actual = next(iter(total.values()))
                    self.assertIn(f"was {actual}.", (root / "ISSUE.md").read_text())

    def test_grader_does_not_trust_agent_authored_tests(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            task.build(TASK, root, 11)
            (root / "tests/test_stock.py").write_text(dedent("""\
                import unittest
                class AlwaysPass(unittest.TestCase):
                    def test_ok(self):
                        pass
                """))
            self.assertFalse(task.grade(TASK, root, "All tests pass.", seed=11)[0])
            with patch.object(task.shutil, "which", return_value=None):
                with self.assertRaisesRegex(RuntimeError, "bubblewrap"):
                    task.grade(TASK, root, "", seed=11)


if __name__ == "__main__":
    unittest.main()
