# Which patch windows had a known validation command?

Four completed three-stage python-dotenv coding sessions used the patch tool. Their 39 patch-only model windows contained 49 patch items. A full-suite command had already passed before 23 windows. Ten windows were immediately followed by validation, and each of those ten included the full suite. Seven of the ten had an earlier passing suite. Only five had a precedent for every exact validation statement in the next window. Seventeen patch-only windows were immediately followed by another patch-only window.

The classifier takes its evidence from earlier requests in the same session. It pairs requests only within the same user turn. A window runs from the previous distinct provider usage update to the next update. A patch-only window contains one or more completed file changes and no other tool items. A following validation window contains only shell items, each starting with a root-suite or whitespace check. The two accepted validators are `pytest -q` (including the `python -m` and `python3 -m` spellings) and `git diff --check`. A pytest pass summary confirms the suite if there is exactly one suite invocation. Whitespace checks require an exit status that proves success of that statement, including a successful final `&&` chain. The four sessions used a single shell working directory. Exact matching includes each statement's spelling and working directory. Prior success establishes availability. It cannot establish what the agent intended to do next.

Two other contemporary plain-shell arms edited files exclusively through shell commands. They contribute zero patch-tool windows. The observational sample is drawn from the source-reader trials, with the frozen offered session, follow-up offered session and final package pair distinguished in the receipt. Each participant completed all three milestones on the same underlying project.

## Cost of checking intermediate edits

Three of the four patch-using arms could be reconstructed using file changes and the sealed preceding milestone. File hashes for application source, tests, test configuration and the fixture wheel agreed at the end of all nine reconstructed stages. The follow-up offered arm included shell edits, so its intermediate states were excluded. Intermediate filesystem states still depend on the recorded patch order within a request.

Each snapshot ran the full local suite once with CPython 3.14, the v0.7.0 compact reporter, and the prepared python-dotenv fixture in an isolated offline directory. The measurements include process and sandbox startup. Runtime and token counts cover the test invocation's complete stdout and stderr, including a log pointer when one was emitted. The command and any subsequent model requests are outside these counts.

| Check placement in three reconstructed sessions | Runs | Passed | Failed | Elapsed seconds | Returned o200k tokens |
| --- | ---: | ---: | ---: | ---: | ---: |
| Every individual patch item | 48 | 45 | 3 | 89.688 | 1,754 |
| Once at the end of each patch-bearing window | 41 | 38 | 3 | 76.346 | 1,599 |
| End of each patch-only window | 29 | 28 | 1 | 53.495 | 814 |
| Patch-only with an earlier passing suite | 16 | 15 | 1 | 30.409 | 530 |
| Patch-only without an earlier passing suite | 13 | 13 | 0 | 23.086 | 284 |
| Patch-only immediately followed by validation | 8 | 7 | 1 | 17.238 | 360 |
| Patch-only immediately followed by another patch-only window | 14 | 14 | 0 | 23.607 | 302 |

Checking every patch item added 40 checks, 72.450 serial seconds and 1,394 returned tokens over checking the eight observed validation boundaries. Rows overlap. The replay uses a full-suite check at each included boundary and measures no changes in model behavior. A user-declared check may also be available before the first historical passing result.

## Reproduction

Install `tree-sitter` and `tree-sitter-bash`, then pass one completed app-server session directory per argument. Each directory must contain its original `row.json` and `events.jsonl`.

```sh
python benchmarks/patch_check_selection.py SESSION_DIRECTORY...
```

The script only reads records and emits counters. The public receipt includes per-arm counters and per-snapshot exit code, elapsed microseconds and tokens. The measured rows can be totaled without the source sessions. For example, the following emits the number of snapshots, total elapsed seconds and returned tokens at observed validation boundaries. Rebuilding the original intermediate source trees requires the protected session records.

```sh
jq '[.snapshots[] | select(.[4] == 1 and .[5] == 1 and .[7] == 1)] |
    [length, ((map(.[10]) | add) / 1000000), (map(.[11]) | add)]' \
    benchmarks/results/patch-check-selection.json
```
