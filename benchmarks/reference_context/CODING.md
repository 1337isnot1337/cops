# Fewer tool calls on four maintenance tasks

We gave 100 fresh Codex agents one five-part programming assignment each.
Half of the runs tested whether supplying source excerpts helps. The other
half tested three sentences about batching work. Both changes reduced token
use in these runs. Later tests found problems the original checks missed.

| 25 pairs per comparison | Task alone | With excerpts | New runs with excerpts | Same excerpts and batching |
| --- | ---: | ---: | ---: | ---: |
| Total tokens | 15,073,533 | 13,894,832 | 14,246,542 | 11,601,186 |
| Input excluding cache hits + output | 1,238,026 | 1,180,903 | 1,116,744 | 1,026,671 |
| Input including cache hits | 14,793,715 | 13,634,066 | 13,983,484 | 11,346,462 |
| Cached input | 13,835,507 | 12,713,929 | 13,129,798 | 10,574,515 |
| Output including reasoning | 279,818 | 260,766 | 263,058 | 254,724 |
| Tool calls | 386 | 361 | 381 | 312 |
| Provider usage updates | 411 | 386 | 406 | 337 |
| Sum of run times in seconds | 6,456.005 | 5,980.519 | 6,074.733 | 5,570.149 |
| Passed the existing acceptance tests | 25 | 25 | 25 | 25 |
| Passed the upstream suite selected for the task | 23 | 21 | 23 | 25 |
| Passed the tests the agent wrote | 24 | 24 | 25 | 25 |
| Passed all three suites | 22 | 20 | 23 | 25 |
| Passed every later review case for the project | 5 | 3 | 4 | 1 |

**Source excerpts.** Before the first edit, the agent got the output of
one to three `29 -sC2` lookups. The commands show signatures and up to two
lines on each side of references. For example, the Click packet covered
registration, lookup, listing, resolution and help for command groups.
Total tokens fell **7.8%** across the 25 pairs, or **4.6%** excluding
cache hits. Sixteen pairs used fewer tokens by each measure.

**Batching.** Both sides got the same excerpts. We prepended this text to
one task file in each pair.

> Batch independent reads into one tool call. Group related edits into one patch per step. Review the diff together and avoid rereading unchanged text.

Total tokens fell **18.6%** across these 25 pairs, or **8.1%** excluding
cache hits. The instruction saved 69 tool calls. Twenty-two pairs used fewer
total tokens and 17 used fewer excluding cache hits. The median paired
reductions were 17.7% and 8.7%. The largest difference in tool calls came
from python-dotenv, which fell from 110 calls to 80. Click fell from 90 to 89.

These are separate comparisons. The middle columns come from different
agents. Adding the percentages would mix the two experiments. The
`52 --prompt` templates use the batching language alongside other guidance.
The previous templates already encouraged grouping work. These runs do
not measure the difference between those templates or the price of a task.

## Where results differed

Each entry gives the change in total tokens followed by the change after
subtracting cached input. Negative numbers mean the second group used less.

| Project | Pairs in each trial | Excerpts | Batching |
| --- | ---: | ---: | ---: |
| python-dotenv | 7 | −5.3% / −6.3% | −29.6% / −5.7% |
| Click | 6 | −9.9% / +0.1% | −2.2% / −1.4% |
| Packaging | 6 | −12.5% / −18.1% | −16.6% / −9.3% |
| wheel | 6 | −4.5% / +6.1% | −23.8% / −14.8% |

Both agents in a pair used the same profile. The first profile accounted
for nearly all the overall reduction from excerpts (14.4% fewer total
tokens on that profile, 0.7% fewer on the other). Batching saved 14.4%
and 23.6% respectively. The sample covers four distinct tasks, each
repeated several times. Profile, task mix, cache state and concurrent
load can affect the results.

## What the tests caught

