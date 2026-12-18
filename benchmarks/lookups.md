# Which reads are worth sending before an edit?

In four runs of the same maintenance issue, a 36,138-byte request cost fewer tokens through a tested patch than a 2,616-byte request. The longer one included the functions, their callers, argument handling and examples of the test setup. All four workers could write their patches without another read. The other four made nine tool calls and needed one repair.

Supplying excerpts also made an earlier version of this task **24.1% more expensive**. Both sides still made 36 calls. The model paid for the extra code each time it appeared again in the input.

## Results

Each cell goes from the control to the worker offered COPS or given its results. Total tokens are provider input plus output across all starts, including retries. The next column subtracts cached input. Neither column estimates a bill.

| Comparison | Total tokens | Uncached input + output | Worker tool calls | Passed independent grading |
| --- | ---: | ---: | ---: | ---: |
| Offer shortcuts for six lookups | 115,241 → 116,325 | 26,257 → 19,195 | 8 → 8 | 6/6 → 6/6 |
| Supply results for six lookups | 131,652 → 49,421 | 19,301 → 27,533 | 10 → 0 | 6/6 → 6/6 |
| Edit two modules in place | 641,219 → 796,047 | 68,051 → 69,490 | 36 → 36 | 4/4 → 4/4 |
| Return checked patches | 314,222 → 141,378 | 85,486 → 50,644 | 13 → 5 | 2/4 → 4/4 |
| Repeat checked patches with more complete inputs | 234,907 → 76,509 | 95,843 → 54,621 | 9 → 0 | 4/4 → 4/4 |
| Change atomic file writes in Click | 146,252 → 71,470 | 45,443 → 30,862 | 6 → 1 | 2/2 → 2/2 |

[Lookup counters](results/lookup-trials.json) · [Edit counters](results/maintenance-trials.json) · [Click counters](results/click-handoffs.json)

The last two rows cover six pairs and two issues with hand-picked reads. Together they used **61.2% fewer total tokens** (381,159 → 147,979) and **39.5% fewer excluding cache hits** (141,286 → 85,483). Elapsed time fell from 554 to 485 seconds. These sums count all 17 starts. Choosing the reads took human or agent work outside the timed runs.

