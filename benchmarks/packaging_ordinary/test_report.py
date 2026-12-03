import json
import os
from pathlib import Path
import tempfile
import unittest

from report import EXPECTED_CASES, load_helper, summarize


class AttemptAccounting(unittest.TestCase):
    def setUp(self):
        working = tempfile.TemporaryDirectory()
        self.addCleanup(working.cleanup)
        self.root = Path(working.name)
        self.helper = load_helper(
            Path(
                os.environ.get(
                    "COPS_ATTEMPT_HELPER", Path(__file__).resolve().parents[1] / "attempt_usage.py"
                )
            )
        )
        self.plan = {
            "arm_order": ["1-shell", "1-cops", "2-cops", "2-shell"],
            "submissions_grader": "grader",
        }

    def put(self, name, value):
        p = self.root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(value))

    def complete(self, arm, unit, failing=False):
        rows = []
        for n, count in enumerate(EXPECTED_CASES, 1):
            digest = f"snapshot{n}"
            rows.append(
                {
                    "stage": f"scored{n}",
                    "turn_id": str(n),
                    "status": "completed",
                    "inputTokens": unit,
                    "cachedInputTokens": unit // 2,
                    "outputTokens": 10,
                    "submission_sha256": digest,
                }
            )
            self.put(
                f"grades/{arm}/milestone-{n}/grade.json",
                {
                    "stage": n,
                    "passed": count - (1 if failing and n == 1 else 0),
                    "total": count,
                    "submission_sha256": digest,
                    "grader_sha256": "grader",
                },
            )
            self.put(
                f"reviews/{arm}/milestone-{n}.json",
                {"stage": n, "passed": True, "contributed_tests": True, "documentation": True},
            )
        self.put(
            f"subs/{arm}/row.json",
            {"status": "completed", "thread_id": arm, "turns": rows, "process_seconds": 6},
        )
        events = [
            {
                "method": "thread/tokenUsage/updated",
                "params": {
                    "threadId": arm,
                    "tokenUsage": {
                        "total": {
                            "inputTokens": 3 * unit,
                            "cachedInputTokens": 3 * (unit // 2),
                            "outputTokens": 30,
                        }
                    },
                },
            },
            {
                "method": "turn/completed",
                "params": {"threadId": arm, "turn": {"status": "completed"}},
            },
        ]
        (self.root / f"subs/{arm}/events.jsonl").write_text(
            "\n".join(json.dumps(v) for v in events) + "\n"
        )

    def summary(self):
        return summarize(
            self.plan, self.root / "subs", self.root / "grades", self.root / "reviews", self.helper
        )

    def test_missing_cost_and_pending_comparison(self):
        self.complete("1-shell", 100)
        (self.root / "subs/1-cops").mkdir(parents=True)
        result = self.summary()
        self.assertEqual(result["groups"]["shell"]["usage_lower_bound"], 330)
        self.assertIsNone(result["groups"]["shell"]["usage_upper_bound"])
        self.assertIsNone(result["groups"]["cops"]["known_usage_components"])
        self.assertIsNone(result["groups"]["cops"]["tokens_per_correct_exact"])
        self.assertIsNone(result["cops_minus_shell_tokens_per_correct"])

    def test_all_spending_appears_once_and_failed_attempt_stays_in_numerator(self):
        self.complete("1-shell", 100)
        self.complete("2-shell", 100)
        self.complete("1-cops", 60, failing=True)
        self.complete("2-cops", 60)
        self.put("subs/2-cops/observations/3-1234", {"status": 1, "compact": True})
        r = self.summary()
        treatment = next(a for a in r["attempts"] if a["id"] == "2-cops")
        self.assertEqual(
            (
                treatment["pytest_observations"],
                treatment["pytest_compact"],
                treatment["pytest_nonzero"],
            ),
            (1, 1, 1),
        )
        self.assertEqual(r["groups"]["shell"]["tokens_per_correct_exact"], 330)
        self.assertEqual(r["groups"]["cops"]["tokens_per_correct_exact"], 420)
        self.assertEqual(r["cops_minus_shell_tokens_per_correct"], 90)
        self.assertEqual(r["attempts"][0]["stages"][0]["stage_token_delta"]["total_tokens"], 110)
        self.assertIsNone(r["pairs"][0]["cops_minus_shell_tokens_for_verified_pair"])
        self.assertEqual(r["pairs"][1]["cops_minus_shell_tokens_for_verified_pair"], -120)
        g = self.root / "grades/2-cops/milestone-1/grade.json"
        grade = json.loads(g.read_text())
        grade["submission_sha256"] = "wrong"
        g.write_text(json.dumps(grade))
        with self.assertRaises(ValueError):
            self.summary()

    def test_partial_usage_is_a_lower_bound_and_missing_review_is_pending(self):
        for arm in ("1-shell", "2-shell", "1-cops"):
            self.complete(arm, 40)
        self.put(
            "subs/2-cops/row.json", {"status": "budget_stopped", "thread_id": "x", "turns": []}
        )
        self.put(
            "subs/2-cops/events.jsonl",
            {
                "method": "thread/tokenUsage/updated",
                "params": {
                    "threadId": "x",
                    "tokenUsage": {
                        "total": {"inputTokens": 80, "cachedInputTokens": 30, "outputTokens": 20}
                    },
                },
            },
        )
        missing = {"stage": 1, "passed": None, "contributed_tests": None, "documentation": None}
        self.put("reviews/2-cops/milestone-1.json", missing)
        r = self.summary()
        g = r["groups"]["cops"]
        self.assertEqual(g["confirmed_correct"], 1)
        self.assertEqual(g["tokens_per_correct_lower_bound"], 250)
        self.assertIsNone(g["tokens_per_correct_exact"])
        (self.root / "reviews/1-cops/milestone-3.json").unlink()
        r = self.summary()
        self.assertFalse(r["groups"]["cops"]["judgments_complete"])
        self.assertIsNone(r["groups"]["cops"]["tokens_per_correct_lower_bound"])
        self.put("reviews/2-cops/milestone-1.json", dict(missing, contributed_tests=True))
        with self.assertRaises(ValueError):
            self.summary()


if __name__ == "__main__":
    unittest.main()
