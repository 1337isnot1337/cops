# When two lines around a reference save a second lookup

In 12 paired Codex lookups, adding two lines on either side of each reference
cut follow-up tool calls from 10 to 3. It also cut total tokens by 31.9%.
**Excluding cache hits, token use rose 1.0%.** All 24 answers matched the
answer key. The six questions test a specific decision about reading callers.

| GPT-6.3 Astra, xhigh | `29 -s` | `29 -sC2` |
| --- | ---: | ---: |
| Correct answers | 12/12 | 12/12 |
| Distinct provider usage updates | 22 | 15 |
| Tool calls for more source | 10 | 3 |
| Input including cache hits | 447,205 | 304,959 |
| Cached input | 364,708 | 220,802 |
| Uncached input | 82,497 | 84,157 |
| Output including reasoning | 1,380 | 598 |
| Total | 448,585 | 305,557 |
| Uncached input + output | 83,877 | 84,755 |
| Sum of task durations | 102.970 s | 60.097 s |

Eight pairs used fewer total tokens with context. Seven used fewer excluding
cache hits. The first requests together used 770 more input tokens with
context and had 3,840 fewer cache hits. If each pair had identical first-request
cache hits, the difference excluding hits would move from 878 more tokens to
2,962 fewer. That calculation changes only the first cache count. A single
pair had an even larger imbalance. On question 6, profile 1 reported 10,368
first-request cache hits with the signature alone and zero with context.
We measured no prices or charges. Provider load and profile differences
can affect timing.

We also tried source excerpts and batching on 100 coding assignments.
Those runs include implementation and test writing. They had separate
grading, including follow-up checks that exposed gaps in both groups.

https://github.com/1337isnot1337/cops/blob/main/benchmarks/reference_context/CODING.md

## Which lookups benefited

Each row combines both profiles. In each pair of columns the first number
uses the signature and reference lines alone.

| Question | Total | With context | Excluding hits | With context excluding hits | Extra tool calls |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1. python-dotenv interpolation branch | 81,753 | 40,470 | 16,178 | 8,726 | 2 → 0 |
| 2. wheel metadata split and yield | 82,295 | 40,578 | 16,706 | 15,362 | 2 → 0 |
| 3. packaging marker operands | 101,747 | 40,504 | 16,488 | 8,760 | 3 → 0 |
| 4. Click callback ordering | 60,594 | 40,685 | 9,707 | 15,469 | 1 → 0 |
| 5. wheel archive timestamps | 40,488 | 40,688 | 8,744 | 8,944 | 0 → 0 |
| 6. Click argument handling | 81,708 | 102,632 | 16,054 | 27,494 | 2 → 3 |

Use `29 -sC2` when you need to see an adjacent branch, argument preparation
or the next statement. For question 5 both call expressions were already
on the hit lines. For question 6 the call starts on line 315 and the two
assignments are on lines 322 and 323. A wider window or a direct read of
the caller would have shown them. Those alternatives were outside the trial.

## How to check the figures

We fixed the questions, answer key and order before collecting answers.
For each question we generated a task with `55 -p 29 -s SYMBOL FILE` or
`55 -p 29 -sC2 SYMBOL FILE`. Each fresh agent got the resulting prompt,
read access to the same source and the same task instructions. The two
profiles received identical task text for each option, but their surrounding
context differed by roughly 2,100 input tokens on the first request. We
paired runs within each profile, holding model and reasoning effort fixed.
We shuffled three pairs in each order
with seed 59 and reversed the order for the other profile. The repetitions
give six distinct questions. A fresh agent can still get provider cache hits.

The comparison starts when the agent receives the prepared prompt. It includes
the full agent instructions, local tool interactions, reasoning and final
answer. It excludes the parent that launched the jobs, the local process that
prepared each prompt and the surrounding development work. No assigned runs
were dropped or retried. We compared each answer with the fixed key, ignoring
only whitespace around `|` and at the ends. We checked that each tool call
used a source-reading command on the study tree. One tool call can read
several ranges. Each agent had one advancing usage update plus one per
tool call. We did not independently count network requests.

Each line of `receipts.jsonl` is one assignment. The `usage` arrays hold
input, cached input, output and reasoning output per provider update. The
second and fourth counts are subsets of the preceding counts. We skipped
duplicate cumulative snapshots, checked each increment against the reported
last usage and matched the final total to the thread counter. Every final
answer had a subsequent usage update. The public data includes the answers
and prompt hashes. It omits private session logs and account identifiers.

Run `python3 benchmarks/reference_context/report.py` from the COPS checkout
to check the assignment order and prompt hash agreement, score the answers
and recompute the tables. To regenerate the prompts, put the four pinned
source trees under `study` in the working directory and add `--prompts`.
The script hashes the task text without trailing whitespace. It makes no
model or network calls.

| Directory under `study` | Source revision |
| --- | --- |
| `dotenv` | https://github.com/theskumar/python-dotenv/tree/d6c0b9638349a7dd605d60ee555ff60421c1a594 |
| `wheel` | https://github.com/pypa/wheel/tree/7855525de4093257e7bfb434877265e227356566 |
| `packaging` | https://github.com/pypa/packaging/tree/d8e3b31b734926ebbcaff654279f6855a73e052f |
| `click` | https://github.com/pallets/click/tree/fd183b2ced1cb5857784fe7fb22f4982f671f098 |
