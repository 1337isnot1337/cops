# 80.7% fewer total tokens in 10 Claude Code patch pairs

Claude Code used 4,107,346 fewer tokens when it received source excerpts and returned a patch for cops to apply. The median saving was **80.8%**. Excluding cache reads, token use rose 4.4%. Claude Code’s cost estimate rose 9.6%.

Before the runs, we set two requirements. We wanted at least 40% fewer total tokens and all 20 submissions to pass. **The comparison missed the second condition.** The cops workflow passed 7 of 10 tasks and the shell workflow passed 4. Both passed in 3 pairs. The totals include failures and retries.

| Across 10 pairs | Shell | cops |
| --- | ---: | ---: |
| Submissions that passed every check | 4 | 7 |
| Attempts including retries | 17 | 18 |
| Tool requests including denials | 193 | 8 |
| Permission denials | 42 | 0 |
| Plain input tokens | 356 | 50 |
| Cache reads | 4,510,439 | 377,271 |
| One-hour cache writes | 410,565 | 324,590 |
| Output tokens | 169,767 | 281,870 |
| Thinking tokens within output | 33,764 | 154,504 |
| Total tokens | 5,091,127 | 983,781 |
| Tokens excluding cache reads | 580,688 | 606,510 |
| CLI estimate | $3.7917 | $4.1549 |
| Elapsed minutes | 27.5 | 31.4 |

In the 3 pairs where both passed, the shell workers used 1,003,961 tokens and the patch workers used 168,100. Excluding cache reads, they used 135,755 and 135,328 respectively. The CLI estimates were $0.9190 and $0.9133. Only one of those three pairs cost less with cops. This subset excludes every pair with a failed submission.

## What changed the cost?

The patch workers read 4,133,168 fewer tokens from cache. They generated 112,103 more output tokens, while the thinking count grew by 120,740. The cost estimate was lower with cops in 4 of 10 pairs. Excluding cache reads, 4 of 10 pairs used fewer tokens with cops.

We reproduced every CLI estimate using $2 per million plain input tokens, $0.10 per million cache reads, $4 per million one-hour writes and $10 per million output tokens. These rates describe the recorded estimates. They do not measure a subscription bill.

| Project | Shell tokens | cops tokens | Change | Excluding cache reads | CLI estimate |
| --- | ---: | ---: | ---: | ---: | ---: |
| Click | 744,716 | 256,672 | −65.5% | +24.1% | +35.9% |
| COPS search | 2,334,585 | 351,623 | −84.9% | +3.6% | +7.5% |
| python-dotenv | 881,145 | 173,896 | −80.3% | +31.7% | +30.7% |
| Packaging | 348,139 | 97,117 | −72.1% | +12.7% | +12.7% |
| wheel | 782,542 | 104,473 | −86.6% | −38.4% | −31.9% |
| Total | 5,091,127 | 983,781 | −80.7% | +4.4% | +9.6% |

Each project had two pairs. Leaving out any one pair gives total token savings between 78.3% and 82.2%. With only two runs of each setup per project, the order split below cannot isolate an order effect.

| Ran first | Shell tokens | cops tokens | Change | Excluding cache reads | CLI estimate |
| --- | ---: | ---: | ---: | ---: | ---: |
| cops | 2,822,843 | 603,407 | −78.6% | +13.0% | +18.3% |
| shell | 2,268,284 | 380,374 | −83.2% | −3.9% | +0.9% |

## All 10 pairs

The attempts column lists shell first and cops second. A pass requires the caller’s checks, the independent tests and the documentation check.

| Project | Round | Ran first | Shell | cops | Attempts | Shell tokens | cops tokens | Shell estimate | cops estimate |
| --- | ---: | --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| wheel | 1 | shell | Pass | Pass | 2 / 1 | 403,623 | 32,562 | $0.4082 | $0.2086 |
| Packaging | 1 | cops | Pass | Fail | 2 / 2 | 237,770 | 45,630 | $0.2286 | $0.2024 |
| python-dotenv | 1 | shell | Fail | Pass | 2 / 2 | 391,176 | 89,845 | $0.4150 | $0.5339 |
| Click | 1 | cops | Fail | Pass | 2 / 2 | 393,283 | 148,659 | $0.3192 | $0.5328 |
| Click | 2 | shell | Fail | Pass | 1 / 1 | 351,433 | 108,013 | $0.3603 | $0.3907 |
| python-dotenv | 2 | cops | Pass | Pass | 1 / 2 | 489,969 | 84,051 | $0.3633 | $0.4833 |
| Packaging | 2 | shell | Pass | Pass | 1 / 2 | 110,369 | 51,487 | $0.1475 | $0.2214 |
| wheel | 2 | cops | Fail | Pass | 2 / 2 | 378,919 | 71,911 | $0.3899 | $0.3350 |
| COPS search | 1 | shell | Fail | Fail | 2 / 2 | 1,011,683 | 98,467 | $0.5706 | $0.5642 |
| COPS search | 2 | cops | Fail | Fail | 2 / 2 | 1,322,902 | 253,156 | $0.5890 | $0.6825 |

## Which submissions missed a check?

