import ast
import csv
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from benchmarks import agent_tasks as tasks


def load(path):
    return json.loads(path.read_text())


def table(path):
    return ast.literal_eval(ast.parse(path.read_text()).body[0].value)


def fix_retry(root):
    issue = (root / "incident.md").read_text()
    tenant, old, new = re.search(r"After (\w+) moved from (\w+) to (\w+) delivery", issue).groups()
    with (root / "contracts.tsv").open() as stream:
        rows = csv.DictReader(stream, delimiter="\t")
        attempts = next(int(r["attempt_limit"]) for r in rows if (r["tenant"], r["service"]) == (tenant, new))
    lanes = table(root / "delivery/lanes.py")
    overrides_path = root / "delivery/overrides.py"
    overrides = table(overrides_path)
    del overrides[tenant][lanes[old]]
    overrides[tenant][lanes[new]] = attempts
    overrides_path.write_text("# Keep aliases out of this internal table.\nOVERRIDES = " + repr(overrides) + "\n")
    # Exercise the fixture's dispatch entry point, independent of the static grader.
    actual = subprocess.check_output(
        [sys.executable, "-B", "-c", "from delivery.dispatch import submit; import sys; "
         "print(submit(sys.argv[1], sys.argv[2]), submit(sys.argv[1], sys.argv[3]))", tenant, old, new],
        cwd=root, text=True)
    assert actual.strip() == f"2 {attempts}"
    return {"tenant": tenant, "lane": lanes[new], "attempts": attempts}


def batch_answer(root):
    run = load(root / "dispatch.json")["active"]
    snapshot = load(root / "runs" / run / "result.json")
    return {"run": run, "status": snapshot["status"], "last_committed": snapshot["ledger"]["committed"]["partition"],
            "attempted_rows": snapshot["rows"]["attempted"]}


def crash_answer(root):
    lines = (root / "logs/worker.log").read_text().splitlines()
    start = max(i for i, text in enumerate(lines) if text.startswith("Traceback"))
    end = max(i for i, text in enumerate(lines) if text.startswith("  File "))
    path, number, function = re.fullmatch(r'  File "(.*?)", line (\d+), in (\w+)', lines[end]).groups()
    notice = lines[start - 1]
    before = max(i for i in range(start) if lines[i] != notice)
    assert (root / path).read_text().splitlines()[int(number) - 1].strip() == lines[end + 1].strip()
    return {"file": path, "line": int(number), "function": function, "exception": lines[end + 2],
            "retries": start - before - 1}


def diff_answer(root):
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=root, text=True).rstrip("\n")
    path = next(line[3:] for line in git("status", "--short", "-uall").splitlines() if line.startswith("MM "))
    return {"file": path, "staged": git("show", ":" + path), "working": (root / path).read_text().strip(),
            "untracked": sorted(git("ls-files", "--others", "--exclude-standard").splitlines())}


def manifest_answer(root):
    with (root / "audit/shipments.tsv").open() as stream:
        rows = list(csv.DictReader(stream, delimiter="\t"))
    accepted = [r for r in rows if r["status"] == "accepted"]
    return {depot: sum(int(r["units"]) for r in accepted if r["depot"] == depot)
            for depot in {r["depot"] for r in accepted}}


SOLVE = {"retry_budget": fix_retry, "batch_status": batch_answer, "crash_trace": crash_answer,
         "release_diff": diff_answer, "manifest_count": manifest_answer}


class AgentTasksTests(unittest.TestCase):
    def test_independent_answers_on_moved_paired_fixtures(self):
        self.assertEqual(set(tasks.TASKS), set(SOLVE))
        answers = {k: set() for k in SOLVE}
        with tempfile.TemporaryDirectory() as tmp:
            for seed in (0, 4, 7654, 18059):
                for task, solve in SOLVE.items():
                    with self.subTest(task=task, seed=seed):
                        root = Path(tmp) / f"{seed}-{task}"
                        self.assertEqual(tasks.build(task, root, seed), tasks.TASKS[task])
                        sibling = root.with_name(root.name + "-copy")
                        shutil.copytree(root, sibling)
                        answer = solve(sibling)
                        encoded = json.dumps(answer, sort_keys=True)
                        answers[task].add(encoded)
                        for directory in (sibling, root):
                            if directory == root:
                                self.assertEqual(solve(root), answer)
                            self.assertTrue(tasks.grade(task, directory, encoded, seed=seed)[0])
                            self.assertFalse(tasks.grade(task, directory, encoded, seed=seed + 1)[0])
                            self.assertFalse(tasks.grade(task, directory, "{}")[0])
                            self.assertFalse(tasks.grade(task, directory, "")[0])
                            wrong = dict(answer)
                            key = next(iter(wrong))
                            wrong[key] = False
                            self.assertFalse(tasks.grade(task, directory, json.dumps(wrong))[0])
        for task in SOLVE:
            self.assertEqual(len(answers[task]), 4, task)

    def test_edit_requires_source_change_and_preserves_siblings(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tasks.build("retry_budget", root, 102)
            path = root / "delivery/overrides.py"
            original = path.read_bytes()
            answer = json.dumps(fix_retry(root))
            fixed = path.read_bytes()
            path.write_bytes(original)
            self.assertFalse(tasks.grade("retry_budget", root, answer)[0])
            path.write_bytes(fixed + b"raise Exception('extra expression')\n")
            self.assertFalse(tasks.grade("retry_budget", root, answer)[0])
            path.write_bytes(fixed)
            sibling = root / "delivery/policy.py"
            untouched = sibling.read_bytes()
            sibling.write_bytes(b"")
            self.assertFalse(tasks.grade("retry_budget", root, answer)[0])
            sibling.write_bytes(untouched)
            rogue = root / "delivery/overrides/__init__.py"
            rogue.parent.mkdir()
            rogue.write_text("OVERRIDES = {}\n")
            self.assertFalse(tasks.grade("retry_budget", root, answer)[0])

    def test_modified_observations_cannot_redefine_the_answer(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tasks.build("batch_status", root, 17)
            actual = batch_answer(root)
            snapshot = root / "runs" / actual["run"] / "result.json"
            altered = load(snapshot)
            altered["rows"]["attempted"] += 1
            snapshot.write_text(json.dumps(altered))
            self.assertFalse(tasks.grade("batch_status", root, json.dumps(batch_answer(root)))[0])
            self.assertTrue(tasks.grade("batch_status", root, json.dumps(actual))[0])
            with self.assertRaises(ValueError):
                tasks.build("batch_status", root, 17)

    def test_git_fixture_isolated_from_ambient_git(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict("os.environ", {"GIT_DIR": "/nonexistent/cops"}):
            root = Path(tmp)
            tasks.build("release_diff", root, 22)
            self.assertTrue((root / ".git/index").is_file())


if __name__ == "__main__":
    unittest.main()
