"""Count complete JS source + model-facing shell result text. Never execute recorded source."""
import argparse
import json
import re
import statistics
import subprocess
from collections import Counter, defaultdict
from pathlib import Path

import tiktoken


BRIDGE = Path(__file__).with_name("format.cjs")
GUIDE = 'For shell calls that do not need a chunk ID, use `const{chunk_id,output,...r}=await tools.exec_command(args);text(JSON.stringify(r)+"\\n"+output)`.'
YIELD_GUIDE = 'Except low-yield (≤1s) or requested chunk IDs: `const{chunk_id,output,...r}=await tools.exec_command(args);text(JSON.stringify(r)+"\\n"+output)`.'
PATTERN = re.compile(r'text\s*\(\s*await\s+tools\.exec_command\s*\(')
TRUNCATED = re.compile(r'tokens truncated|truncated output|lines omitted|bytes truncated|characters truncated|truncated\.{3}', re.I)
encode = tiktoken.get_encoding("o200k_base").encode_ordinary


def tokens(text):
    return len(encode(text))


def rollout_rows(roots, since, until):
    calls, outputs, seen, active = {}, {}, set(), set()
    counts = Counter()
    for root in sorted(roots):
        for path in sorted(root.rglob("*.jsonl")):
            session = path.stem[-36:]
            with path.open() as stream:
                for line in stream:
                    if not any(key in line for key in ('"custom_tool_call', '"turn_context"', '"token_usage_record"')):
                        continue
                    event = json.loads(line)
                    if not since <= event.get("timestamp", "") < until:
                        continue
                    if event["type"] in ("turn_context", "token_usage_record"):
                        active.add(session)
                        continue
                    if event["type"] != "response_item":
                        continue
                    item = event["payload"]
                    key = item.get("call_id")
                    if item.get("type") == "custom_tool_call_output":
                        if key in calls and key not in outputs:
                            outputs[key] = item.get("output")
                    elif item.get("type") == "custom_tool_call" and item.get("name") == "exec" and key not in seen:
                        seen.add(key)
                        counts["exec_inputs"] += 1
                        source = item["input"]
                        if "tools.exec_command" in source:
                            counts["shell_inputs"] += 1
                        if PATTERN.search(source):
                            calls[key] = (session, source)
    counts["pattern_inputs"] = len(calls)
    counts["active_sessions"] = len(active)
    return ({"session": s, "id": k, "source": body, "parts": outputs.get(k)} for k, (s, body) in calls.items()), counts


def measure(rows, counts, acorn, observe=None):
    classified, totals = Counter(), Counter()
    buckets, sessions = defaultdict(Counter), defaultdict(Counter)
    deltas, input_overheads, fixtures = [], Counter(), []
    cmd = ["node", str(BRIDGE), "replay"] + ([str(acorn)] if acorn else [])
    worker = subprocess.Popen(cmd, text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
        for row in rows:
            worker.stdin.write(json.dumps({"source": row["source"], "parts": row["parts"]}) + "\n")
            worker.stdin.flush()
            answer = json.loads(worker.stdout.readline())
            classified[answer["status"]] += 1
            if answer["status"] != "matched":
                continue
            header, original = (p["text"] for p in row["parts"])
            result = json.loads(original)
            out = result["output"]
            raw_input, new_input = tokens(row["source"]), tokens(answer["source"])
            raw_output, new_output = tokens(original), tokens(answer["body"])
            delta = raw_input + raw_output - new_input - new_output
            deltas.append(delta)
            if observe is not None:
                observe[row["id"]] = (new_input - raw_input, raw_output - new_output,
                                      len(header.encode()) + max(len(original.encode()), len(answer["body"].encode())))
            input_overheads[new_input - raw_input] += 1
            totals.update(raw_input=raw_input, compact_input=new_input,
                          raw_result=tokens(header) + raw_output, compact_result=tokens(header) + new_output,
                          drop_only_savings=(raw_input + raw_output - tokens(answer["dropSource"]) -
                                             tokens(answer["dropBody"])))
            n = tokens(out)
            bands = [(0, "0"), (31, "1_31"), (127, "32_127"), (511, "128_511"), (2047, "512_2047")]
            band = next((name for maximum, name in bands if n <= maximum), "2048_plus")
            groups = ["stdout_tokens_" + band,
                      "running" if "session_id" in result else "failed" if result["exit_code"] else "completed_ok",
                      "explicit_yield_le_1s" if answer["lowYield"] else "ordinary_yield",
                      "contains_truncation_marker" if TRUNCATED.search(out) else "no_truncation_marker"]
            for name in groups:
                buckets[name].update(calls=1, savings=delta, wins=int(delta > 0), ties=int(delta == 0))
            c = sessions[row.get("session", "fixture")]
            c.update(calls=1, savings=delta)
            if not answer["lowYield"]:
                c.update(ordinary_calls=1, ordinary_savings=delta)
            if "label" in row:
                fixtures.append({"case": row["label"], "stdout_tokens": n, "raw_call": raw_input + raw_output + tokens(header),
                                 "compact_call": new_input + new_output + tokens(header), "saving": delta})
    finally:
        worker.stdin.close()
        if worker.wait() != 0:
            raise RuntimeError("JS verifier failed")
    gu, gy = tokens(GUIDE), tokens(YIELD_GUIDE)
    participants = [s for s in sessions.values() if s["ordinary_calls"]]
    active = counts.get("active_sessions", len(sessions))
    return {"population": counts, "classification": classified, "totals": totals, "buckets": dict(sorted(buckets.items())),
            "input_overhead_distribution": dict(sorted(input_overheads.items())),
            "net": sum(deltas), "median_net_per_call": statistics.median(deltas) if deltas else None,
            "wins_ties_losses": [sum(d > 0 for d in deltas), deltas.count(0), sum(d < 0 for d in deltas)],
            "matched_sessions": len(sessions), "guide_tokens": gu,
            "after_guide_matched_sessions": sum(deltas) - gu * len(sessions),
            "sessions_recouping_guide": sum(c["savings"] > gu for c in sessions.values()),
            "after_guide_all_active_sessions": sum(deltas) - gu * active,
            "ordinary_yield_sessions": len(participants), "yield_guide_tokens": gy,
            "ordinary_after_guide_participating_sessions": sum(s["ordinary_savings"] - gy for s in participants),
            "ordinary_after_guide_all_active_sessions": sum(s["ordinary_savings"] for s in participants) - gy * active,
            **({"fixtures": fixtures} if fixtures else {})}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--rollouts", type=Path, nargs="+", help="Codex rollout directories; omit for public fixtures")
    p.add_argument("--since", default="2026-12-01")
    p.add_argument("--until", default="2026-12-03T09:41:54")
    p.add_argument("--acorn", type=Path, help="absolute path to the Node acorn package or its entrypoint")
    p.add_argument("--request-replay", action="store_true", help="fixed-request sensitivity on complete rollout threads")
    args = p.parse_args()
    if args.request_replay and not args.rollouts:
        p.error("--request-replay requires --rollouts")
    if args.rollouts:
        rows, counts = rollout_rows(args.rollouts, args.since, args.until)
    else:
        rows = json.loads(subprocess.check_output(["node", str(BRIDGE), "fixtures"], text=True))
        counts = {"fixture_cases": len(rows)}
    observe = {} if args.request_replay else None
    summary = measure(rows, counts, args.acorn, observe)
    if args.request_replay:
        from trajectory import request_replay
        summary = request_replay(args.rollouts, args.since, args.until, observe, tokens(GUIDE))
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