* **Packaging, first round.** The cops submission passed the 27 independent cases. One test the worker wrote expected an extra `os_name` field and failed.
* **python-dotenv, first round.** The shell submission failed 12 of its new tests and 15 of the 72 independent cases.
* **Click, both rounds.** Both shell submissions passed their new tests and all 11 independent cases. Each upstream run recorded 739 passes, 21 skips and one expected failure. Against the original implementation, their new tests found 10 and 17 failures respectively. Each run also reported a teardown error from an unclosed stream. We required at least one failure and no errors.
* **wheel, second round.** The shell run left 44 generated build and package metadata files under the test fixtures. The file check stopped grading. In a separate checkout with the same source, documentation and new tests but no build products, all 20 upstream tests, 12 new tests and 15 independent cases passed.
* **COPS search, first round.** The shell submission failed three of its four new tests. Both its C and Python implementations transferred too much data in one independent case. The first cops reply included text before the patch. The retry listed edits out of order. The version used here rejected both before running any tests.
* **COPS search, second round.** The shell submission passed the caller’s checks but missed the same transfer limit in C and Python. The cops submission failed one of 42 upstream tests for file limits and binary notices, and missed five of 17 independent cases in each implementation.

## What the retries cost

The caller rejected 9 of 18 patch proposals before running tests, including 8 of 10 first attempts. Four lacked a required `*** End File` marker, three included text outside the patch and two listed edits out of order. We counted every rejected attempt.

We replayed the three replies with extra prose using [the new retry option](https://github.com/1337isnot1337/cops/pull/132). Naming all 12 edits took 553 bytes, compared with 31,631 bytes to send the patch blocks again. We wrote those follow-ups ourselves. The figures measure reply size alone.

The first Click patch listed edits in reverse order. With [support for independent edits in either order](https://github.com/1337isnot1337/cops/pull/122), that original proposal passed 310 focused upstream tests, 25 new tests, the full suite (739 passes, 21 skips and one expected failure) and 11 independent cases. The original retry remains in the totals.

With the same fix, the first-round COPS search retry applied and passed the 42 upstream tests. It still failed four of six new tests and two of 17 independent cases in each implementation. The two independent cases measured how much data each implementation transferred. We kept all replays out of the scores.

## What each agent did

We used Claude Code 2.1.353 with `claude-sonnet-5-5` at low effort on Linux. The tasks follow [the ten Codex verification pairs](../workloads.md#complete-workflow-comparison). Each project ran twice, with the starting setup reversed in round two.

| Checkout | Task | Independent checks |
| --- | --- | --- |
| wheel 0.45.1 | Preview unpack, pack and tag changes | [15 cases](../wheel_tuple/oracle.py) |
| Packaging 24.2 | Report which targets match each requirement | [27 cases](../packaging_ordinary/) |
| [python-dotenv 1.0.1](https://github.com/theskumar/python-dotenv/tree/d6c0b9638349a7dd605d60ee555ff60421c1a594) | Rename keys while preserving other text, then check a manifest | [72 cases](../dotenv_lifecycle/) |
| Click 8.2.1 | Replace files only when the bytes change | [11 cases](../click_checks.py) and the full upstream suite |
| [COPS search](https://github.com/1337isnot1337/cops/tree/c7257a2a1f12c52906614543d7f112c5605efb40) | Speed up directory match counts in C and Python | [17 cases per implementation](../directory_totals/oracle.py) |

The **shell** worker found the relevant code and edited its checkout. The **cops** worker received indexed excerpts and returned a patch from a read-only checkout. Both could request Bash, Read, Grep and Glob. The shell worker could also request Edit and Write. We disabled hooks and automatic memory and connected no MCP servers.

[The caller](https://github.com/1337isnot1337/cops/blob/3fbe74e94d04e256955fb32cd66b4bc5020fd230/tools/checked_task.py) ran the focused upstream tests, new tests and Git review. We used [automatic selection](../related.py) on the four Python packages and [explicit excerpts](../count_workflow.py) on COPS itself. Each attempt started a fresh client. A rejected proposal could use the second attempt to fix the patch. A shell attempt that left a clean tree stopped the workflow. The comparison includes those differences in permissions, editing and retries.

The documentation check looked for text markers in changed files. It did not run the examples. For Click and COPS submissions that passed the file checks, we ran the new tests against the original implementation too. The Click check required a failing test and no reported errors. The directory-count check required an assertion failure. Elapsed time includes the caller's checks and excludes the independent grading.

## Replay the comparison

In the first COPS search pair, Claude Code rejected a shell worker’s lowercase `bash` request with a tool name error. The audit initially stopped on that spelling. We matched the request to the error and kept it as one `other` request, separate from permission denials. Neither the work nor the scoring changed.

The [check records](replay/checks.jsonl) follow execution order. A false check field can mean that the file check stopped grading before that test could run. Each replay file covers one submission, including any rejected attempt or repair. We kept usage counts, tool types and permission denials. We replaced identifiers and removed prompts, replies, arguments and working files. These records reproduce the arithmetic. They do not run a model or grade a patch.

From the repository root in Bash, put the projects in the same order on both sides.

```sh
export LC_ALL=C
d=benchmarks/claude-patches/replay
python3 -BS cops.py 56 -dp --usd "$d"/*-shell.jsonl :: "$d"/*-cops.jsonl
python3 -BS cops.py 556 -dp -m40 "$d"/*-shell.jsonl :: "$d"/*-cops.jsonl
```

The second command checks the token threshold alone. The full rule also requires complete records and all 20 submissions to pass.
