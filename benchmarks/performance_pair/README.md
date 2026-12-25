# Paired COPS measurements

For the follow-up on search output, source reads, pytest and retries, see
https://github.com/1337isnot1337/cops/blob/main/benchmarks/performance_pair/TOKENS.md

These runs compare the public tree at `173882250e64e09a5f49fb645079c5b417040f66`
with the first round of improvements at `baeeb25fb10ba6520ca4e77ca4f59bc24ff40dfb`.
The accompanying `results.json` identifies both
source trees and binaries by SHA-256. It records the controls as well as the
workloads that improved. All measurements were local. The token counts cover
commands and replies, with no model requests.

## Results on Linux x86-64

The main comparison used Python 3.14.6 and 25 pairs of fresh processes per
case. Two warm-up pairs were discarded. The runner alternated which binary ran
first and required identical output, diagnostics and status on every round.
The table gives median CPU milliseconds for selected cases.

| Workload | Before | After | Faster pairs |
| --- | ---: | ---: | ---: |
| Local batch of a line count, source range and literal hits | 54.85 | 0.78 | 25/25 |
| First 12,000 JSONL rows, two selected fields | 330.69 | 34.30 | 25/25 |
| Default JSONL page, same file | 1.00 | 1.02 | 7/25 |
| Three case-insensitive terms in a UTF-8 log | 166.29 | 25.54 | 25/25 |
| Head and tail of a 200,000-line log | 4.33 | 1.64 | 25/25 |
| Portable tally of an integer field in 40,000 rows | 259.03 | 160.35 | 25/25 |

No single multiplier describes the CLI. For example, in a second comparison
using the wheel 0.45.1 source distribution, three reads of Python source took
52.90 and 2.78 ms with a warm index. With an empty index they took 61.20 and
62.09 ms. A mixed batch that also built a task brief still used Python and took
68.63 and 61.55 ms with a warm index. The harness checked every frame against
the corresponding standalone portable read.

This was a shared machine. In 11 pairs using the same baseline binary on both
sides, the median absolute paired difference across 38 cases was 0.9% of
baseline CPU time and 3.9% of wall time. Small changes can reflect that noise.
Each paired delta is the median of the individual after-minus-before differences.
The quartiles and win count use those same pairs. Peak RSS is the Linux
`wait4` maximum in KiB and does not sum simultaneous processes.

## Output and recovery

* **Source reads.** The last 60 first-parent commits that touched the source or
  native directories produced 158 snapshots of 33 files. Each file started
  with a fresh session. Rereads cost 40,631 tokens before and 38,466 after,
  with 750 and 526 references respectively. Including initial reads, totals
  were 231,906 and 229,741. Eighteen files got shorter and 15 were unchanged.
  Every reference was expanded and checked against the requested bytes.
  Paying for every expansion separately would bring the new total to
  1,242,610, slightly above the 1,235,022 tokens for plain reads. The benefit
  depends on reusing context the reader already delivered.
* **Search.** On the pinned tree, 24 of 194 commands got shorter, 158 were
  unchanged and 12 got longer. Median change was zero. Numbered searches
  stayed the same. Across 12 unnumbered searches per mode, `-A100` saved
  5.1%, `-A40` saved 1.1%, and `-C2` grew by 252 tokens out of 975,655.
  Long windows dominate any pooled total. The formatter requires more
  evidence before sharing a path after a separator, so similar filenames
  can cost extra. Both versions must restore raw ripgrep bytes, and the new
  decoder must also restore older streams. Keep the new packer and decoder
  together for long windows.
* **Pytest.** Five synthetic failures caused by one missing argument went from
  196 to 108 tokens. The separate-assertion and passing controls stayed at
  72 and 14. The comparison checks expected names, locations, diagnoses and
  counts in the compact output. It also compares full reports after removing
  elapsed time. Log names and temporary paths are normalized when pricing replies.

## Reproduce

Use Bash on Linux. Set `BEFORE` to an empty directory, `AFTER` to a full
checkout at `baeeb25`, `OUT` to a new results directory, and `WHEEL`
to the wheel 0.45.1 source archive. Use absolute paths. The archive's expected
SHA-256 is `661e1abd9198507b1409a20c02106d9670b2576e916d58f520316666abca6729`.
Keep the same compiler, flags and optional libraries in both builds. The
recorded run included Jansson 2.14, yyjson 0.13, MD4C, utf8proc, zlib, LZ4,
libcrypto and libcurl. Install the regular parser wheels in both trees.
Use a Python with tar extraction filters, pytest, tiktoken and the
`o200k_base` encoding available. The recorded search used ripgrep 14.1.0
and tiktoken 0.14.0. Git, Bash, a C compiler, GNU Make and coreutils are required.

```bash
set -euo pipefail
rev=173882250e64e09a5f49fb645079c5b417040f66
mkdir -p "$BEFORE" "$OUT"
test -z "$(ls -A "$BEFORE")"
git -C "$AFTER" archive "$rev" | tar -x -C "$BEFORE"
for tree in "$BEFORE" "$AFTER"; do
    make -j1 -C "$tree" all build/cops-context
    make -j1 -C "$tree" parsers
done
bench="$AFTER/benchmarks"
cc -O2 "$bench/resource_run.c" -o "$OUT/measure"
pair=(python3 "$bench/performance_pair.py")
"${pair[@]}" "$BEFORE" "$BEFORE" --rounds 11 --measure "$OUT/measure" > "$OUT/control.json"
"${pair[@]}" "$BEFORE" "$AFTER" --rounds 25 --measure "$OUT/measure" > "$OUT/timing.json"
python3 "$bench/performance_pair/heldout.py" "$BEFORE" "$AFTER" \
    --rounds 21 --measure "$OUT/measure" --sdist "$WHEEL" > "$OUT/wheel.json"
python3 "$bench/performance_pair/workflows.py" "$BEFORE" "$AFTER" \
    --repo "$AFTER" > "$OUT/workflows.json"
python3 "$bench/context_pair.py" --repo "$AFTER" --before "$BEFORE/build/cops-context" \
    --after "$AFTER/build/cops-context" --rows "$OUT/search.jsonl" > "$OUT/search.json"
```

The timing and workflow scripts reject stale native targets and mismatched
flag stamps. Use `--case NAME` to select individual timing workloads. For
the six startup comparisons in `portable`, repeat the timing command under
Python 3.12 with 17 rounds and one `--case` for each listed name. Search
cases marked clipped use the first 4,001 bytes through `g --exec`. The
normal command and the pipeline can have different exit codes. Each case
is compared with its own ripgrep invocation.
