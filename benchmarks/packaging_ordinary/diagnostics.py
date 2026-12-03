"""Count attended pytest runs, repeat selections and distinct usage steps in completed attempts."""

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import re
import shlex

import tiktoken
from tree_sitter import Language, Parser
import tree_sitter_bash

from report import load_helper, read

PARSER = Parser(Language(tree_sitter_bash.language()))
ENCODING = tiktoken.get_encoding("o200k_base")
PYTEST = re.compile(r"(?:^|/)(?:pytest(?:-\d+(?:\.\d+)*)?|py\.test)$")


def actions(command):
    """Return statically visible pytest/coverage launches and explicit disabling assignments."""
    wrapper = shlex.split(command)
    script = wrapper[2] if len(wrapper) == 3 and wrapper[1] in ("-lc", "-c") else command
    pending = [PARSER.parse(script.encode()).root_node]
    pytest = disabled = tail = warnings_off = 0
    while pending:
        node = pending.pop()
        if node.type in ("heredoc_body", "comment", "function_definition"):
            continue
        pending.extend(node.named_children)
        if node.type != "command":
            continue
        name = node.child_by_field_name("name")
        if not name:
            continue
        cmd = name.text.decode()
        arguments = [s.text.decode() for s in node.children_by_field_name("argument")]
        base = Path(cmd).name
        if base == "tail":
            tail += 1
        is_pytest = PYTEST.search(base)
        if re.fullmatch(r"python(?:\d+(?:\.\d+)*)?", base):
            is_pytest = any(arguments[i : i + 2] == ["-m", "pytest"] for i in range(len(arguments)))
        if is_pytest and not set(arguments) & {"--version", "--help", "-h", "-V"}:
            pytest += 1
            warnings_off += "--disable-warnings" in arguments
            disabled += any(
                p.type == "variable_assignment" and p.text == b"PYTEST_DISABLE_PLUGIN_AUTOLOAD=1"
                for p in node.named_children
            )
    return pytest, disabled, warnings_off, tail


def measure(private, helper):
    row = helper.attempt_record(private)
    if row.get("status") != "completed":
        return {"status": row.get("status")}
    owner = row["thread_id"]
    turns = {t["turn_id"]: t for t in row["turns"]}
    by_turn = {turn: Counter() for turn in turns}
    flags = {turn: [] for turn in turns}
    seen = set()
    cumulative = (0, 0)
    for e in helper.event_records(private / "events.jsonl"):
        p = e.get("params", {})
        turn = p.get("turnId")
        if p.get("threadId") != owner or turn not in turns:
            continue
        c = by_turn[turn]
        if e.get("method") == "thread/tokenUsage/updated":
            total = p["tokenUsage"]["total"]
            new = (total["inputTokens"], total["outputTokens"])
            if new != cumulative:
                if any(x < y for x, y in zip(new, cumulative)):
                    raise ValueError("non-monotonic usage")
                c["increasing_usage_steps"] += 1
                cumulative = new
        if e.get("method") != "item/completed":
            continue
        item = p["item"]
        k = (turn, item["id"])
        if k in seen or item["type"] != "commandExecution":
            continue
        seen.add(k)
        command = item["command"]
        body = item.get("aggregatedOutput") or ""
        pytest, disabled, warnings_off, tails = actions(command)
        c["shell_calls"] += 1
        c["shell_output_tokens"] += len(ENCODING.encode_ordinary(body))
        c["shell_command_ms"] += item["durationMs"]
        if pytest:
            c["pytest_launches"] += pytest
            c["pytest_cmds_disabling_autoload"] += disabled
            c["pytest_cmds_disabling_warnings"] += warnings_off
            c["output_tokens_for_shells_launching_pytest"] += len(ENCODING.encode_ordinary(body))
        if tails and "PytestRemovedIn10Warning" in body:
            flags[turn].append(
                {
                    "included_pytest": bool(pytest),
                    "warning": "PytestRemovedIn10Warning",
                    "elapsed_summary": bool(re.search(r"\bpassed\b[^\n]*\bin [\d.]+s", body)),
                }
            )
    reps_by_hash = defaultdict(list)
    stages = []
    for turn, p in turns.items():
        c = by_turn[turn]
        receipts = p["pytest"]
        if c["shell_calls"] != p["shell_calls"] or c["pytest_launches"] != len(receipts):
            raise ValueError(f"shell/pytest observation mismatch for {private.name} {p['stage']}")
        counts = Counter(x["selection_sha256"] for x in receipts)
        for digest in counts:
            reps_by_hash[digest].append(p["stage"])
        stages.append(
            dict(
                stage=p["stage"],
                **c,
                compact=sum(x["compact"] for x in receipts),
                pytest_receipt_seconds=sum(x["seconds"] for x in receipts),
                repeated_selections=[
                    dict(
                        selection_sha256=h,
                        runs=n,
                        cases=next(x["total"] for x in receipts if x["selection_sha256"] == h),
                        compact=sum(x["compact"] for x in receipts if x["selection_sha256"] == h),
                    )
                    for h, n in counts.items()
                    if n > 1
                ],
                stock_warning_tail=flags[turn],
            )
        )
    guard = read(private / "budget.json")
    if (
        sum(s["increasing_usage_steps"] for s in stages) != guard["distinct_usage_updates"]
        or sum(cumulative) != guard["observed_input_plus_output"]
    ):
        raise ValueError("cumulative receipt guard disagrees")
    return dict(
        status=row["status"],
        stages=stages,
        selection_hashes_repeated_across_stages={
            h: xs for h, xs in reps_by_hash.items() if len(xs) > 1
        },
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--run", type=Path, required=True)
    p.add_argument("--usage-helper", type=Path, required=True)
    a = p.parse_args()
    helper = load_helper(a.usage_helper)
    arms = read(a.run / "plan.json")["arm_order"]
    print(
        json.dumps(
            {label: measure(a.run / "submissions" / label, helper) for label in arms}, indent=2
        )
    )


if __name__ == "__main__":
    main()
