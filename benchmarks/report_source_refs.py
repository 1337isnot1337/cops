"""Count source reads and replay visible source references from saved cold traces."""

import argparse
import fcntl
from collections import Counter, defaultdict
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess

import tiktoken
from tree_sitter import Language, Parser
import tree_sitter_bash
from agent_commands import literal, unwrapped
from agents import save_json
from report_pytest_lifecycle import arm_totals, grade, summarize
from warm_workflows import file_sha

REFERENCE = r"@[1-9][0-9]*(?::[1-9][0-9]*-[1-9][0-9]*)?"
MARKER = re.compile(r"^(" + REFERENCE + r")(?:\n|\Z)", re.MULTILINE)
NUMBERED = re.compile(r"^\s*\d+[ \t]+(" + REFERENCE + r")[ \t]*$", re.MULTILINE)
COUNTERS = (
    "written_reader_calls",
    "written_file_reads",
    "written_literal_recoveries",
    "dynamic_reader_arguments",
    "other_reader_commands",
    "unparsed_shell_calls",
    "shell_items_using_reader",
    "nonzero_shell_items_using_reader",
    "visible_exact_markers",
    "visible_range_markers",
    "numbered_marker_lines",
    "markers_without_saved_contents",
    "marker_item_bytes",
    "expanded_item_bytes",
    "marker_item_estimated_tokens",
    "expanded_item_estimated_tokens",
    "recovered_bytes",
    "all_shell_output_estimated_tokens",
)


def source_routes(script, parser):
    """Count explicit shell commands; skip function declarations and here-document data."""
    counts = Counter()
    root = parser.parse(unwrapped(script).encode()).root_node
    if root.has_error:
        counts["unparsed_shell_calls"] += 1
        return counts
    nodes = [root]
    while nodes:
        node = nodes.pop()
        if node.type in ("function_definition", "heredoc_body", "comment"):
            continue
        nodes.extend(node.named_children)
        if node.type != "command":
            continue
        name = literal(node.child_by_field_name("name"))
        args = [literal(n) for n in node.children_by_field_name("argument")]
        if name in ("command", "exec") and args:
            name = args.pop(0)
        if name not in ("r", "/usr/local/bin/r"):
            continue
        counts["written_reader_calls"] += 1
        if not args or (args[0] and args[0].startswith("-")):
            counts["other_reader_commands"] += 1
        elif args[0] is None:
            counts["dynamic_reader_arguments"] += 1
        elif len(args) == 1 and re.fullmatch(REFERENCE, args[0]):
            counts["written_literal_recoveries"] += 1
        else:
            counts["written_file_reads"] += 1
    return counts


def observe(private, reader, parser, enc):
    row = json.loads((private / "row.json").read_text())
    results = defaultdict(Counter)
    if not (private / "events.jsonl").exists():
        return results
    seen = set()
    resolved = {}
    state = private / "reader-state"

    def recover(marker):
        if marker not in resolved:
            raw = subprocess.run(
                [str(reader), marker],
                env={"COPS_READ_SESSION": str(state)},
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=10,
            )
            resolved[marker] = (
                raw.stdout.decode("utf-8", errors="replace")
                if raw.returncode == 0
                else None
            )
        return resolved[marker]

    with (private / "events.jsonl").open() as trace:
        for line in trace:
            event = json.loads(line)
            p = event.get("params")
            if (
                event.get("method") != "item/completed"
                or not isinstance(p, dict)
                or p.get("threadId") != row.get("thread_id")
            ):
                continue
            item = p.get("item", {})
            if item.get("type") != "commandExecution":
                continue
            key = (p["turnId"], item["id"])
            if key in seen:
                raise ValueError("duplicate completed shell item")
            seen.add(key)
            counts = results[p["turnId"]]
            routes = source_routes(item["command"], parser)
            counts.update(routes)
            if routes["written_reader_calls"]:
                counts["shell_items_using_reader"] += 1
                counts["nonzero_shell_items_using_reader"] += item.get(
                    "exitCode"
                ) not in (None, 0)
            out = item.get("aggregatedOutput") or ""
            counts["all_shell_output_estimated_tokens"] += len(
                enc.encode(out, disallowed_special=())
            )
            counts["numbered_marker_lines"] += sum(
                recover(m[1]) is not None for m in NUMBERED.finditer(out)
            )
            found = False

            def expand(m):
                nonlocal found
                payload = recover(m[1])
                if payload is None:
                    counts["markers_without_saved_contents"] += 1
                    return m[0]
                found = True
                counts[
                    "visible_range_markers" if ":" in m[1] else "visible_exact_markers"
                ] += 1
                counts["recovered_bytes"] += len(payload.encode())
                return payload

            expanded = MARKER.sub(expand, out)
            if found:
                for kind, text in (("marker", out), ("expanded", expanded)):
                    counts[kind + "_item_bytes"] += len(text.encode())
                    counts[kind + "_item_estimated_tokens"] += len(
                        enc.encode(text, disallowed_special=())
                    )
    return results


