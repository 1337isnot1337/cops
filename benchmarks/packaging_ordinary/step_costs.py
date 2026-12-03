"""Reconcile action starts with increasing app-server usage receipts and compare request costs."""

import argparse
from fractions import Fraction
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FIELDS = ["tokens", "shell_starts", "edit_starts", "prior_command_finishes", "empty_terminal_inputs", "final_messages"]
ACTIONS = {"commandExecution", "fileChange"}


def read(path):
    return json.loads(path.read_bytes())


def new_interval():
    return [0, 0, 0, [], [], 0]


def intervals(events):
    """Keep file order. Finishes and empty terminal inputs name the launch's stage-local interval."""
    stages = []
    pending = new_interval()
    started, finished = {}, set()
    previous = 0
    thread = turn = None
    for line in events:
        event = json.loads(line)
        method = event.get("method")
        p = event.get("params", {})
        item = p.get("item", {})
        kind = item.get("type")
        if method == "turn/started":
            assert turn is None and pending == new_interval()
            assert thread is None or thread == p["threadId"]
            thread, turn = p["threadId"], p["turn"]["id"]
            stages.append([])
            continue
        if method not in {"item/started", "item/completed", "item/commandExecution/terminalInteraction",
                          "thread/tokenUsage/updated", "turn/completed"}:
            continue
        assert p["threadId"] == thread and (p["turn"]["id"] if method == "turn/completed" else p["turnId"]) == turn
        step = len(stages[-1]) + 1
        if method == "item/started" and kind in ACTIONS:
            assert item["id"] not in started
            if kind == "commandExecution":
                assert item["source"] == "unifiedExecStartup"
            started[item["id"]] = (turn, step, kind, item.get("processId"))
            pending[1 if kind == "commandExecution" else 2] += 1
        elif method == "item/completed" and kind in ACTIONS:
            launch_turn, launch, action, _ = started[item["id"]]
            assert launch_turn == turn and action == kind and item["id"] not in finished
            finished.add(item["id"])
            if launch != step:
                assert kind == "commandExecution" and launch < step
                pending[3].append(launch)
        elif method == "item/commandExecution/terminalInteraction":
            launch_turn, launch, action, process = started[p["itemId"]]
            assert action == "commandExecution" and launch_turn == turn and process == p["processId"]
            assert p["stdin"] == "" and p["itemId"] not in finished
            pending[4].append(launch)
        elif method == "item/completed" and kind == "agentMessage":
            pending[5] += int(item["phase"] == "final_answer")
        elif method == "thread/tokenUsage/updated":
            usage = p["tokenUsage"]
            total = usage["total"]["totalTokens"]
            assert total >= previous
            if total > previous:
                pending[0] = total - previous
                assert pending[0] == usage["last"]["totalTokens"]
                stages[-1].append(pending)
                pending = new_interval()
                previous = total
        elif method == "turn/completed":
            assert pending == new_interval() and p["turn"]["status"] == "completed"
            turn = None
    assert len(stages) == 3 and turn is None and set(started) == finished
    return stages


def split(shell, cops):
    ns, ts = shell
    nc, tc = cops
    ms, mc = Fraction(ts, ns), Fraction(tc, nc)
    count = (nc - ns) * (ms + mc) / 2
    mean = (mc - ms) * (ns + nc) / 2
    assert count + mean == tc - ts
    return [float(x) for x in (ms, mc, count, mean, ts / mc)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--events", type=Path, help="optional private submissions directory with four attempts")
    args = parser.parse_args()
    receipts = read(ROOT / "step-receipts.json")
    assert receipts["fields"] == FIELDS
    packaging = {}
    trial = read(ROOT / "trial.json")
    for arm in trial["aggregate"]["attempts"]:
        name = arm["id"]
        stages = receipts["attempts"][name]
        if args.events:
            with (args.events / name / "events.jsonl").open("rb") as events:
                assert intervals(events) == stages, name
        for rows, stage, diag in zip(stages, arm["stages"], trial["diagnostics"][name]["stages"], strict=True):
            assert len(rows) == diag["increasing_usage_steps"]
            assert sum(r[0] for r in rows) == stage["stage_token_delta"]["total_tokens"]
            assert sum(r[1] for r in rows) == stage["shell_calls"]
            assert sum(r[1] + r[2] for r in rows) == stage["tool_calls"]
        rows = [r for stage in stages for r in stage]
        actions = [r[1] + r[2] for r in rows]
        categories = [actions.count(0), actions.count(1), sum(x > 1 for x in actions)]
        packaging[name] = len(rows), sum(r[0] for r in rows)
        assert packaging[name] == (arm["distinct_usage_updates_seen_by_guard"], arm["usage"]["known"]["total_tokens"])
        print(name, "steps", len(rows), "starts", sum(actions), "zero/one/multiple", *categories)
    wheel = {a["arm"]: (a["totals"]["provider_requests"], a["totals"]["total"])
             for a in read(ROOT.parent / "wheel_ordinary" / "results.json")["attempts"]}
    print("packaging/pair/stage  stock mean  COPS mean  count effect  mean effect")
    for pair in (1, 2):
        arms = [receipts["attempts"][f"{pair}-{arm}"] for arm in ("shell", "cops")]
        for stage, (shell_rows, cops_rows) in enumerate(zip(*arms, strict=True), 1):
            totals = [(len(rows), sum(row[0] for row in rows)) for rows in (shell_rows, cops_rows)]
            print("packaging", pair, stage, *[f"{v:.2f}" for v in split(*totals)[:4]])
    print("study/pair  stock mean  COPS mean  count effect  mean effect  tie steps")
    for study, attempts in (("packaging", packaging), ("wheel", wheel)):
        pairs = [(attempts[f"{i}-shell"], attempts[f"{i}-cops"]) for i in (1, 2)]
        pooled = tuple(tuple(map(sum, zip(*group))) for group in zip(*pairs))
        for label, (shell, cops) in zip(("1", "2", "pooled"), [*pairs, pooled]):
            print(study, label, *[f"{v:.2f}" for v in split(shell, cops)])


if __name__ == "__main__":
    main()
