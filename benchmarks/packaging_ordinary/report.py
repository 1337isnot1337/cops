"""Report all registered attempts without imputing missing costs or checkpoint judgments."""

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path

HELPER_SHA = "825626871b11fb0a5d7ead689fad4c3cc90289c3e68d025411ea824d88d26f6d"
EXPECTED_CASES = (7, 12, 33)
TOKEN_KEYS = (
    "input_tokens",
    "cached_input_tokens",
    "uncached_input_tokens",
    "output_tokens",
    "total_tokens",
)


def read(path):
    return json.loads(path.read_bytes()) if path.is_file() else None


def load_helper(path):
    if hashlib.sha256(path.read_bytes()).hexdigest() != HELPER_SHA:
        raise ValueError("unexpected cumulative accounting helper")
    spec = importlib.util.spec_from_file_location("packaging_study_usage", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def combined(values):
    if any(v is False for v in values):
        return False
    return True if all(v is True for v in values) else None


def stage_result(label, stage, turn, plan, grades, reviews):
    expected = turn.get("submission_sha256") if turn else None
    behavior = read(grades / label / f"milestone-{stage}" / "grade.json")
    review = read(reviews / label / f"milestone-{stage}.json")
    if behavior:
        if (
            not expected
            or behavior.get("stage") != stage
            or behavior.get("total") != EXPECTED_CASES[stage - 1]
            or type(behavior.get("passed")) is not int
            or not 0 <= behavior["passed"] <= behavior["total"]
            or behavior.get("submission_sha256") != expected
            or behavior.get("grader_sha256") != plan["submissions_grader"]
        ):
            raise ValueError(f"invalid behavior receipt for {label} stage {stage}")
    if review:
        if (
            review.get("stage") != stage
            or (
                not expected
                and any(
                    review.get(k) is not None
                    for k in ("passed", "contributed_tests", "documentation")
                )
            )
            or ("submission_sha256" in review and review["submission_sha256"] != expected)
            or any(
                k not in review or (review[k] is not None and type(review[k]) is not bool)
                for k in ("contributed_tests", "documentation", "passed")
            )
            or review["passed"]
            is not combined([review["contributed_tests"], review["documentation"]])
        ):
            raise ValueError(f"invalid review receipt for {label} stage {stage}")
    outcome = combined(
        [
            behavior["passed"] == behavior["total"] if behavior else None,
            review["passed"] if review else None,
        ]
    )
    turn = turn or {}
    timing = {key: turn.get(key) for key in ("shell_calls", "tool_calls", "seconds")}
    tokens = tuple(turn.get(key) for key in ("inputTokens", "cachedInputTokens", "outputTokens"))
    components = None
    if all(type(v) is int and v >= 0 for v in tokens) and tokens[1] <= tokens[0]:
        i, c, o = tokens
        components = dict(
            input_tokens=i,
            cached_input_tokens=c,
            uncached_input_tokens=i - c,
            output_tokens=o,
            total_tokens=i + o,
        )
    pytest = turn.get("pytest")
    return {
        "stage": stage,
        **timing,
        "stage_token_delta": components,
        "completed_pytest_runs": len(pytest) if isinstance(pytest, list) else None,
        "graded_behavior": behavior["passed"] if behavior else None,
        "possible_behavior": EXPECTED_CASES[stage - 1],
        "authored_tests": review["contributed_tests"] if review else None,
        "documentation": review["documentation"] if review else None,
        "verified": outcome,
    }


def attempt(label, path, plan, grades, reviews, helper):
    if not path.is_dir():
        return {"id": label, "enrolled": False}
    row = helper.attempt_record(path)
    usage = helper.recover_usage(path, row)
    terminal = (path / "row.json").is_file() and row["status"] not in (
        "starting",
        "invalid_final_row",
        "interrupted_without_final_row",
    )
    if not terminal and row["status"] == "interrupted_without_final_row":
        # Active and stopped processes have the same durable prefix during collection.
        status = "no_final_row"
    else:
        status = row["status"]
    turns = {p.get("stage"): p for p in row.get("turns", [])}
    stages = [
        stage_result(label, n, turns.get(f"scored{n}"), plan, grades, reviews) for n in (1, 2, 3)
    ]
    outcome = combined([s["verified"] for s in stages])
    if terminal and (status != "completed" or len(turns) < 3):
        outcome = False
    observed = []
    for p in sorted((path / "observations").glob("*")):
        try:
            v = read(p)
        except (UnicodeError, ValueError):
            continue
        if isinstance(v, dict) and type(v.get("status")) is int and type(v.get("compact")) is bool:
            observed.append(v)
    budget = read(path / "budget.json") or {}
    events = helper.event_records(path / "events.jsonl")
    tools = {}
    owner = row.get("thread_id")
    for e in events:
        if e.get("method") != "item/completed":
            continue
        p = e.get("params", {})
        i = p.get("item", {})
        if owner and p.get("threadId") == owner and i.get("id"):
            tools[p.get("turnId"), i["id"]] = i.get("type")
    return {
        "id": label,
        "enrolled": True,
        "terminal": terminal,
        "status": status,
        "verified_release": outcome,
        "stages": stages,
        "usage": usage,
        "distinct_usage_updates_seen_by_guard": budget.get("distinct_usage_updates"),
        "completed_shell_events": (
            sum(t == "commandExecution" for t in tools.values()) if owner else None
        ),
        "completed_tool_events": (
            sum(
                t
                in {
                    "commandExecution",
                    "fileChange",
                    "mcpToolCall",
                    "dynamicToolCall",
                    "webSearch",
                    "imageView",
                }
                for t in tools.values()
            )
            if owner
            else None
        ),
        "pytest_observations": len(observed),
        "pytest_compact": sum(x["compact"] for x in observed),
        "pytest_nonzero": sum(x["status"] != 0 for x in observed),
        "wall_seconds": row.get("process_seconds"),
    }


def group(attempts):
    enrolled = [a for a in attempts if a["enrolled"]]
    completed = len(enrolled) == len(attempts) and all(a["terminal"] for a in enrolled)
    known = [a["usage"]["known"] for a in enrolled if a["usage"]["known"] is not None]
    totals = {k: sum(x[k] for x in known) for k in TOKEN_KEYS} if known else None
    exact = bool(completed and all(a["usage"]["exact"] for a in enrolled))
    judgments_done = completed and all(a["verified_release"] is not None for a in enrolled)
    correct = sum(a["verified_release"] is True for a in enrolled)
    denominator_known = judgments_done and correct > 0 and totals is not None
    per_release = totals["total_tokens"] / correct if denominator_known else None
    wall_known = completed and all(type(a["wall_seconds"]) in (int, float) for a in enrolled)
    wall = sum(a["wall_seconds"] for a in enrolled) if wall_known else None
    return {
        "scheduled": len(attempts),
        "enrolled": len(enrolled),
        "terminal": sum(a["terminal"] for a in enrolled),
        "confirmed_correct": correct,
        "judgments_complete": judgments_done,
        "usage_exact_for_all_scheduled": exact,
        "enrolled_without_any_usage": len(enrolled) - len(known),
        "known_usage_components": totals,
        "usage_lower_bound": totals["total_tokens"] if totals else None,
        "usage_upper_bound": totals["total_tokens"] if exact else None,
        "tokens_per_correct_lower_bound": per_release,
        "tokens_per_correct_exact": per_release if exact else None,
        "all_attempt_wall_seconds": wall,
        "seconds_per_correct": (
            wall / correct if wall_known and judgments_done and correct else None
        ),
    }


def summarize(plan, submissions, grades, reviews, helper):
    labels = plan["arm_order"]
    attempts = {k: attempt(k, submissions / k, plan, grades, reviews, helper) for k in labels}
    groups = {
        g: group([a for k, a in attempts.items() if k.endswith("-" + g)]) for g in ("shell", "cops")
    }
    pairs = []
    for pair in (1, 2):
        a, b = (attempts[f"{pair}-{g}"] for g in ("shell", "cops"))
        comparable = all(
            t.get("enrolled") and t["usage"]["exact"] and t["verified_release"] is True
            for t in (a, b)
        )
        pairs.append(
            {
                "pair": pair,
                "cops_minus_shell_tokens_for_verified_pair": (
                    b["usage"]["known"]["total_tokens"] - a["usage"]["known"]["total_tokens"]
                    if comparable
                    else None
                ),
            }
        )
    a, b = (groups[g]["tokens_per_correct_exact"] for g in ("shell", "cops"))
    return {
        "attempts": list(attempts.values()),
        "groups": groups,
        "pairs": pairs,
        "cops_minus_shell_tokens_per_correct": b - a if a is not None and b is not None else None,
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("manifest", "submissions", "grades", "reviews", "usage-helper"):
        p.add_argument("--" + name, type=Path, required=True)
    args = p.parse_args()
    plan = read(args.manifest)
    print(
        json.dumps(
            summarize(
                plan, args.submissions, args.grades, args.reviews, load_helper(args.usage_helper)
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
