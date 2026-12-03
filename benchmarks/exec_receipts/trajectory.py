"""Fixed-request text accounting for fresh completed top-level threads."""
import json
from bisect import bisect_right
from collections import Counter


def thread(path, since, until, observe):
    session = path.stem[-36:]
    metas, usages, calls, results = set(), {}, {}, {}
    started = ended = -1
    compacted = beyond = False
    with path.open() as stream:
        for pos, line in enumerate(stream):
            event = json.loads(line)
            kind = event["type"]
            item = event.get("payload") or {}
            event_ts = event.get("timestamp", "")
            if event_ts >= until:
                continue
            if kind == "session_meta":
                # A resumed/forked history may carry metadata for multiple threads.
                source = item.get("source")
                metas.add((item.get("id"), str(source), item.get("timestamp", event_ts)))
            if kind in ("compacted", "context_compacted") or (
                kind == "event_msg" and (
                    item.get("type") in ("context_compacted", "context_compaction") or
                    (item.get("item") or {}).get("type") == "ContextCompaction")
            ):
                compacted = True
            if kind == "token_usage_record" and item.get("thread_id") == session:
                if not since <= event_ts < until:
                    beyond = True
                elif item.get("response_id") and item.get("usage") is not None:
                    usages.setdefault(item["response_id"], pos)
            if kind == "event_msg":
                if item.get("type") == "task_started":
                    started = pos
                elif item.get("type") == "task_complete":
                    ended = pos
            if kind == "response_item" and item.get("call_id") in observe:
                key = item["call_id"]
                if item.get("type") == "custom_tool_call":
                    calls.setdefault(key, pos)
                elif item.get("type") == "custom_tool_call_output":
                    results.setdefault(key, pos)
    if not metas:
        return "outside_or_incomplete", None
    if len(metas) != 1:
        return "multiple_session_metadata", None
    agent, source, created = metas.pop()
    if agent != session or source not in ("cli", "vscode", "exec") or not since <= created < until:
        return "not_fresh_top_level", None
    if beyond or ended < 0 or started >= ended or any(p > ended for p in usages.values()):
        return "outside_or_incomplete", None
    if compacted:
        return "compacted", None
    if not 8 <= len(usages) <= 40 or len(calls) < 3:
        return "request_or_call_count", None
    requests = sorted(usages.values())
    matched = []
    for key, pos in calls.items():
        i = bisect_right(requests, pos)
        result_pos = results.get(key, -1)
        if i == len(requests) or not requests[i] < result_pos or bisect_right(requests, result_pos) != i + 1:
            return "ambiguous_request_join", None
        matched.append((len(requests) - i - 1, *observe[key]))
    return "enrolled", (len(requests), matched)


def request_replay(roots, since, until, observe, guide):
    exclusions = Counter()
    samples = []
    paths = sorted({p for root in roots for p in root.rglob("*.jsonl")})
    ids = Counter(p.stem[-36:] for p in paths)
    for path in paths:
        if ids[path.stem[-36:]] > 1:
            exclusions["duplicate_session_file"] += 1
            continue
        status, sample = thread(path, since, until, observe)
        exclusions[status] += 1
        if sample:
            samples.append(sample)
    scenarios = {}
    for mode in ("first_next_only", "all_later", "all_later_small_receipts_only"):
        total = Counter()
        wins = 0
        for requests, matches in samples:
            row = Counter(guide_input=requests * guide)
            for later, extra_js, saved_result, size in matches:
                copies = min(1, later) if mode == "first_next_only" else later
                row.update(emitted_js=extra_js, repeated_js=copies * extra_js, later_copies=copies)
                if mode != "all_later_small_receipts_only" or size <= 4096:
                    row["result_savings"] += copies * saved_result
                else:
                    row["omitted_result_savings_copies"] += copies
            row["net"] = row["result_savings"] - row["guide_input"] - row["emitted_js"] - row["repeated_js"]
            wins += row["net"] > 0
            total.update(row)
        scenarios[mode] = {**total, "sessions_winning": wins}
    return {"classification": exclusions, "guide_tokens_per_request": guide, "sessions": len(samples),
            "recorded_requests": sum(n for n,_ in samples), "matched_calls": sum(len(m) for _,m in samples),
            "scenarios": scenarios}
