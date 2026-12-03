"""Weight fixed-script pytest output differences by the actual later provider requests."""

import argparse
from collections import Counter, defaultdict
from fractions import Fraction
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from agents import save_json
from warm_workflows import file_sha
from wheel_ordinary import ORDER


def summarize(root, panel, name, enc, repeats):
    d = root / 'submissions' / name
    historical = json.loads((d / 'row.json').read_text())
    data = json.loads((panel / name / 'replay.json').read_text())
    assert data['events_sha'] == file_sha(d / 'events.jsonl')
    calls = {c['item_id']: c for c in data['calls']}
    requests = []
    receipt_times = []
    item_times = {}
    stage_starts = {}
    stages = {}
    started = {}
    ended = {}
    seen = Counter()
    prefixes = defaultdict(str)
    early = Counter()
    stage = 0
    markers = compactions = 0
    window = set()
    for event in map(json.loads, (d / 'events.jsonl').open()):
        method = event.get('method', '')
        p = event.get('params', {})
        it = p.get('item', {})
        id = it.get('id')
        if method == 'turn/started':
            stage += 1
            stage_starts[stage] = event["emittedAtMs"]
            stages[stage] = dict(usage=Counter(), exposure=Counter())
        if 'compact' in method.lower() or it.get('type', '').lower() == 'contextcompaction':
            compactions += 1
        if method == 'thread/tokenUsage/updated':
            u = p['tokenUsage']
            last = u['last']
            seen.update({k: last[k] for k in ('inputTokens', 'cachedInputTokens', 'outputTokens')})
            assert all(seen[k] == u['total'][k] for k in seen)
            window.add(u['modelContextWindow'])
            requests.append((stage, last['inputTokens']))
            receipt_times.append(event['emittedAtMs'])
            stages[stage]['usage'].update(
                input=last['inputTokens'],
                cached_input=last['cachedInputTokens'],
                output=last['outputTokens'],
                provider_total=last['inputTokens'] + last['outputTokens'],
                requests=1,
            )
            # Prefix bytes were observable by the app at this exact receipt, but a client might hold them until completion.
            for key in started.keys() - ended.keys():
                early[key] += len(enc.encode_ordinary(prefixes[key]))
        elif method == 'item/started' and id in calls:
            started[id] = len(requests)
            item_times[id] = [it["startedAtMs"]]
        elif method == 'item/commandExecution/outputDelta' and p.get('itemId') in calls:
            prefixes[p['itemId']] += p['delta']
        elif method == 'item/completed' and id in calls:
            c = calls[id]
            body = it['aggregatedOutput']
            assert (
                prefixes[id] == body
                and c['historical_tokens'] == len(enc.encode_ordinary(body))
                and c['stage'] == stage
            )
            ended[id] = len(requests)
            item_times[id].append(it["completedAtMs"])
            markers += bool(re.search(r'(?:output|tokens?) (?:omitted|truncated)|output exceeded', body, re.I))
    assert len(started) == len(ended) == len(calls) and len(window) == 1 and not compactions
    repeated = [json.loads((r / name / 'replay.json').read_text()) for r in repeats]
    checks = []
    conditional = Counter()
    stats = Counter()
    for key, c in calls.items():
        ar = c['index']
        st = c['stage']
        total = len(requests)
        issue_end = ended[key] + 1
        shell = name.endswith('-shell')
        live = c['historical_tokens']
        raw, compact = (live, c['cops']['tokens']) if shell else (c['shell']['tokens'], live)
        delta = raw - compact
        assert (
            c['normalized_live_matches']
            and c['shell']['failed_nodes_sha256'] == c['cops']['failed_nodes_sha256']
        )
        deltas = [delta]
        for other in repeated:
            z = other['calls'][ar - 1]
            assert z['file_state_sha'] == c['file_state_sha'] and z['cmd_sha'] == c['cmd_sha']
            assert all(z[v]['selection'] == c[v]['selection'] for v in ('shell', 'cops'))
            deltas.append(live - z['cops']['tokens'] if shell else z['shell']['tokens'] - live)
        assert total > issue_end and delta >= 0
        exposed_per_stage = Counter(k for k, v in requests[issue_end:])
        stats.update(pytest_calls=1, one_copy_local_tokens=delta, fixed_once_shell=raw, fixed_once_cops=compact)
        contribution = (total - issue_end) * delta
        conditional.update(
            full_retention=contribution,
            one_use=delta,
            same_stage_only=delta * exposed_per_stage[st],
            cap256=(min(256, raw) - min(256, compact)) * (total - issue_end),
            cap512=(min(512, raw) - min(512, compact)) * (total - issue_end),
            sample_low=min(deltas) * (total - issue_end),
            sample_high=max(deltas) * (total - issue_end),
        )
        # If one request fits inside a long-running command, raw bytes could reach an earlier
        # continuation. The COPS trajectory lacks timings of an alternative live ordinary stdout.
        overlap = ended[key] - started[key]
        partial = early[key] if shell else raw * overlap
        conditional['extra_early_prefix_ceiling'] += partial
        for k, n in exposed_per_stage.items():
            stages[k]['exposure']['all_retained_direct_saving'] += n * delta
            if k == st:
                stages[k]['exposure']['same_stage_origin'] += n * delta
        stages[st]['exposure'].update(
            new_outputs=1,
            one_copy_local_saving=delta,
            full_retention_from_outputs_emitted_here=contribution,
            emitted_during_open_request=overlap,
            early_prefix_extra_ceiling=partial,
        )
        checks.append(
            dict(
                stage=st,
                command=ar,
                collection=c['shell']['collected'],
                failed=c['shell']['failed'],
                started_after_receipts=started[key],
                completed_after_receipts=ended[key],
                tool_start_ms_into_stage=item_times[key][0] - stage_starts[st],
                tool_end_ms_into_stage=item_times[key][1] - stage_starts[st],
                next_receipt_ms_after_tool_end=receipt_times[issue_end - 1] - item_times[key][1],
                later_complete_requests=total - issue_end,
                later_same_stage=exposed_per_stage[st],
                original_shell_vs_cops=[raw, compact],
                repeat_delta_range=[min(deltas), max(deltas)],
                same_script_sha256=c['cmd_sha'],
                pre_call_state_sha256=c['file_state_sha'],
                selected_nodes_sha256=c['shell']['selection'],
            )
        )
    assert all(
        s['usage']['provider_total'] == p['inputTokens'] + p['outputTokens']
        for s, p in zip(stages.values(), historical['turns'])
    )
    return dict(
        arm=name,
        primary_replay_verified=True,
        stages=list(stages.values()),
        tests=checks,
        one_copy=stats,
        counterfactual=conditional,
        actual_receipts=total,
        window=window.pop(),
        max_input=max(n for _, n in requests),
        input_decreases=sum(b < a for (_, a), (_, b) in zip(requests, requests[1:])),
        compaction_events=compactions,
        stdout_truncation_markers=markers,
        largest_live_body=max(c['historical_tokens'] for c in calls.values()),
        nondeterministic_compiler_files=sum(x['nondeterministic_compiler_outputs'] for x in data['milestones']),
    )


