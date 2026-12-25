# Token costs for repeated COPS work

The largest reductions came from keeping a skipped test from triggering a full
pytest report and from avoiding a second copy of a proposed file. Search
results changed less. Across 511 searches and listings in seven repositories,
the updated formatter used 104,458 fewer tokens than the previous build
(2.1%). Each search restored the exact ripgrep bytes and kept its exit status
and stderr.

These are local replays. The counts cover the command and its reply, or
the prompts and scripted responses in the retry experiment. We used
`o200k_base` from tiktoken 0.14.0. There were no provider requests. The
measurements cannot tell how often an agent will choose a command, retrieve
saved output or make another request.

Three revisions distinguish the two rounds of changes.

| Label | COPS revision |
| --- | --- |
| Original main | `173882250e64e09a5f49fb645079c5b417040f66` |
| First round | `baeeb25fb10ba6520ca4e77ca4f59bc24ff40dfb` |
| Token changes | `c6950f1e1e3e4c148371c5434565fbd603d0a51f` |

## Pytest

Each row counts the same `pytest -q` command and the agent-visible text in
both runs. The reporter keeps the failure locations and pytest's own skip,
xfail and xpass reasons. A long operand repeated on a `where` line can appear
once with its source in parentheses.

| Tests | First round | Token changes |
| --- | ---: | ---: |
| Click, three failures, default configuration | 209 | 171 |
| Click, clean, default configuration | 28 | 28 |
| Click, three failures, project adds `-ra` | 905 | 256 |
| Click, clean, project adds `-ra` | 160 | 113 |
| wheel, one failure, optional module skipped | 334 | 123 |
| wheel, clean, optional module skipped | 72 | 54 |
| wheel, same failure without the optional module | 86 | 86 |
| wheel, clean without the optional module | 17 | 17 |

Click ran the options, terminal UI and chain tests with pytest 8.4.2. The
edit reversed the case-sensitivity check. All four runs had 21 skips and
one expected failure. Only the two rows marked `-ra` changed the project
configuration. On wheel we changed the timestamp environment key and ran
the wheel file and metadata tests with pytest 9.2.0. Adding the source
distribution tests led to one skip because flit was absent. wheel already
requests skip reasons in its configuration.

The replay checks the expected failures, counts, locations and reasons.
For failures it also compares the complete reports, using the original
stdout when the earlier build printed the whole report. Elapsed times,
object addresses and temporary log paths are normalized. Fetching the log
would add tokens. An explicit `pytest -ra` still requests the regular report.

## Source rereads

For each file touched in 60 first-parent commits under `src` and `native`
ending at the original main revision, the replay reads the first version
and then each changed version. It expands each emitted reference and
compares the bytes with the corresponding Git blob.

| 33 files, 158 reads | Original main | First round | Token changes |
| --- | ---: | ---: | ---: |
| Rereads only | 40,631 | 38,466 | 33,815 |
| Including the first read of each file | 231,906 | 229,741 | 225,090 |
| Also request every reference separately | 1,245,796 | 1,242,610 | 1,244,050 |

The reader recognized more short moved blocks and dense code. In the
second round 23 files got shorter, ten tied and none grew. The number of
references rose from 526 to 628. Fetching every reference separately
added 1,440 tokens to that comparison. Ordinary `cat` commands across the
same versions cost 1,235,022 tokens. Reuse helps when the previous text
is still available to the agent.

On the preceding 60 commits, ending at
`2f7503484171b5d09ad4b420b63e2859012410f2`, rereads cost 23,775 and
21,509 tokens in the first and second rounds. Sixteen of 27 files got
shorter and eleven tied. Including the initial reads and every recovery
cost 817,126 and 817,704 tokens.

## Searches and filenames

Each project supplied twelve literal terms, five listing modes and two
numbered search modes. `--files` runs once per project. The other modes
run once per term. The trees are COPS, Click, wheel, python-dotenv,
packaging, fmt and yaml-cpp. We kept the vendored tests in yaml-cpp.
Large source trees contribute more to the totals.

| Output | Calls | Raw ripgrep | First round | Token changes | Shorter / tied / longer in second round |
| --- | ---: | ---: | ---: | ---: | ---: |
| Filenames and counts | 343 | 209,669 | 138,736 | 126,011 | 233 / 110 / 0 |
| Numbered hits and context | 168 | 8,925,516 | 4,860,786 | 4,769,053 | 146 / 22 / 0 |

Shared filename patterns helped most on COPS (24.4%) and Click (16.0%).
wheel saved 1.5%. Numbered results can list several locations for the same
text or give a central hit and its context radius. The updated decoder
also read every stream from the earlier binary. Use matching builds to
pack and unpack new streams.

Per-mode counts, hashes and compiler versions are in
https://github.com/1337isnot1337/cops/blob/main/benchmarks/performance_pair/tokens.json

A separate 194-call COPS comparison includes clipped and erroneous
commands. It overlaps the seven-project set. From original main to the
token changes, 92 calls got shorter, 99 tied and three grew. The increases
were eight tokens for the clipped `-C2` search for `pytest`, six for
`-C2 main` and four for `-C2 error`. The formatter checks which file owns
each window before carrying its name across a boundary.

| COPS mode, twelve terms each | Original main | Token changes |
| --- | ---: | ---: |
| Plain | 331,090 | 331,090 |
| `-n` | 366,763 | 364,604 |
| `-C2` | 975,655 | 974,249 |
| `-n -C2` | 1,035,778 | 1,024,674 |
| `-l` | 7,709 | 5,321 |
| `-c` | 10,459 | 8,071 |
| `-A40` | 2,738,162 | 2,700,550 |
| `-A100` | 3,618,373 | 3,422,438 |