The COPS repeat alone saved 67.4% in total and 43.0% excluding cache hits, taking 276 seconds against 307. The [ten-pair comparison across projects](workloads.md#complete-workflow-comparison) happened to give the same rounded total reduction, with different tasks, controls and cache behavior. Keep the results separate.

## What changed?

**Lookups.** We used three [questions](agent_lookup_task.py) with two seeds each. Find the last example of each event in a 12,000-line gzip log, find the first uses of six terms across three modules, or locate matches within four functions. The grader checked the JSON answer against independent scans and Python's syntax tree. It also checked the original files.

The first treatment offered a [short guide](lookup_primer.txt) and the command links. No worker used them. In the second experiment the caller [translated the three known question formats](lookup_packets.py) into eight reads across the six requests. It attached the results of `54`, `54 -t` and `29 -le` before the first model request. These were hand-written recipes. The workers still had their usual tools. None needed another call. Elapsed time fell from 78 to 29 seconds, including 0.26 seconds of preparation. Three prepared requests received no cached input. Uncached input plus output rose **42.7%** despite the lower total.

**Edits.** Each seed repeated the [same two changes](agent_maintenance_task.py) on the public Python sources of v0.14.2. Add a search inside named definitions and a configurable command preview. Include regression tests for each. Neither worker could see the newer implementation. The grader ran the submitted tests on the result, reverted each module separately to check that those tests caught both regressions, then ran the existing and independent tests. Of 24 tests in that last group, two needed history or a parser absent from the fixture.

* In place, both workers ran their own checks. Sending four functions and one module still left the worker looking for dispatch, imports, argument handling and test helpers. Time rose from 294 to 352 seconds.
* For [checked patches](maintenance_proposals.py), both workers saw the same clean checkout read-only. The caller applied the proposal and ran the tests and Git checks, with one repair allowed. The treatment received eight working-tree reads. Both controls that failed the independent checks omitted the empty `references` list. The task said to return no references, which left the representation ambiguous. Both repaired their patches for the visible tests. All six control starts and four treatment starts count.
* For the [repeat](maintenance_coverage.py), we named the empty list in both prompts. We also told both workers which additional helpers mattered and to return the patch directly if they already had enough evidence. The treatment's eight reads now covered the code earlier workers had reopened. The control still had the same read tools as its peer. Both sides passed all checks. These changes make the comparison within each row more useful than the difference between rows.

**Click.** We repeated the checked approach on [Click 8.2.1](agent_click_task.py), a Python library for building command-line tools. The benchmark asks for a new `atomic="if-changed"` file policy, tests and documentation. Both workers knew the relevant files and symbols. The [caller](maintenance_click.py) supplied eight reads to one worker, including the context manager, file writers and a test example. The caller ran pytest on a clean tree and on the patched tree. The independent grader checked the behavior offline, ran the upstream tests and required the new tests to fail on unmodified Click and pass on the change.

All four runs needed a second attempt. Both controls proposed an edit that matched multiple places in the same file. Both workers with reads needed to fix failing tests. In one case the retry included the newly added test file, which fit the repair size limit. Total tokens fell 51.1%, uncached input plus output fell 32.1%, and time fell from 247 to 208 seconds. These two seeds repeat one issue and include a retry aid available only in the treatment.

## Reproduction

Use Linux with Python 3.14, Git, ripgrep, bubblewrap, pytest, the standalone Codex CLI and a locally authenticated profile. These are live model calls. We used Codex CLI 0.179.0 and `gpt-6.3-astra` at medium reasoning effort. The launcher isolated each checkout and ran one worker at a time. The order alternated across pairs. Timing includes task preparation by the read helper, worker calls and caller checks. It excludes fixture construction and final independent grading. Service load and cache hits can change between runs.

Use a full Git checkout at the revision in each result file. The lookup experiments also require `make`. Each result lists the task module, adapter and primer under `benchmarks`. Set `COPS_BENCH_CODEX` to the absolute path of the standalone executable when the command on PATH is a wrapper. For example, to run the last COPS comparison at `3f7ed79` with a fresh private results directory:

```sh
python3 benchmarks/agents.py \
  --tasks-module benchmarks/maintenance_coverage.py \
  --adapter benchmarks/maintenance_coverage.py \
  --treatment-primer-file benchmarks/maintenance_primer.txt \
  --seeds 1828 1829 1830 1831 --order-seed 73 \
  --model gpt-6.3-astra --effort medium --timeout 600 --out ../coverage
```

| Name | Revision | Seeds | Order seed | Timeout per assignment |
| --- | --- | --- | ---: | ---: |
| optional | `78da349` | 1812, 1813 | 41 | 300 s |
| prepared | `eda90b2` | 1812, 1813 | 41 | 300 s |
| edit | `453410e` | 1820–1823 | 73 | 600 s |
| checked | `1bb5af4` | 1824–1827 | 73 | 600 s |
| coverage | `3f7ed79` | 1828–1831 | 73 | 600 s |
| click | `5540990` | 1832, 1833 | 73 | 900 s |

For Click, first run `python3 benchmarks/agent_click_task.py --prepare` to cache the pinned source archive. Use `benchmarks/maintenance_click.py` for both the task module and adapter, with the seeds and timeout above and a fresh results directory.

From the release checkout, run `python3 benchmarks/report_handoffs.py coverage "$(git rev-parse 3f7ed79)" ../coverage`. The exporter checks the task, adapter, runner and primer against the named Git revision and reconciles every attempt with its completed provider turn. It exports only counters and study metadata. Keep raw working copies and transcripts private.