def main():
    import tiktoken

    p = argparse.ArgumentParser(description=__doc__)
    for k in ('root', 'panel', 'out'):
        p.add_argument('--' + k, required=True, type=Path)
    p.add_argument('--repeat', action='append', default=[], type=Path)
    a = p.parse_args()
    enc = tiktoken.get_encoding('o200k_base')
    rows = [summarize(a.root, a.panel, n, enc, a.repeat) for n in ORDER]
    paths = {}
    pooled = {}
    for group in ('shell', 'cops'):
        members = [r for r in rows if r['arm'].endswith('-' + group)]
        paths[group] = sum((Counter(r['counterfactual']) for r in members), Counter())
        pooled[group] = sum((Counter(s['usage']) for r in members for s in r['stages']), Counter())
    pair_diagnostics = []
    for pair in (1, 2):
        base, candidate = (next(r for r in rows if r['arm'] == f'{pair}-{g}') for g in ('shell', 'cops'))
        overlap = {}
        for field in ('same_script_sha256', 'selected_nodes_sha256'):
            x, y = (Counter((c['stage'], c[field]) for c in r['tests']) for r in (base, candidate))
            overlap[field] = sum((x & y).values())
        parts = []
        for x, y in zip(base['stages'], candidate['stages']):
            a0, a1 = x['usage'], y['usage']
            n0, n1 = a0['requests'], a1['requests']
            m0, m1 = Fraction(a0['provider_total'], n0), Fraction(a1['provider_total'], n1)
            count = (n1 - n0) * m1
            size = n0 * (m1 - m0)
            assert count + size == a1['provider_total'] - a0['provider_total']
            parts.append(
                dict(
                    measured_candidate_minus_stock=a1['provider_total'] - a0['provider_total'],
                    request_count_component=float(count),
                    mean_request_size_component=float(size),
                )
            )
        pair_diagnostics.append(
            dict(pair=pair, overlap_within_stage=overlap, measured_cost_decomposition_by_stage=parts)
        )
    save_json(
        a.out,
        dict(
            plan_sha256=file_sha(a.root / 'plan.json'),
            tokenizer='o200k_base',
            primary_replay_runs_per_command=1 + len(a.repeat),
            measured_provider=pooled,
            paired=pair_diagnostics,
            fixed_trajectory_local_estimates=paths,
            rows=rows,
        ),
    )


if __name__ == '__main__':
    main()