We ran the independent checker, the upstream tests and the agent's new
tests separately against the same submitted source in isolated, offline
Linux environments. The upstream selection for wheel covered its metadata
and WheelFile tests. The other three projects used their tests directories.
Skipped and expected failing tests retain their original status.

All eight upstream failures were in Click's pager test. In a separate
control for the first trial, we ran that test once on untouched Click and
once on each submission for all 12 Click runs. Both groups failed 4 of 12
times. We kept the original results. Two wheel authors in the first trial
used the wrong inventory entries to calculate expected sizes and ordering
in their own summary tests. Those failures also count.

**The original acceptance tests missed edge cases.** After submission,
one reviewer per pair could see both implementations and the checker.
We asked reviewers to stay blind to the task variant and write one
additional test each. We ran all the resulting cases against every
submission for the corresponding project, 1,256 test executions in all.
Only 13 of the 100 submissions passed every extra case for their project.
The batching group passed all of them once, compared with four times
without that instruction.

Some tests exercise the same behavior and some depend on interpretation.
For example, three ask whether a decimal converter should accept fullwidth
digits. The extra tests were chosen after seeing the implementations.
They identify gaps worth checking before using a patch. Their pass rates
cannot establish how often batching causes errors.

Each record's `review_misses` lists the IDs of failed extra cases. The prefix
`s` or `w` identifies the source or workflow trial that supplied the test.
The number is the reviewer's pair. Each submission ran the same 12 cases
for its project, or 14 for python-dotenv.

| Project | Cases with at least one failure | Behavior checked |
| --- | --- | --- |
| Click | w01 | Reject aliases that collide with a slash option |
| Click | w17, w25 | Inspect a deprecated alias without an invocation warning |
| python-dotenv | s13 | Keep error JSON readable when an unrelated line triggers a parse warning |
| python-dotenv | w19, w23, w24 | Parse fullwidth decimal digits |
| Packaging | s03, s08, w08, w18 | Reject malformed build, version or tag text |
| Packaging | s21, s22, w03, w06, w20 | Classify a macOS sidecar as invalid before matching the project name |
| Packaging | s23 | Report an invalid requirement marker without a traceback |
| wheel | s04, s14, s24, w07, w12 | Reject an alternate spelling of a disallowed RECORD digest algorithm |

## Recompute the results

We used GPT-6.3 Astra with xhigh reasoning on two Codex profiles.
Odd pairs used one profile and even pairs the other. Each trial shuffled
the projects and randomized the order within each pair. All 50 assignments
in each trial overlapped. A fresh agent could still receive cache hits.

We used the first four Python tasks and pinned revisions listed here.

https://github.com/1337isnot1337/cops/tree/main/benchmarks/maintenance

Each agent read its task and the same work instructions, wrote tests first,
implemented all five requests together and reviewed its edits. Agents had
a private source copy. They could use local read and edit tools. Git,
network access and running tests were disabled for the workers. The grader
ran tests afterward, without giving the workers feedback. This measures
one submission per agent. It leaves out preparation, review agents, grading
and any later repairs. No runs were discarded or retried.

The receipts contain the task file hash, numeric usage updates, tool count,
duration and test outcomes. For each update the four numbers are input,
cached input, output and reasoning output. The second and fourth are included
in the first and third. We checked increments against cumulative counters,
matched the last total to the thread counter and verified each submission
against the file digest used by all three graders. Totals include the agent's
instructions, source reads, edits, coordination and final answer. There was
one advancing usage update per tool call plus one per assignment.

Run the following from a COPS checkout. The first command checks all
assignments and recomputes the results without a model or network.
The second also regenerates the 12 distinct task files. It needs the
four pinned source trees under `study` as described in the lookup report.

https://github.com/1337isnot1337/cops/tree/main/benchmarks/reference_context

```sh
python3 benchmarks/reference_context/coding.py
python3 benchmarks/reference_context/coding.py --prompts
```

The public records support recomputing the tables. They omit account
identifiers, session transcripts and agent workspaces. The commands above
do not rerun the agents or independently regrade their submissions.