def interrupted(args, name, private, run=None):
    """Keep completed snapshots and the last durable usage without pricing a missing tail."""
    snapshots = []
    progress = private / "progress.json"
    if run is None:
        run = json.loads(progress.read_text()) if progress.is_file() else {}
    for index, phase in enumerate(run.get("turns", []), 1):
        digest = phase.get("submission_sha256")
        if digest:
            snapshots.append(
                dict(
                    stage=phase["stage"],
                    submission_sha256=digest,
                    tests=grade(args, private, name, index, digest),
                )
            )
    receipt = None
    updates = 0
    trace = private / "events.jsonl"
    if trace.is_file():
        with trace.open("rb") as stream:
            for line in stream:
                if not line.endswith(b"\n"):
                    break  # An interrupted append can end inside JSON.
                event = json.loads(line)
                if event.get("method") == "thread/tokenUsage/updated":
                    usage = event["params"]["tokenUsage"]["total"]
                    receipt = dict(
                        input_tokens=usage["inputTokens"],
                        cached_input=usage["cachedInputTokens"],
                        output_tokens=usage["outputTokens"],
                        provider_tokens=usage["inputTokens"] + usage["outputTokens"],
                    )
                    updates += 1
    correct = len(snapshots) == 3 and all(
        all(t["total"] == t["passed"] for t in s["tests"].values()) for s in snapshots
    )
    return dict(
        status="interrupted_without_final_row",
        stages=snapshots,
        all_milestones_correct=correct,
        usage_updates=updates,
        last_recorded_usage=receipt,
        final_usage_known=False,
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("out", "upstream", "deps", "python-prefix"):
        p.add_argument("--" + name, type=Path, required=True)
    args = p.parse_args()
    args.out = args.out.resolve()
    args.grade_dir = args.out / "grades"
    lock = None
    try:
        if os.getpriority(os.PRIO_PROCESS, 0) != 0:
            raise ValueError("primary panel requires ordinary process priority")
        plan = json.loads((args.out / "plan.json").read_text())
        reader = args.out / "reader"
        if file_sha(reader) != plan["source_reader_sha256"]:
            raise ValueError("saved source reader differs from registered version")
        lock = (args.out / "enrollment.lock").open("a")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("enrollment is still running") from None
        if not all(
            (args.out / "submissions" / name).is_dir() for name in plan["order"]
        ):
            raise ValueError("some enrolled arms have not started")
        args.grade_dir.mkdir()
        parser = Parser(Language(tree_sitter_bash.language()))
        enc = tiktoken.get_encoding("o200k_base")
        started = datetime.now(timezone.utc).isoformat()
        arms = {}
        for name in plan["order"]:
            private = args.out / "submissions" / name
            if not (private / "row.json").exists():
                arms[name] = interrupted(args, name, private)
                continue
            run = json.loads((private / "row.json").read_text())
            if run["status"] != "completed":
                partial = interrupted(args, name, private, run)
                partial.update(
                    status=run["status"], process_seconds=run.get("process_seconds")
                )
                arms[name] = partial
                continue
            arm = arms[name] = summarize(args, name, parser)
            obs = observe(private, reader, parser, enc)
            arm["process_seconds"] = run["process_seconds"]
            total = Counter()
            for stage, phase in zip(arm["stages"], run["turns"], strict=True):
                res = obs[phase["turn_id"]]
                stage["source_reads"] = {field: res[field] for field in COUNTERS}
                stage["submission_sha256"] = phase.get("submission_sha256")
                total.update(res)
            arm["source_reads"] = {field: total[field] for field in COUNTERS}
        end = datetime.now(timezone.utc).isoformat()
        data = {
            k: plan[k]
            for k in (
                "order",
                "model",
                "effort",
                "fixture_sha256",
                "harness_sha256",
                "module_sha256",
                "source_reader_sha256",
                "primary",
                "secondary",
                "treatment",
                "stages",
                "grading",
            )
        }
        data.update(
            plan_sha256=file_sha(args.out / "plan.json"),
            arms=arms,
            groups=arm_totals(arms),
            report_sha256=file_sha(Path(__file__)),
            grading_environment=dict(
                started_utc=started,
                completed_utc=end,
                nice=0,
                cpu_affinity=sorted(os.sched_getaffinity(0)),
                subprocess_timeout_seconds=6,
            ),
            observed_source_metrics="Written reader commands include literal Bash command positions, including "
            "branches. Bare marker counts require recoverable IDs in model-visible shell output. "
            "Separately numbered markers are counted but excluded from byte and token replay. "
            "Expanded item estimates count locally with o200k_base on the same complete shell item, "
            "substituting exact stored text for each bare marker. Provider totals always come from usage receipts.",
        )
        save_json(args.out / "summary.json", data)
        print(args.out / "summary.json")
    except (OSError, ValueError) as error:
        p.exit(2, f"{p.prog}: {error}\n")
    finally:
        if lock is not None:
            lock.close()


if __name__ == "__main__":
    main()
