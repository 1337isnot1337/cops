# Measuring the cost of a complete edit

[Results and limitations](workloads.md#complete-workflow-comparison) · [All 36 runs](results/long-workflows.csv) · [Ten-pair verification](results/verification-gate.json)

The [schedule](long-workflows.json) fixes 18 pairs before any of these
workers start. The earlier [development trials](workloads.md) informed the
design. They used different instructions and are reported separately.
These are repeated measurements on known tasks, so they can show how well
the tools work here. They cannot predict a typical repository's savings.

## What counts as success?

Sum the provider's input tokens, including cached input, and output tokens
for **every** attempt in each group. Count all tool use, prepared source,
final patches and repairs. A worker receives at most two attempts. A
rejected patch consumes one attempt even if no test ran. There is no cost
cutoff and no replacement of a failed pair. Report cache, other input,
output, elapsed time and correctness separately.

The primary comparison is the ratio of the pooled totals. COPS must use
at most 60% of the shell group's tokens, with complete receipts, clean
exits and independent passes on both sides of every pair. A missing
receipt, incomplete study or incorrect patch prevents a pass. We will
also report each study's result, including the automatic selection study
where the caller supplies no list of paths. The pooled result weights
costly tasks more heavily. Billing can weight cached tokens differently.

## Which work differs?

The same version of Astra at high reasoning effort works in isolated
copies of each project. Both groups receive the same issue, path hints
if any, advice to batch their work, caller-run tests and Git checks.
Neither receives results from independent grading. The second pair in
each project reverses the order of the two groups.

* **Shell** uses ordinary tools to discover the source and edit in place.
* **COPS** prepares indexed source before the first request. The worker
  can read more and returns one complete text patch. The caller validates
  and applies it, then runs the same checks as for shell.

The comparison changes how the worker receives context **and** how it
edits. The [matched patch protocol](proposed.py) gives both sides a patch
interface in a separate experiment.

| Study | Pairs | Projects and inputs |
| --- | ---: | --- |
| `deployed` | 6 | [Three milestones together](deployed.py) on wheel, packaging and python-dotenv. Explicit path hints, selected files in full. |
| `click` | 2 | [Atomic output in Click](agent_click_task.py). Explicit hints, a guide and [11 definitions](selected_context.py). |
| `auto` | 8 | The same four projects with [automatic source selection](related.py) and no supplied path list. |
| `count` | 2 | [Directory totals in C and Python](directory_totals/README.md). Identical hints and a selection by name and line range. No later COPS install in either worker's view. |

Each plan digest covers the ordered arms, initial prompt sizes and SHA-256
hashes, starting Git trees and fingerprints of the local runner and
runtime. The plans are enrollment records. Preparation times in them
depend on the machine. Use the linked preview scripts to inspect the
prompts without starting an agent.

```sh
python benchmarks/efficiency_gate.py "$trials" --plan benchmarks/long-workflows.json
```

Use a directory containing each study's original `plan.json` and task
subdirectories in the [paired format](workloads.md#audit-a-run). The
gate checks the schedule, usage and independent grade markers. Verifying
what the tests actually cover still requires the independent checks.

## Separate follow-up on smaller prompts

Before starting `auto`, we fixed eight additional COPS runs using
[422e313](https://github.com/1337isnot1337/cops/tree/422e3131ffa3bb7c7114600e4e2bc829cd3e91ce).
The plan SHA-256 is `8a1cc764894574c3532c413bc55d62a5d099412f2672e9abd40af134feaa48ac`.
Each task uses the same original Git tree, issue without path hints,
model, tests, grading and two-attempt limit as its `auto` counterpart.
This version changes both the [source selection](workloads.md#trimming-the-largest-remaining-files)
and the [patch format](workloads.md#output-cost-of-the-patch-itself).

Compare all eight later runs with the eight earlier COPS runs. Report
gross tokens, input excluding cache plus output, tool calls, repairs,
time and correctness. Later timing and cache availability can differ.
The original shell runs provide context and are counted only once.
These eight extra workers do not affect the primary 18-pair result.
See the [project totals](workloads.md#smaller-prompts-on-the-same-eight-tasks) and [run data](results/smaller-prompts.csv).

## Fixture correction and separate verification

After the first six pairs, the first Click shell worker hit a test harness error.
The caller mounted the source, tests and configuration, leaving out the
unchanged `docs/conf.py` file that `test_expand_args` expects to find.
The same assertion failed on pristine Click. Providing that single file
read-only during upstream tests changed 309 passes and one failure to
310 passes. The independent grader already used the complete fixture.
It accepted the submitted code. The unchanged submission also passed
the corrected caller checks, including its 24 new tests and Git review.

The first shell run still exited 1. **The original 18-pair gate cannot
pass.** Keep the original result and both receipts (229,761 and 123,184
tokens), even though the missing file prompted the retry. Its elapsed
time includes about 19 seconds waiting for the paused launcher. No worker
is replaced. The remaining assignments use the corrected caller.

Before starting any `auto` or `count` worker, we fixed a [separate
ten-pair comparison](verification-workflows.json) covering both of
those complete groups. It uses the same 40% threshold, grades and
two-attempt limit. Those pairs also contribute to the original totals.
Do not add the groups together. The earlier six pairs and both Click
pairs with path hints are outside this second comparison.

The correction changes only the Click test wrapper digest in the plans.
All prompts, starting trees, task order, model settings, grading and
tests are unchanged. The directory-count plan is unchanged.

| Plan for remaining starts | SHA-256 |
| --- | --- |
| Click with hints | `2e9914dfaa4cdcda39e8cd5af1d0abf809e68548ac84bbcb4e642b693ea5bd75` |
| Automatic selection | `4f694ef95698f733c3c8c842887115473553536343e0cf5e3d5d4617c7a6941e` |
| Smaller prompts | `a3d5c7f24c3c07fb7201d21d2d33a4d6bddccea12d9f46bf7fc990f04d2ba167` |

To catch this kind of error, the [checked task helper](../docs/checked-tasks.md#check-the-environment-before-spending-tokens)
now offers `--precheck`. In a separate replay on pristine Click, the
upstream suite stopped the helper before an agent could start (1.48 s).
With the fixture available, the same check reached a local stand-in for
the agent (1.57 s). Neither replay used a model. No study receipts were
adjusted.

For the second comparison, use the corrected enrollment as `auto/plan.json`
and the original `count/plan.json`. Run `python benchmarks/efficiency_gate.py "$trials" --plan benchmarks/verification-workflows.json`.

## Replaying a failed test

The second COPS directory-count run needed a 65,865-token repair.
Its new test changed `PATH` so the native command could no longer
find Python. For a separate comparison we restored the exact proposed
changes from the failed check in four copies of the same Git tree.

Each worker gets the same task, patch instructions and failure output.
The control gets 4,944 bytes. The other prompt also includes the test
file from the applied patch, for 11,574 bytes. Both use the
[same helper](https://github.com/1337isnot1337/cops/tree/7f7cff15a846f8122e201127351ae4484e609a17/tools)
and a read-only Astra worker with high reasoning effort. The first
pair starts without the file. The second pair reverses the order.

Charge every repair once, with one attempt per worker. Run Git review
and the original [independent checks](directory_totals/README.md#independent-grade).
Elapsed time here includes grading. Exclude the initial proposal and
the first failed check from both sides. These four runs measure one
failure and do not change either long-workflow total. The plan SHA-256
is `2535450259605ff612c5ac0a813f8de26bbfede38c1ae9b5a8eb5c0b7dcdb2a4`.

### A narrower repair request

After the first attached-file worker reread much of the implementation,
we scheduled two more workers on the same failure. They receive the
same 11,574 bytes plus one instruction before the diagnostics.

> A current file from the applied patch follows the diagnostics. Fix the reported failure without weakening the tests. If the evidence is sufficient, return only that fix without further reads.

Keep both results. Compare them with the two earlier attached-file
runs and the two original controls. Use the same grading, model,
effort, time accounting and one-attempt limit. The extra runs come
later and were prompted by a regression on a single case. The plan
SHA-256 is `1f2cb9a4e2468c88a438344c7aeddea86467aa071e157fea38b5f929f2d2f059`.
See [all six repairs](workloads.md#repairing-one-failed-test).

## Repeating Click after removing blank lines

Both the original automatic selector and the smaller prompt produced
one rejected Click patch. Each worker treated an empty line between
files in the prompt as a line from the guide. We chose this issue for
two more runs because it failed twice.

Use [dd4487e](https://github.com/1337isnot1337/cops/tree/dd4487e3db37f789295fe0fc896ed049b0959466)
with the same Click checkout, task, caller checks, grader and two-attempt
limit as the smaller-prompt runs. The next file header now starts
immediately after the guide. The newer selector also joins adjacent
definitions and the helper can reuse named edits on a retry.

Compare both runs with the two previous smaller prompts. Report every
attempt, including rejected patches. This is a repeat on a known failure.
It contributes no additional pairs to either comparison against shell.
The plan SHA-256 is `79fe36ccb572dcec70ba8a16f169189588d8d3107b1828e8a5a1aaecad812ea8`.
The [results](workloads.md#did-the-corrected-prompt-avoid-the-retry) include both runs and the earlier retry.

## What does the effort setting cost?

For a separate comparison, repeat all eight smaller prompts with the
same version of COPS, Astra model, clean Git trees, order, checks and
two-attempt limit. Verify that each initial prompt is byte-for-byte
identical. Remove the explicit high reasoning effort setting from
the new workers. They still ignore the user configuration. The local
model catalog listed low as the default when we prepared the runs.

Compare the new workers with the eight earlier COPS runs at high
effort. Include every launch and failed attempt. Report correctness,
tokens with and without cache hits, output including its reasoning
component, tool calls, retries and time. A failed check or missing
receipt rules out recommending a change on this evidence. This
measures a model setting and does not affect either comparison with
shell. The plan SHA-256 is `d0afbf1bc755b284b6d26798fb25920a5ab49314368fc195b6eceaf1e096a709`.
The [comparison](workloads.md#the-same-prompts-at-default-reasoning-effort) includes
the high-effort retry and the [eight later runs](results/default-effort.csv).