The two long windows accounted for 233,547 of the 253,505 tokens saved
across all 194 calls. Treating that mix as typical would overstate the
gain for short searches.

## Repeated diagnostics

An 80-include GCC fixture produced a different source location before
each copy of the same warning. `g --blocks` went from 3,363 to 1,234 tokens.
A synthetic stream of 500 identical progress lines went from 775 to 73.
Five hundred distinct progress lines cost 2,503 tokens in both builds.
The comparison includes the filter command. Both decoders restored the
input for their own streams and the newer decoder restored the old streams.

## Checked proposals

A local script sent source files from the original main revision as
literal new files. On rejection it used `*** Reuse Edit` only when the
caller offered it. Otherwise it returned the entire corrected proposal.
Both builds rejected the malformed first reply before writing, ran one
check on the second attempt, passed review and wrote the expected bytes.

| Scripted exchange | First round | Token changes |
| --- | ---: | ---: |
| Three files, correct on the first try | 10,717 | 10,717 |
| One file, omitted `*** End File` | 6,113 | 4,254 |
| Three files, omitted every `*** End File` | 31,985 | 21,532 |

In the last row the retry prompt grew by 40 tokens. The second reply fell
from 10,528 to 35. A real agent must inspect the suggested file boundaries
and might decide to resend a section. The experiment gives no estimate of
the current rejection rate.

## Repeat the runs

Use Linux x86-64, Bash, GNU Make, GCC, Git, ripgrep, bubblewrap and a
dedicated Python 3.14 virtual environment with pytest 9.2.0 and tiktoken
0.14.0. The recorded runs used Python 3.14.6, GCC 13.3.0 and ripgrep 14.1.0.
Have the `o200k_base` encoding available. For Click, set `PYTEST8` to a
separate directory containing just pytest 8.4.2. You can prepare it with
`python -m pip install --no-deps --target "$PYTEST8" pytest==8.4.2`.
The test runner mounts the
interpreter, packages, system libraries, reporter code and disposable
project data in the network-isolated sandbox.

Set `REPO` to the full COPS checkout containing these scripts. Use new,
empty absolute directories for `ORIGINAL`, `FIRST`, `AFTER` and `OUT`.
`FIXTURES` holds local Git repositories with the revisions pinned in
`tokens.py`. The runner extracts the specified Git trees without using
changes from the working directories.

| Directory under `FIXTURES` | Repository |
| --- | --- |
| `click` | https://github.com/pallets/click/tree/fd183b2ced1cb5857784fe7fb22f4982f671f098 |
| `packaging` | https://github.com/pypa/packaging/tree/d8e3b31b734926ebbcaff654279f6855a73e052f |
| `wheel` | https://github.com/pypa/wheel/tree/7855525de4093257e7bfb434877265e227356566 |
| `dotenv` | https://github.com/theskumar/python-dotenv/tree/d6c0b9638349a7dd605d60ee555ff60421c1a594 |
| `fmt` | https://github.com/fmtlib/fmt/tree/40626af88bd7df9a5fb80be7b25ac85b122d6c21 |
| `yaml` | https://github.com/jbeder/yaml-cpp/tree/f7320141120f720aecc4c32be25586e7da9eb978 |

```bash
set -euo pipefail
mkdir -p "$ORIGINAL" "$FIRST" "$AFTER" "$OUT"
git -C "$REPO" archive 173882250e64e09a5f49fb645079c5b417040f66 | tar -x -C "$ORIGINAL"
git -C "$REPO" archive baeeb25fb10ba6520ca4e77ca4f59bc24ff40dfb | tar -x -C "$FIRST"
git -C "$REPO" archive c6950f1e1e3e4c148371c5434565fbd603d0a51f | tar -x -C "$AFTER"
for tree in "$ORIGINAL" "$FIRST" "$AFTER"; do
    make -C "$tree" -j1 build/cops-read build/cops-context
done
scripts="$REPO/benchmarks/performance_pair"
python "$scripts/tokens.py" "$FIRST" "$AFTER" --repo "$REPO" --fixtures "$FIXTURES" --rows "$OUT/search.jsonl"
python "$scripts/pytest_replay.py" "$FIRST" "$AFTER" --fixtures "$FIXTURES" --pytest8 "$PYTEST8"
python "$scripts/retry.py" "$FIRST" "$AFTER" --repo "$REPO"
python "$REPO/benchmarks/context_pair.py" --repo "$REPO" --before "$ORIGINAL/build/cops-context" --after "$AFTER/build/cops-context" --rows "$OUT/contexts.jsonl"
```

To repeat the source reads, run the following in the same shell. For the
earlier set of commits, use `2f7503484171b5d09ad4b420b63e2859012410f2`
in the first archive command and assign that string to `workflows.REV`
before the loop.

```bash
PYTHONPATH="$scripts" python - "$REPO" "$ORIGINAL" "$FIRST" "$AFTER" <<'PY'
from pathlib import Path
import sys
import workflows
repo, original, first, after = map(Path, sys.argv[1:])
for path, ids, steps in workflows.history(repo, original):
    for root in (original, first, after):
        row = workflows.reads(root, Path(path).name, steps)
        print(path, root, row['rereads'], row['tokens'], row['with_recovery'])
PY
```
