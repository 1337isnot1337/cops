"""Verify and price the positional shell recipe against the same named raw-output frame."""

import argparse
from collections import Counter, defaultdict
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import tiktoken

import frame
from measure import collect, command

SCRIPT = Path(__file__).with_suffix(".js")
TIP = Path(__file__).with_suffix(".tip")
CLIPPED = frame.CLIP
LEGEND = ("Array header [chunk_id,wall_time_seconds,exit_code,original_token_count]. "
          "Double brackets mean session_id replaces exit_code. Objects keep names. After first LF is output.")


def recipes():
    named, positional, unpack_named, unpack_positional = json.loads(
        subprocess.check_output(["node", SCRIPT, "--recipes"], text=True))
    assert named == frame.HELPER
    setup = 'store("x",' + json.dumps(positional) + ');'
    guide = frame.GUIDE.replace(frame.SETUP, setup) + " " + LEGEND
    assert TIP.read_text().rstrip("\n") == guide
    return setup, guide, unpack_named, unpack_positional


def replay(manifest, captured=False):
    setup, guide, unpack_named, unpack_positional = recipes()
    encodings = [tiktoken.get_encoding(n) for n in ("o200k_base", "cl100k_base")]
    coverage = Counter()
    sessions = defaultdict(list)
    with subprocess.Popen(["node", SCRIPT, "--stream"], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, text=True) as verifier:
        def observe(sid, stamp, kind, source, args, parts, _results):
            if kind not in ("full", "stringify"):
                return
            coverage["full"] += 1
            if len(parts) != 2 or not isinstance(parts[1], str):
                return
            record = parts[1]
            qualified = frame.frame(record)
            if qualified is None:
                return
            named, meta, body = qualified
            coverage["parseable"] += 1
            if any(CLIPPED.search(part) for part in parts if isinstance(part, str)):
                coverage["marker"] += 1
                if not captured:
                    return
            coverage["matched"] += 1
            verifier.stdin.write(record + "\n")
            verifier.stdin.flush()
            line = verifier.stdout.readline()
            if not line:
                raise ValueError("JS verifier exited before returning a header")
            old_header, new_header = json.loads(line)
            assert named == old_header + "\n" + body
            coverage["canonical" if new_header.startswith("[") else "named_fallback"] += 1
            positional = new_header + "\n" + body
            mode = "running" if meta.get("session_id") is not None else "success" if meta.get("exit_code") == 0 else "error"
            reuse = f'await eval(load("x"))({args})'
            prices = []
            for enc in encodings:
                nt = lambda s: len(enc.encode_ordinary(s))
                # Explicit reconstruction in another tool call: send the complete visible
                # frame as a JSON string literal and return the original full result.
                def recover(decoder, packed):
                    return nt("text((" + decoder + ")(" + json.dumps(packed, ensure_ascii=False) + "))") + nt(record)
                prices.append(dict(raw=nt(record), direct=nt(command(kind, args)), reuse=nt(reuse),
                                   named=nt(named), positional=nt(positional),
                                   setup0=nt(frame.SETUP + reuse) - nt(reuse), setup1=nt(setup + reuse) - nt(reuse),
                                   recovery0=recover(unpack_named, named), recovery1=recover(unpack_positional, positional)))
            sessions[sid].append((stamp, mode, prices))

        counts, _, slots, _, _ = collect(manifest, [], on_result=observe)
        verifier.stdin.close()
        if verifier.wait() != 0:
            raise ValueError("JS verifier failed")
    data = {}
    for index, enc in enumerate(encodings):
        nt = lambda s: len(enc.encode_ordinary(s))
        legend = nt(frame.POINTER + " " + LEGEND) - nt(frame.POINTER)
        guide_extra = nt(guide) - nt(frame.GUIDE)
        fetch = 'text((await tools.exec_command({cmd:"cat benchmarks/code_mode_wrappers/positional.tip"})).output)'
        named_fetch = 'text((await tools.exec_command({cmd:"python benchmarks/code_mode_wrappers/frame.py --tip"})).output)'
        fetch_price = nt(fetch) + nt(guide + "\n")
        named_fetch_price = nt(named_fetch) + nt(frame.GUIDE + "\n")
        totals, sessions_by_size, threshold, votes, category = Counter(), defaultdict(Counter), Counter(), Counter(), defaultdict(Counter)
        for sid, events in sessions.items():
            if {"x", "*"} & slots[sid]:
                totals["conflict_calls"] += len(events)
                continue
            totals["activated_sessions"] += 1
            cumulative, first_win = -legend, None
            for i, (_, mode, prices) in enumerate(sorted(events, key=lambda row: row[0])):
                v = prices[index]
                overhead = v["setup1"] - v["setup0"] if i == 0 else 0
                gross = v["named"] - v["positional"]
                gain = gross - overhead
                cumulative += gain
                if first_win is None and cumulative > 0:
                    first_win = i + 1
                totals.update(active_calls=1, named_savings_vs_concise=v["raw"] + v["direct"] - v["named"] - v["reuse"] - (v["setup0"] if i == 0 else 0),
                              gross_output=gross, added_setup=overhead, incremental=gain,
                              all_recovery_named=v["recovery0"], all_recovery_positional=v["recovery1"])
                if i == 0:
                    totals.update(first_recovery_named=v["recovery0"], first_recovery_positional=v["recovery1"])
                votes["win" if gain > 0 else "loss" if gain < 0 else "tie"] += 1
                category[mode].update(calls=1, gross_output=gross, incremental=gain)
            bucket = "1-7" if len(events) <= 7 else "8" if len(events) == 8 else "9+"
            sessions_by_size[bucket].update(sessions=1, wins=int(cumulative > 0), net=cumulative)
            threshold[str(first_win) if first_win is not None else "never"] += 1
        net, active = totals["incremental"], totals["activated_sessions"]
        after = net - active * legend
        data[enc.name] = dict(totals=totals, call_votes=votes, by_status=category,
                              sessions_after_legend=sessions_by_size, first_positive_after_legend=threshold,
                              prices=dict(named_guide=nt(frame.GUIDE), positional_guide=nt(guide),
                                          extra_guide=guide_extra, extra_legend=legend,
                                          positional_fetch=fetch_price, named_fetch=named_fetch_price,
                                          named_decoder=nt(unpack_named), positional_decoder=nt(unpack_positional)),
                              net=dict(legend_per_activated=after, legend_per_matching=net - len(sessions) * legend,
                                       legend_per_scanned=net - counts["distinct_session_ids"] * legend,
                                       legend_per_active_call=net - totals["active_calls"] * legend,
                                       legend_per_usage=net - counts["validated_provider_receipts"] * legend,
                                       full_guide_fetched_on_both=net - active * (fetch_price - named_fetch_price),
                                       full_guide_fetched_positional_only=net - active * fetch_price,
                                       recovery_first_on_both=after + totals["first_recovery_named"] - totals["first_recovery_positional"],
                                       recovery_first_on_positional_only=after - totals["first_recovery_positional"],
                                       recovery_all_on_both=after + totals["all_recovery_named"] - totals["all_recovery_positional"]))
    return dict(coverage=coverage, scanned_sessions=counts["distinct_session_ids"], matched_sessions=len(sessions),
                usage_receipts=counts["validated_provider_receipts"], encodings=data)


