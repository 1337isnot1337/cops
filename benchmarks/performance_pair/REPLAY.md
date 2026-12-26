# What changed in the terminal

On seven pinned projects, `g` saved another 109,559 tokens across 511
searches and file listings. Most of the difference came from numbered
context. The formatter lists the hits and gives the width on either side
once. For instance, `@@12-14,16±2` covers lines 10 through 18. The next
window in that file can reuse the same width.
The output still shows the source lines and which ones matched.

These are local counts with tiktoken 0.14.0 and `o200k_base`. They include
the command and its untrimmed reply unless specified. They exclude model
instructions, cache hits on earlier requests and follow-up decisions. The
separate live experiments measured those costs.

https://github.com/1337isnot1337/cops/tree/main/benchmarks/reference_context

## Search and listing results

| Workload | Calls | Unpacked | Before | After | Shorter / tied / longer vs before |
| --- | ---: | ---: | ---: | ---: | ---: |
| Filenames and counts | 343 | 209,669 | 126,011 | 125,570 | 77 / 266 / 0 |
| Numbered hits and context | 168 | 8,925,516 | 4,769,053 | 4,659,935 | 89 / 79 / 0 |
| Combined | 511 | 9,135,185 | 4,895,064 | 4,785,505 | 166 / 345 / 0 |
| Long listings, output only | 104 | 35,171 | 24,156 | 19,104 | 67 / 37 / 0 |

The first three rows compare commands invoking ripgrep 14.1.0 directly
and through `g`. The test checks status, stderr and byte-for-byte recovery.
The new decoder also restored streams from the previous build. Use the new
decoder for new streams. The 84 searches with `-n -C2` saved 108,457 tokens
against the previous build. The remaining 84 with `-n` saved 661. The
largest trees contribute most to the totals. A separate, overlapping COPS
replay of 194 searches fell from 8,910,979 to 8,887,886 tokens. Twenty-eight
improved, none grew.

The last row feeds identical `ls -la` output to each build. The snapshots
come from Git archives, where many files share a timestamp. Rows with the
same date can put it in a header once. A working directory with varied
timestamps may save less. In a synthetic example containing two runs of
eight files with different dates, the command and reply took 250 tokens
before and 162 after.

## Calls, failures and recovery

* `29 -la 'add_*' src/cops_core.py src/cops_reads.py` in the baseline tree
  fell from 612 to 469 tokens by grouping consecutive lines in each scope.
  `29 -la 'test_*' tests/test_source.py` held at 124. In both cases the
  JSON from `529` stayed identical. `cops -h` fell from 192 to 186 tokens.
* Eighty inclusions of a header with a short GCC warning took 2,643 tokens
  with the old `g --blocks` and 1,225 with the new one. Longer warnings,
  repeated build progress and distinct messages tied. A synthetic stream
  of 20 warning and note pairs separated by unique unit numbers fell from
  643 to 229. The decoder restored all original bytes.
* One pytest case with three failures and a setup error fell from 141 to
  116 tokens. Shared diagnoses appear once when grouping shortens the
  report. The five other cases tied. The test compares exit status and
  saved logs after normalizing durations.

A source reread can now refer to a single distinctive line that moved.
The reader checks the bytes, requires a unique anchor in both versions
and limits how much history it scans across all ranges in a file. Each
row below covers 60 source commits ending at the indicated revision.
The sets can overlap. Each file starts a fresh session. We replayed its
successive Git blobs, expanded every handle and compared the full bytes.

| End revision | Files / reads | Rereads before → after | Handles | Initial reads, rereads and every recovery |
| --- | ---: | ---: | ---: | ---: |
| `1738822` | 33 / 158 | 33,815 → 33,175 | 628 → 662 | 1,244,050 → 1,244,528 |
| `2f75034` | 27 / 116 | 21,509 → 21,147 | 369 → 386 | 817,704 → 817,946 |
| `59d0f39` | 56 / 218 | 45,003 → 44,161 | 781 → 827 | 1,527,647 → 1,528,309 |

No individual reread grew. **Recovering every handle cost slightly more**
in all three runs. Use session history when earlier source remains available
to the agent. Start a fresh session when that context has been discarded.

## Reproduce the comparisons

The baseline is `59d0f39828a173c898b1bc62824a9d6b7c811a93`. The measured
command implementations are in `60fa15307682530e46eb0a9246c190b38c02ca39`.
The summary records the binaries, project and mode breakdowns, full history
revisions and control cases.

https://github.com/1337isnot1337/cops/blob/main/benchmarks/performance_pair/replay.json

Use the same six fixture repositories and build procedure as the earlier
comparison. Set `BEFORE` and `AFTER` to those two extracted revisions, each
with `build/cops-read` and `build/cops-context` built. Set `REPO` to the
checkout with the updated benchmark scripts and complete history. The
listing run used GNU ls on Linux with the C locale and UTC. Directory
metadata and archive dates can change listing counts.

https://github.com/1337isnot1337/cops/blob/main/benchmarks/performance_pair/TOKENS.md#repeat-the-runs

```bash
scripts="$REPO/benchmarks/performance_pair"
python "$scripts/tokens.py" "$BEFORE" "$AFTER" --repo "$REPO" --fixtures "$FIXTURES" --rows "$OUT/search.jsonl" --ls
python "$REPO/benchmarks/context_pair.py" --repo "$REPO" --before "$BEFORE/build/cops-context" --after "$AFTER/build/cops-context" --rows "$OUT/contexts.jsonl"
PYTHONPATH="$scripts" python - "$BEFORE" "$AFTER" <<'PY'
from pathlib import Path
import sys
import workflows
roots = [Path(name).resolve() for name in sys.argv[1:]]
for name, status, files in workflows.pytest_cases():
    print(name, workflows.pytest_pair(roots, name, status, files))
PY
```

For the history loop in the earlier instructions, set `workflows.REV` to
each full end revision and use its extracted source for the second
argument of `workflows.history`. Call `workflows.reads` with the two
measured builds. Sum `rereads`, `references` and `with_recovery` separately.