def lookup_prices(cli):
    """Measure the actual single-block, output-only cold lookups from the repo root."""
    result = {}
    with tempfile.TemporaryDirectory() as directory:
        for name in ("c", "8", "9"):
            (Path(directory) / name).symlink_to(cli.resolve(strict=True))
        env = {**os.environ, "PATH": directory + os.pathsep + os.environ.get("PATH", "")}
        for args in (["9"], ["9", "p"], ["c", "frame"], ["c", "frame", "p"],
                     ["c", "id", "frame"], ["8", "positional"], ["8", "shell", "frame"],
                     ["cat", "benchmarks/code_mode_wrappers/positional.tip"],
                     ["python", "benchmarks/code_mode_wrappers/frame.py", "--tip"]):
            cmd = " ".join(args)
            code = 'text((await tools.exec_command({cmd:' + json.dumps(cmd) + '})).output)'
            argv = [sys.executable, *args[1:]] if args[0] == "python" else args
            output = subprocess.check_output(argv, cwd=SCRIPT.parents[2], env=env).decode()
            result[cmd] = {}
            for name in ("o200k_base", "cl100k_base"):
                enc = tiktoken.get_encoding(name)
                result[cmd][name] = [len(enc.encode_ordinary(code)), len(enc.encode_ordinary(output))]
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--captured", action="store_true", help="also include parseable replies containing truncation markers")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("manifest", type=Path, nargs="?")
    group.add_argument("--check", action="store_true")
    group.add_argument("--lookups", type=Path, metavar="CLI", help="price real numeric, named and discovery calls")
    args = parser.parse_args()
    if args.check:
        recipes()
        subprocess.run(["node", SCRIPT, "--check"], check=True)
    elif args.lookups:
        print(json.dumps(lookup_prices(args.lookups), indent=2))
    else:
        print(json.dumps(replay(args.manifest, args.captured), indent=2, sort_keys=True))
