# What changes the cost of a coding task?

A short command can still add a model request. A request can include the task, earlier messages and previous tool output again. The measurements below count that repeated input every time the provider reported it. Each row pools **all attempts** in one experiment before computing the change. Negative values mean fewer tokens with cops.

## Live comparisons

Across [24 sessions on six Python and C++ projects](maintenance/README.md#results), Codex used **1.57% fewer tokens overall** and **5.83% fewer excluding cache hits** with cops. Each session covered five requests in the same checkout. Token use fell in six of the 12 pairs. With cache hits priced at 2.5% of plain input and output at five times plain input, the weighted total fell 4.88%.

In [six Claude Code sessions on NetworkX](claude-networkx/README.md), compact pytest alone cut total tokens by 16.2% and the CLI’s cost estimate by 4.1%. Adding a short introduction to three local commands gave 19.3% fewer tokens and a 16.3% lower estimate than stock. Only one of those two sessions used the commands.

A [separate test of prepared reads](lookups.md) compares the same task with and without selected source. It includes the in-place edits that cost 24.1% more and the checked patches that took fewer calls.

The [complete workflow comparison](#complete-workflow-comparison) measured 67.4% fewer tokens across ten pairs. Most of the difference came from sending the same context fewer times. The earlier trials below show how the result changed as we moved work out of the conversation. The [study design](#study-design) accounts for interrupted starts.

| Trial | Shell tokens | Cops tokens | Change | Completed exec calls, shell → cops | Correct attempts |
| --- | ---: | ---: | ---: | ---: | ---: |
| [Six different development tasks](results/astra-pairs.json) | 3,790,329 | 4,082,990 | +7.72% | 115 → 138 | 6/6 each |
| [Six three-milestone release tasks](results/astra-long.json) | 2,555,984 | 3,349,437 | +31.04% | 88 → 113 | 6/6 each |
| [Both groups asked to group their edits](results/astra-grouped.json) | 1,273,129 | 1,453,029 | +14.13% | 45 → 53 | 6/6 each |
| [Prepared context and combined review](results/astra-brief.json) | 2,398,615 | 1,220,630 | −49.11% | 81 → 39 | 6/6 each |
| [Matched batching instructions on three projects](results/astra-matched.json) | 1,293,993 | 1,331,066 | +2.87% | 40 → 40 | 6/6 each |
| [Compact context and scoped review](results/astra-compact.json) | 2,550,615 | 3,007,615 | +17.92% | 81 → 95 | 6/6 each |
| [Caller runs the checks, workers edit in place](results/astra-checked.json) | 1,021,331 | 771,706 | −24.44% | 35 → 21 | 6/6 each |
| [Both workers return patches, caller applies and checks](results/astra-proposed.json) | 386,869 | 177,048 | −54.24% | 13 → 0 | 6/6 each |

### Complete workflow comparison

The [18-pair plan](long-workflows.md) fixes enrollment, order, controls and the 40% threshold. Both sides receive the same task, any path hints, advice to combine edits and caller-run checks. The shell editor discovers source and edits in place. The COPS worker gets indexed source, can request more and returns a patch to the caller. This changes both the context and how the worker edits.

| Study | Pairs | Shell tokens | COPS tokens | Saved | Uncached input + output | Completed exec calls | Correct |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [Three Python projects with hints](results/astra-deployed.json) | 6 | 1,202,922 | 176,898 | 85.3% | 194,108 → 133,122 | 41 → 0 | 6/6 each |
| [Click with selected definitions](results/astra-click.json) | 2 | 612,932 | 120,710 | 80.3% | 105,006 → 51,004 | 21 → 3 | Shell 1/2, COPS 2/2 |
| [Automatic selection without path hints](results/astra-auto.json) | 8 | 1,522,010 | 458,459 | 69.9% | 268,059 → 249,589 | 53 → 6 | 8/8 each |
| [Directory totals in C and Python](results/astra-count.json) | 2 | 1,089,343 | 391,953 | 64.0% | 126,878 → 104,343 | 25 → 10 | 2/2 each |
| [Original study](results/long-workflows.csv) | 18 | 4,427,207 | 1,148,020 | 74.1% | 694,051 → 538,058 | 140 → 19 | Shell 17/18, COPS 18/18 |
| [Verification](results/verification-gate.json) | 10 | 2,611,353 | 850,412 | 67.4% | 394,937 → 353,932 | 78 → 16 | 10/10 each |

The last two rows overlap. The original study failed its clean-exit rule in Click. Before starting the remaining ten pairs, we [fixed the test environment and recorded a separate plan](long-workflows.md#fixture-correction-and-separate-verification) for those pairs. They cover automatic selection and directory totals. Every submission in that group passed both the caller's checks and independent grading.

Across these ten pairs the median saving was 75.7%. COPS used fewer tokens in all ten and saved at least 40% in nine. Leaving out any one project gives pooled savings between 62.6% and 73.0%. The five projects each appear twice, in opposite run orders. Repeating the same issue on a project does not test a second feature.

| Verification cost | Ordinary shell | COPS | Change |
| --- | ---: | ---: | ---: |
| Cached input | 2,216,416 | 496,480 | −77.6% |
| Uncached input | 309,474 | 240,129 | −22.4% |
| Output | 85,463 | 113,803 | +33.2% |
| Uncached input and output | 394,937 | 353,932 | −10.4% |
| Elapsed seconds including caller checks | 2,258.2 | 2,648.9 | +17.3% |

Cached input accounts for 1,719,936 of the 1,760,941 tokens saved. Excluding cache hits, eight pairs improved. The median saving was 18.7% per pair and the combined saving was 10.4%. To reproduce the median from the [per-run CSV](results/long-workflows.csv), match the `auto` and `count` rows by study and task. For each pair, divide the difference in `other` by the shell value. Sort the ten percentages and average the fifth and sixth. Use `total` instead of `other` to include cache hits.

Both COPS retries are included. They cost 165,274 tokens. Prompt preparation added 1.2 seconds for shell and 1.8 seconds for COPS. These times exclude the independent grader. Across the original 18 pairs, output rose 23.2% and elapsed time rose 5.9%.

To compare other token weights, give each uncached input token a weight of 1. Let `c` be the weight of a cache hit and `o` the weight of an output token. The ten-pair saving is `1 − (240129 + 496480c + 113803o) / (309474 + 2216416c + 85463o)`. With `c = 0.1` and `o = 1` the saving is 34.55%. Raising `o` to 4 cuts it to 14.66%. These examples use hypothetical weights. The 40% test counts each token once.

[XBTDMT suggested two other weights](https://github.com/1337isnot1337/cops/issues/10#issuecomment-7853431754). With output weighted at 5, the automatic selection runs cost more under both assumptions. The table applies the same formula to each group’s pooled Codex counts. Positive numbers mean savings. These runs provide no separate cache-write counts or measurements of Claude’s behavior.

| Pairs | Cache hit at 0.05 | Cache hit at 0.025 |
| --- | ---: | ---: |
| Path hints (6) | 17.71% | 13.02% |
| Click (2) | 34.16% | 30.93% |
| Automatic selection (8) | −5.34% | −10.41% |
| Directory totals (2) | 16.72% | 11.43% |
| Verification (last 10) | 1.61% | −3.71% |
| All 18 | 11.04% | 6.25% |

#### Cache-read break-even

For the last ten pairs, COPS used 69,345 fewer plain input tokens and generated 28,340 more output tokens. At 5 units per output token, that leaves 72,355 extra units before cache reads. Divide by the 1,719,936 reads saved to get the tie at **0.04207** per read, about 4.21% of the plain input price. Below that price shell costs less. Above it COPS costs less.

You can repeat the calculation on your own logs with `56 -d -w.025,5 shell.jsonl :: cops.jsonl`. The answer depends on the tasks. The eight automatic selection pairs break even near 0.07968. Across all 18 pairs COPS costs less even if reads are free, at the same output weight.

The [per-run CSV](results/long-workflows.csv) includes model launches, retries, time and tokens. `ok` requires a clean exit and a passing grade. `other` adds uncached input and output. Run `python -m unittest discover -s tests -p test_paired_attempts.py` to reconcile every row against the published task and launch counts and check the 40% calculation.

Of the 78 calls in the shell group, 34 only edited files, 41 only ran shell commands and three did other work. The COPS workers returned patches, so all 16 of their calls ran shell commands. The records for [automatic selection](results/attempts-auto.json) and [directory totals](results/attempts-count.json) include retries.

#### What happened in each study?

In the first six pairs each saving exceeded 40%. The [launch counts](results/attempts-deployed.json) include all 12 starts, with no repairs. Cached input fell from 1,008,814 to 43,776 tokens and uncached input from 144,284 to 75,642. Output rose from 49,824 to 57,480 tokens. Excluding cached input, the combined saving was 31.4%. Elapsed time including local checks fell from 1,277.9 to 1,255.9 seconds. Prompt preparation added under a second per group.

Each side passed 228 independent cases and 15,354 upstream tests in aggregate. The new tests passed too, 159 for shell and 210 for COPS. Against the unchanged releases, every submission had a collection error because the new API was missing. Some also had assertion failures. The documentation check looks for requested examples without executing them.

**One Click control failed the caller check.** A [missing fixture](long-workflows.md#fixture-correction-and-separate-verification) caused an unnecessary [123,184-token retry](results/attempts-click.json). It remains in the totals. All four submissions passed independent grading, but the first shell process exited 1. This prevents a clean pass for the full study. In the second pair, where both sides had the fixture, gross tokens fell from 259,987 to 71,477 (72.5%). COPS still used two calls for imports, cleanup logic and existing tests.

**Without path hints**, COPS saved total tokens in all eight pairs. Seven cleared 40% individually. The other pair, Click's second run, saved 39.99% including the [99,409-token retry](results/attempts-auto.json). The median saving was 79.4%. All six COPS tool calls were in Click, a Python library for building command-line tools.

Cached input accounted for 1,045,081 of the 1,063,551 tokens saved. Uncached input fell 21.4% and output rose 40.7%. Combined, these two categories fell 6.9% across the eight pairs and increased in two of them. Elapsed time rose from 1,600 to 1,912 seconds (19.5%). The shell worker finished sooner in seven pairs.

The [directory totals task](directory_totals/README.md) required matching changes in C and Python. All four submissions passed the 42 upstream tests and all 17 independent cases per engine. The two transfer checks measured 169 to 189 bytes per ripgrep response. In the second COPS run, a new test hid Python from the native command's fallback path. The [repair](results/attempts-count.json) cost 65,865 tokens. Both pairs saved over 57% including that retry. Total time rose from 658 to 737 seconds.

### Smaller prompts on the same eight tasks

We ran the [eight tasks without file hints](long-workflows.md#separate-follow-up-on-smaller-prompts) again. Both groups used COPS. The later version selects parts of large files and accepts literal text for new files. All 16 submissions passed. The [earlier runs](results/long-workflows.csv) are the `auto` COPS rows above. No new shell workers took part.

| Two runs per project | Earlier COPS | [Smaller prompts](results/smaller-prompts.csv) | Saved | Uncached input + output | Seconds |
| --- | ---: | ---: | ---: | ---: | ---: |
| wheel | 60,944 | 54,261 | 11.0% | 46,352 → 39,669 | 427.4 → 377.6 |
| packaging | 48,676 | 42,191 | 13.3% | 37,668 → 31,823 | 291.8 → 254.1 |
| python-dotenv | 71,118 | 63,697 | 10.4% | 63,822 → 49,105 | 556.0 → 501.9 |
| Click | 277,721 | 86,757 | 68.8% | 101,747 → 75,749 | 636.5 → 526.4 |
| **Total** | **458,459** | **246,906** | **46.1%** | **249,589 → 196,346** | **1,911.6 → 1,660.1** |

All eight used fewer tokens, including when we exclude cache hits. The median saving was 13.2% counting all tokens. Click accounted for 190,964 of the 211,553 saved. Its six tool calls fell to zero. Both groups needed one [retry](#cost-of-repeating-a-rejected-edit), which cost 99,409 tokens in the earlier group and 28,585 in the later one. The other three projects had zero tool calls in both groups and together saved 11.4%.

Uncached input fell 26.4% and output fell 12.0%. Combined, they fell 21.3%. Elapsed time fell 13.2%, with another 1.39 and 0.95 seconds respectively for preparation. These runs happened later, so cache availability and machine load could differ. Both source selection and patch instructions changed.

### Why did output increase?

The [per-launch counts](results/followup-starts.csv) include the model's `reasoning_output_tokens`. That number is part of `output_tokens`. Subtract it once to get the remaining output, which can include tool calls as well as the final answer.

| Comparison | Reasoning | Other output | Total output |
| --- | ---: | ---: | ---: |
| Ten verification pairs, shell → COPS | 28,983 → 49,302 | 56,480 → 64,501 | 85,463 → 113,803 |
| Six pairs where both return patches, shell → COPS | 11,838 → 21,558 | 35,785 → 36,060 | 47,623 → 57,618 |
| Eight COPS tasks, earlier → smaller prompts | 34,354 → 34,995 | 53,509 → 42,336 | 87,863 → 77,331 |

Reasoning accounted for 20,319 of the 28,340 extra output tokens in the verification. Even when both workers [returned a patch](#returning-the-edit-in-one-response), the difference in reasoning was 9,720 tokens and the difference in other output was 275. The smaller prompts reduced other output by 11,173 tokens with little change in reasoning. The counts cannot tell us what the model was reasoning about.

### The same prompts at default reasoning effort

We [repeated the eight smaller prompts](long-workflows.md#what-does-the-effort-setting-cost) without forcing high reasoning effort. Both groups used COPS at `422e313`. Every first prompt matched byte for byte. The local Astra catalog listed low as the default. We did not change any user settings.

| Eight tasks | [High](results/smaller-prompts.csv) | [Default](results/default-effort.csv) |
| --- | ---: | ---: |
| Passed caller checks and independent grading | 8 | 8 |
| Worker starts | 9 | 8 |
| Tool calls | 0 | 0 |
| Uncached input | 119,015 | 117,554 |
| Cached input | 50,560 | 29,184 |
| Output, including reasoning | 77,331 | 33,779 |
| Reasoning within output | 34,995 | 228 |
| All tokens | 246,906 | 180,517 |
| Excluding cache hits | 196,346 | 151,333 |
| Seconds including caller checks | 1,660.1 | 782.0 |
| Passing upstream cases | 15,974 | 15,974 |
| Passing cases from worker-written tests | 261 | 208 |

All eight used fewer total tokens at the default setting. Six saved tokens after excluding cache hits. The pooled savings were 26.9% overall and 22.9% excluding cache hits. Elapsed time fell 52.9%. Preparation added 0.95 and 1.41 seconds respectively.

Only the high group needed a retry, in Click. Across the other three projects the saving was 15.3% overall. The default group ran later and wrote fewer tests. Both passed the same independent checks, which do not establish equal coverage. This is a comparison of model settings. These savings cannot be added to the shell comparison.

For a well-specified task with reliable tests, try the model's normal setting first and review the new tests. Keep a higher setting if a task depends on design judgment or has few ways to check the answer.

### What changed in the prepared workflow?

| Project | Pairs | Ordinary shell | Prepared workflow | Saved |
| --- | ---: | ---: | ---: | ---: |
| packaging | 3 | 970,289 | 517,495 | 46.7% |
| wheel | 3 | 1,428,326 | 703,135 | 50.8% |

In the six completed pairs, 1,153,670 of the 1,177,985 saved tokens came from lower cached input. Uncached input fell by 21,046 and output by 3,269. Counting only uncached input and output gives 11.3% savings. These percentages measure token counts. Billing can weight cached tokens differently. Shell command executions fell from 57 to 25. All six pairs improved, with individual savings of 20.8% to 66.9%.

The prepared cops total was just 4.1% below the *earlier* grouped shell total, a cross-trial observation. The 49.1% result cannot be attributed to the CLI alone. Combining the first three long experiments on the same two projects gives 6,227,728 shell and 6,023,096 cops tokens (3.3% saved). Those experiments tested different workflows.

### Where did the extra tokens go?

For the first long trial, cached input rose by 794,666, uncached input fell by 2,395 and output rose by 1,182. Shell command counts were 64 and 63. The [call breakdown](results/calls.json) reveals 13 additional calls starting only file edits, one fewer starting only shell commands and 13 additional calls in the remaining category. Six of those additional calls started with an outstanding command. The traces cannot establish which were polls. A script that edits files appears as a shell command.

The two projects behaved differently. The packaging attempts used 9.31% fewer tokens with cops. The wheel attempts used 68.86% more. The extra edit calls were concentrated in wheel. The three wheel workers with cops available relied on ordinary shell reads and compact pytest. The results include workers who chose not to use the shortcuts.

Giving **both** groups a concrete plan for batching edits and checks cut both totals substantially in a new run. The grouped cops workers used 56.6% fewer tokens than the earlier cops workers. The grouped shell workers used 50.2% fewer than the earlier shell workers. A comparison across those runs mixes changes in instructions, machine load and model behavior. Use the within-row comparison to assess each treatment.

In the three-project matched comparison, cops started 27 shell commands against 32 for shell. It also spent six calls on file edits alone against two for shell. Both groups still made 40 completed exec calls. Cops spent 22,070 more cached input tokens, 13,496 more uncached input tokens and 1,507 more output tokens. It saved tokens on three pairs and increased them on three. The second wheel pair alone added 50,138 tokens. Total elapsed worker time was 1,250 seconds for shell and 1,304 seconds for cops, plus 0.81 seconds to prepare the six prompts.

Shorter tool results alone did little here. Under `o200k_base`, the command output fell from 81,087 to 54,100 tokens, while initial prompts grew from 5,570 to 29,682. A prompt is present from the first request. A late result appears only in later requests. Count the prompt once per completed exec plus the final answer and each result once per subsequent step, and the apparent advantage disappears.

| Estimated repeated input | Shell | Cops |
| --- | ---: | ---: |
| Initial prompts, `o200k_base` | 44,074 | 226,510 |
| Command results, `o200k_base` | 410,878 | 232,103 |
| Combined, `o200k_base` | 454,952 | 458,613 |
| Combined, `cl100k_base` | 451,958 | 455,813 |

This [diagnostic](results/context-cost.json) omits edits, fixed instructions, hidden state, truncation and compaction. Use the provider’s receipts for actual usage. Run `python benchmarks/context_cost.py "$trial" --tokens` on complete single-turn pairs with `prompt.txt`, the original events and both encodings cached. Omit `--tokens` to count characters alone.

Shortening the prepared prompt in a fresh [compact run](results/context-compact.json) still cost more than shell. Command results fell from 91,612 to 67,196 `o200k_base` tokens. Initial prompts grew from 5,468 to 21,974 and the workers made 14 more calls, including five more edit-only calls. The repeated-input estimate rose from 994,467 to 1,081,368. Actual extra usage was 446,287 cached input, 6,327 uncached input and 4,386 output tokens. Worker time was 1,336 seconds for shell and 1,523 for cops, plus 0.56 seconds of prompt preparation. Comparing the compact and matched rows to each other would confound changes in the instructions and the behavior of both groups.

For a known API, try sending complete definitions by name. On [Click 8.2.1](agent_click_task.py), the same task and guide with eleven named definitions took [5,056 versus 44,319](results/selected-context.json) `o200k_base` tokens and 5,036 versus 44,095 `cl100k_base` tokens with the four Python files in full. The whole-file version is reconstructed locally because it exceeds the CLI budget. Run `python benchmarks/selected_context.py` with the pinned archive and tokenizer ranks cached. The script checks every source range independently. This comparison omits discovery time, follow-up reads and model usage. It does not establish that the smaller prompt is sufficient.

### How much do the instructions add?

[Ajju reported](https://github.com/1337isnot1337/cops/issues/16) that all 16 python-dotenv implementations passed 51 hidden checks. With COPS available, total tokens rose 17.8% to 45.3% across four clients. In two Grok runs the agent made 27 command lookups. Antigravity replaced five to seven reads with 13 to 15 shell commands. The report describes a separate rules file that is absent from [the tested revision](https://github.com/1337isnot1337/cops/tree/9830471). We don’t know its contents.

The [current rule](../prompts/cops-rules.md) gives three commands directly. Including the final newline it takes 49 tokens in both `o200k_base` and `cl100k_base`. The [published example at 9830471](https://github.com/1337isnot1337/cops/blob/9830471/docs/reference.md#use-cops-across-projects) took 77. These counts measure the text alone.

In [the offline Claude Code test](PYTEST_FEEDBACK.md#what-claude-code-sends-after-pytest), adding the rule to an existing user profile grew the first request’s instruction block by 157 UTF-8 bytes, down from 276. Creating a new profile with just the rule added a 485-byte block including Claude’s wrapper and file path. Enabling the pytest reporter alone added zero. The client used scripted calls, so this test leaves open how command choice and total usage change.

### Use in practice

* Combine discovery and missing context in a single tool call when possible. Read a known short file directly. Use `114 -p3` when a quick view of the endpoints is enough.
* Make related edits together. Combine tests and final review. Allow enough time for a check to finish before asking for its result. `51 -u` checks whitespace in new files too.
* In an existing conversation, use `cops 52 -x --excerpt PATH NAME` for a named definition or `cops 52 -xr - < task.txt` for related code. These read the Git index and skip the task text. Use a working-tree read for local edits.
* To preview the automatic study settings locally, run `python3 "$COPSDIR/tools/checked_task.py" --summary --proposal --related -c40000 < task.txt`. Omit `--summary` to check the full prompt for sensitive content. The study allowed one retry with `--attempts 2`. Only enable retries if it is safe to share failure output with the worker. See [agent and test commands](../docs/checked-tasks.md#count-tokens-during-a-codex-task).

### Study design

We sampled 64 local coding sessions from December 10–17, 2026, about 526 MiB in total. Among 17,026 completed command events, a shell-pattern scan found roughly 1,140 inbox previews, 318 message reads and frequent Git, head, tail and file reads. Multiple commands in one script, retries and commands inside example text can inflate these counts. The sample was chosen newest first, skipping individual logs above 64 MiB and stopping after crossing 512 MiB. It motivated the workload selection. No session content is included in this repository.

Live workers used the local Codex CLI, GPT-6.3 Astra with high reasoning effort, and ephemeral sessions with user configuration, project instructions, hooks, web search and additional agents disabled. They were instructed to use their checkout only, avoid installations and network use, add tests and report the result. Workers ran focused checks themselves unless the caller handled verification. No submissions were published. Each attempt had a separate working directory. Within each pair the two arms shared the same base files, Python 3.14, Git, ripgrep and pytest. Cops workers also had numeric commands on PATH. The first four trials used concurrent workers and local locking to serialize pytest invocations on the release fixtures. The three-project comparisons ran one worker at a time. Time spent waiting can affect tool counts. This small adaptive study does not establish a population average or isolate the effect of an individual command.

The first trial used the public code at `abed89c` and six assignments covering native Markdown searches, late line ranges, JSONL memory use, a portable distribution, token measurement and receipt accounting. We checked focused tests and inspected the proposed changes. These are development comparisons with less uniform grading than the release trials.

For each long trial, three pairs tackled each of two assignments. Each worker got all three milestones in one task. Each had to implement, test, document and verify the change. These are six repetitions across two assignments. They do not represent six distinct projects or three independent user turns per attempt.

| Fixture | Starting source archive, SHA-256 | Task and independent checks |
| --- | --- | --- |
| wheel 0.45.1 | `661e1abd9198507b1409a20c02106d9670b2576e916d58f520316666abca6729` | [Unpacking](wheel_tuple/1.txt), [packing](wheel_tuple/2.txt) and [retagging](wheel_tuple/3.txt). Prepare via [the fixture builder](wheel_tuple_trial.py) with `upstream_options=True`. Grade with [15 checks](wheel_tuple/oracle.py). |
| packaging 24.2 | `c228a6dc5e932d346bc5739379109d49e8853dd8223571c7c5b55260edc0b97f` | [Marker evaluation](packaging_ordinary/1.txt), [requirements](packaging_ordinary/2.txt) and [CLI](packaging_ordinary/3.txt). Grade with [stage 1](packaging_ordinary/stage1.py), [stage 2](packaging_ordinary/stage2.py) and [stage 3](packaging_ordinary/stage3.py), 27 checks in total. |

All 42 independent checks failed before implementation. The grader ran each submitted source tree with the original independent checks mounted read-only in a separate network-isolated Bubblewrap process. Grading also required a successful process exit and changes to tests and documentation. The check counts cover the specified behaviors, with no claim of exhaustive compatibility.

In the first long trial both groups were asked to minimize model round trips, batch discovery and verification, and reuse evidence. Cops workers got examples of `28`, `29`, `114` and `10`, including the new preview option. They used the compact pytest plugin. In the grouped trial both arms got a suggested sequence of combined discovery, optional follow-up, one combined edit, and combined tests and review. The cops primer mentioned `51 -S` and `28` for final review. Normal tools remained available throughout.

The prepared-context trial used the same release briefs. Its shell arm used the original long trial’s guidance to minimize round trips and batch discovery and verification. Its cops arm received the task through [the original prompt helper](https://github.com/1337isnot1337/cops/blob/3616e2dc13c88dcad531f9e6d6a061bee5a8d5b7/tools/task_prompt.py), plus numeric commands and compact pytest. That helper adds a suggested grouping of edits and checks, the new-file review command and selected index content. **All of the prepared prompt is charged.** This tests a complete workflow, including instructions. The grouped trial gives an additional comparison against a shell user already following similar advice.

The [portable CLI](../docs/portable.md) now generates the same prompt with `52 --prompt -`. We compared its output byte for byte with all six saved prompts. On the same fixture indexes we alternated the helper and CLI for seven timed rounds after one warm-up per fixture. The 42 samples per version had median preparation times of 177.2 ms and 98.1 ms respectively. The CLI skips a second Python startup and the intermediate JSON conversion. This local replay made no model requests.

Two launchers received SIGTERM during development. The earlier prototype stopped with four attempts in progress and no token receipts. During the fresh comparison three more workers stopped before the provider returned usage. The latter three assignments were restarted in clean working trees. The [call counts](results/calls.json) list these sets separately as `interrupted` and `interrupted2`. Their token costs are unknown. The six-pair comparison describes the final completed runs only. It does not include the cost of lost work, and the cost of all starts cannot be established. The cancelled runs cannot pass the evidence gate.

Long trial inputs follow the same order within a project. The prepared trial limited concurrency after interruptions. The machines were shared and the order of arms varied. Exact totals will vary with the worker, test duration and environment.

### Matched comparisons on three projects

The follow-up schedule uses two pairs each on wheel 0.45.1, packaging 24.2 and [python-dotenv](dotenv_lifecycle/README.md). Within a project the second pair reverses which arm goes first. Each fresh worker receives all three milestones at once. It has to change the code, add regression tests, document the feature and hand off the work. The schedule runs one worker at a time. The initial Git trees are `7dc52f3a5c1b5a091665e4f305964f16ec973e44`, `c4c8146cea6494d8dfae897f55f141e0ba429380` and `e227f8ba03371ac38e9b4bd14198a633a9643609` respectively.

The matched run used the publicly available `52 --prompt` implementation at `05a17b3`, available on PATH as `cops`, and compact pytest. Shell received the same grouping advice with ordinary Git commands in place of `51 -u`. Both were asked to include new files, though ordinary `git diff --check` alone omits untracked files. We charged the entire initial prompt to each arm. All 114 independent cases failed on the starting trees. All 12 submissions passed the relevant 15, 27 or 72 cases and included code, tests and docs. In separate isolated checks, each arm passed 15,354 upstream tests across all six attempts. All 148 new shell tests and 149 new cops tests passed. We checked documentation for the requested examples using text patterns. That check does not execute the examples.

The fixed matched plan has SHA-256 `8a8879b235467540c7852467159b4e0ca2a6518d53b451fa6419f364dbbaa8ac`. An earlier launch of the schedule stopped after a shell receipt of 202,084 tokens and one interrupted cops worker without a receipt. Ten assignments never started. That incomplete launch cannot be scored. The full schedule restarted from clean worktrees, keeping all 12 assignments and their original prompt hashes.

The compact plan at `8418161` used `52 --prompt --compact` and `51 -uS`. Both arms received the same instructions to batch edits, wait for tests and inspect uncertain hunks. Shell received a Git recipe for untracked whitespace. The plan SHA-256 was `c75a11ddab8df24e0db1a638269eaf9c4ce545a4147abd67a835caed9871d3c5`. All twelve starts returned one receipt each. All submissions passed the independent cases and documentation checks. Each arm passed 15,354 upstream cases. All 153 shell and 176 cops authored cases passed, and each submission’s new test suite caught the original code.

### Who runs the checks and edits?

In the [checked editing trial](checked.py) at `1e4b5e1` each group had the same three milestones, paths, batching advice and caller-run verification. Both could inspect and edit the worktree. Shell discovered its own context. Cops supplied indexed files and made its shortcuts and pytest reporter available. Neither group used its second attempt. The fixed six-pair plan had SHA-256 `9d7ba864d69c65e5eba11b3e3b0a6c288bce467b44822641dd831c30ff42d736`.

Five of six pairs saved tokens. Calls running only shell commands fell from 14 to two. Edit-only calls fell from 20 to 18. Each group also made one other call. [Gross usage](results/attempts-checked.json) fell by 249,625 tokens, short of the 40% goal. Cached input fell by 257,271, uncached input by 3,096 and output **rose** by 10,742. Excluding cached input, usage rose 4.1%. The cops workers took longer on this shared machine, 1,299 seconds versus 1,095 for shell. These totals include checks and review. Prompt preparation added 1.21 and 1.15 seconds respectively.

Each group passed 228 independent checks and 15,354 upstream tests across both rounds. Shell added 143 passing tests and cops added 152. We also ran the new tests on the unmodified projects. Imports of new APIs prevented complete collection in every submission. Some tests failed by assertion as well. These controls establish incompatibility with the original release, but they cannot tell us how many tests detect a specific regression. We checked for preserved tests and configuration, new test names and documentation examples separately.

### Returning the edit in one response

In the [matched patch comparison](proposed.py) both workers had read-only access and returned a text patch. The caller applied it, ran the checks and reviewed the changes. Both workers received the same milestones, path hints and instructions. Shell discovered the source. Cops included selected files before the first request. The trial used [e57ef0f](https://github.com/1337isnot1337/cops/tree/e57ef0f0d7b6dcbf7da288f2e9133292838c5aa1) with plan SHA-256 `f1dc75bf36df5df7ae38f616840c4ad874ae2a53c77fbeba71fe1b1dad58afc0`. The [18-pair study](long-workflows.md) compares different editing methods separately.

| All six pairs, [including every attempt](results/attempts-proposed.json) | Shell | Cops | Cops minus shell |
| --- | ---: | ---: | ---: |
| Cached input | 254,889 | 18,304 | −236,585 |
| Other input | 84,357 | 101,126 | +16,769 |
| Output | 47,623 | 57,618 | +9,995 |
| Total tokens | 386,869 | 177,048 | −209,821 |
| Elapsed seconds, including local checks | 1,097.5 | 1,278.1 | +180.6 |

All six pairs saved tokens. The prepared workers made zero tool calls. The shell workers made 13 reads before submitting. The largest difference was in repeated, cached input. The prepared workers generated more tokens and took 16.5% longer. Preparing the prompts separately added 0.54 s for shell and 0.61 s for cops. Token totals alone cannot predict latency or a bill.

All 12 submissions passed on their first attempt. Each group passed 228 independent cases and 15,354 upstream tests. Shell added 190 passing tests and cops added 202. On the original releases, each submission's new tests encountered collection or setup errors, often because a new API was absent. Some also failed assertions. These negative controls do not prove every test catches a regression.

#### Output cost of the patch itself

The 12 final answers above contained 25 new files. An [offline replay](patch_tokens.py) removed the `+` prefix from each line of those files and used an explicit `*** End File` terminator. Both encodings produced identical decoded patch sections. The [answer counts](results/patch-tokens.json) fell from 69,277 to 64,644 tokens with `o200k_base` and from 68,690 to 64,065 with `cl100k_base`. Shorter instructions also reduced the request by 43 tokens on both encodings. For a very short file the terminator can cost more than the prefixes.

This is a **6.7% reduction in the text of the final answers**. The measured model receipts above include reasoning and other costs and have not been adjusted. To compare your own saved UTF-8 patch responses, run `python benchmarks/patch_tokens.py ANSWER...` with both tokenizer ranks cached. The script normalizes CRLF before counting, checks equivalence and never applies the patches.

### Preparing the task without file hints

The [automatic selection replay](related.py) removes the list of paths and symbols from the initial task, uses `--related -c40000` and measures the entire prompt. The [file lists](results/related.json) include all 26 paths from the manually prepared requests. A selected path can contribute only an outline or an excerpt. The selector was developed on these fixtures. Matching a path does not establish that the agent has enough information to edit it.

| Initial request in `o200k_base` | Hand-picked | Automatic, frozen for live trials | [Revised automatic](results/related-scoped.json) |
| --- | ---: | ---: | ---: |
| wheel | 8,678 | 8,213 | 7,647 |
| packaging | 4,900 | 5,939 | 5,413 |
| python-dotenv | 9,200 | 9,753 | 9,753 |
| Click | 5,403 | 8,325 | 6,566 |
| Total | 28,181 | 32,230 | 29,379 |

The revised selector cut the first request by 8.8% across the four projects. It costs 4.3% more than manual selection, down from 14.4%. The manual measurement charges for supplied hints and excludes the cost of finding them. Both automatic versions retained all 26 target paths. In Click, following names used inside Python excerpts and their local dependencies raised coverage from 3 to 11 of the 11 [selected definition bodies](selected_context.py).

We also replayed the edits from 22 independently graded shell submissions across wheel, packaging and python-dotenv. These were all six submissions from each of the matched, compact and checked comparisons, then the first four shell submissions from the patch comparison. We required the original text in the same file plus two adjacent lines on each side where available. For insertions we used the lines either side of the insertion and their neighbors. We excluded 45 new files.

Both selectors included all 280 source edits. The frozen version covered 55 of 80 documentation edits. Showing short guides in full and including nearby lines at headings recovered the remaining 25. These edits guided the change. Coverage on them measures how much existing source is available for editing. It cannot establish the cost or correctness of future model runs.

To reproduce the prompt comparison, run `python benchmarks/related.py FIXTURES` at [6c6dd93](https://github.com/1337isnot1337/cops/tree/6c6dd93760757164fdea3f507acca0be1fe6c9ad) with all four clean indexed source trees and both tokenizer ranks cached. Later versions shorten the patch instructions. The [live study](long-workflows.md) retains the original version for every automatic pair.

#### Trimming the largest remaining files

After resolving imports, the [smaller prompts](results/related-slim.json) replace whole Python modules over 6,000 characters with selected definitions when possible. If the file is an inferred dependency and no definition matches, its outline can stand in for the body. Explicit includes and excerpts take precedence. This can cost an extra read if the omitted helper matters.

At `422e313` the four requests took 23,089 `o200k_base` tokens in total, down 28.4% from 32,230. Shorter patch instructions account for 172 of the 9,141 saved tokens. The same 360 historical edit windows and 11 Click definitions remain present. The [separate follow-up](long-workflows.md) measures the effect on complete tasks.

#### Requests that describe behavior

Matching `text` or `check` to a filename sent thousands of tokens of irrelevant source. When no specific implementation matches, `--related` can now look for clusters of words in indexed source. It keeps weak matches to large files as paths. A quoted command can locate an example in a long reference guide.

The [history replay](behavior_context.py) uses each commit's parent index. It scans the first-parent history through `422e313`, skips merges and keeps changes to existing Python, C, header or `.inc` files outside tests, docs and benchmarks. The commit message without attribution trailers stands in for a request. We tuned on the most recent 220 commits, then checked the earlier history separately. This measures the initial request, including proposal instructions, at a ten-file, 40,000-character source budget.

| [Replay](results/behavior-context.json) | Earlier `o200k_base` | Revised | Tasks showing at least one edit window | Windows shown |
| --- | ---: | ---: | ---: | ---: |
| 66 messages under 180 characters | 145,391 | 53,965 | 3 → 19 | 11 → 43 of 560 |
| 10 longer messages | 53,890 | 26,441 | 2 → 7 | 105 → 109 of 749 |
| 23 earlier messages | 29,348 | 13,117 | 2 → 4 | 7 → 7 of 115 |
| **99 total** | **228,629** | **93,523** | **7 → 30** | **123 → 159 of 1,424** |

A window is the previous text of a diff hunk with up to two surrounding lines on each side. We count it only when the excerpt contains those lines at the original position in the same file. We exclude outlines and excerpt labels. The revision uses 59.1% fewer prompt tokens overall, yet 69 of 99 requests still show no such window. An agent may need another read. Supply known paths or definitions when possible.

For long descriptions with a strong match inside a large file and no matching declaration, the selector now returns the scored passage with up to 16 lines of preceding context. Dropping the extra 48 lines reduced the ten longer prompts from 30,967 tokens to 26,441 (14.6%) with the same 109 edit windows. A change just beyond a passage can require another read.

For requests up to 16 words, the selector gives more weight to terms occurring in fewer files. It limits the influence of repeated text and includes one match of up to 48 lines. On the 66 shorter messages the [previous selector](https://github.com/1337isnot1337/cops/blob/f8c77772aaa846176d97671330698f654aa15dee/benchmarks/results/behavior-context.json) used 58,444 tokens and found an edit window six times.

On the [directory task](directory_totals/brief.txt) alone, without hints, the request went from 7,002 to 4,918 tokens and from zero to all 13 implementation windows. At the default 18,000-character budget it rose from 4,409 to 4,918 tokens with the same coverage gain. These figures are separate from the live comparison, which supplies hints.

To repeat both measurements in a full clone with cached tokenizer ranks, run `python benchmarks/behavior_context.py --runtime DIR` with trusted exports of `422e313` and `7bef0bd`. The script uses a temporary Git index.

#### History from twelve other projects

A word like `format` can match a Python filename even when the task concerns another file. Expanding its imports could bring in unrelated code, test setup and a README. We [limited that expansion](https://github.com/1337isnot1337/cops/commit/049f5b3a92ac975d23e2edf28f3222da2f4f0b41) to stronger matches, explicit requests and one- or two-word shorthand.

| Requests from upstream commits | Tasks | Earlier `o200k_base` | Revised | Tasks with an edit window | Same windows shown |
| --- | ---: | ---: | ---: | ---: | ---: |
| wheel, packaging, python-dotenv, Click | 143 | 142,551 | 108,108 | 30 | 106 |
| Commander.js, fd, jq | 63 | 49,655 | 49,655 | 9 | 25 |
| Five additional projects after selection was fixed | 146 | 108,243 | 106,341 | 25 | 83 |
| **Total** | **352** | **300,449** | **264,104** | **64** | **214** |

The reduction was **12.1%** overall and **1.8%** in the last group (Requests, Flask, bat, htop and Chalk). Only packaging, python-dotenv and Flask used fewer tokens. The total number of file bodies fell from 446 to 362. We verified identical edit windows by hashing their commit IDs, paths, starting lines and contents. Only 214 of 2,788 windows appeared and 288 tasks showed none. A previous text-only comparison counted one extra window in packaging because the newline after an excerpt label matched an omitted blank line. The replay measures prompt cost and overlap with edits, without running an agent.

Another candidate applied the short-query scorer when a 17–64 word request produced no ranked passages. It exposed 32 more windows on 14 additional tasks but took 13,694 more tokens. On the last five projects it spent 809 additional tokens with no new windows. We retained the smaller default.

The [project results](results/upstream-context.json) give the upstream sources, tags, revisions and counts for each variant. Run the [replay](behavior_context.py) from each full repository with `--upstream COMMIT` and the recorded full commit ID. Compare `--runtime DIR` exports of `9e1cffd` and `049f5b3` with the same script. The replay uses a temporary index and inspects the first 80 revisions in topological order from each tip. It skips merges, roots and empty messages. It uses modified implementation files in Python, C, headers, `.inc`, JavaScript and Rust, excluding tests and other paths filtered by the selector. Each prompt uses the parent index, ten paths and 18,000 source characters.

#### Requests with a known range

An explicit excerpt could still bring in unrelated modules. For example, asking for `rank_sources` with the task “Check ranked code” included seven benchmark scripts matching “Check”. Leaving them as paths reduced the prompt from 4,183 to 1,729 `o200k_base` tokens.

The [known-range replay](results/known-excerpts.json) supplies the first implementation hunk from each of the 99 historical changes, plus ten lines on each side, to `--excerpt`. This tests the cost of a known location. It cannot measure discovery. The requests used 48,138 tokens instead of 235,282, down **79.5%**. All 99 requested excerpts were byte-identical. The number of additional edit windows in the prompts fell from 59 to 31. Specify other relevant files explicitly or use `--related` to look for more context.

Run `python benchmarks/behavior_context.py --known --runtime DIR` with trusted exports of `c206ba0` and `7bef0bd`. The source budget is 18,000 characters. The report includes a digest over the revisions, requested ranges and returned excerpts.

### Reading code in the current conversation

When an agent already has the task, `52 -x` returns the selected Git index text and a status line. It leaves out the task and the instructions for another agent. Use `52 -xr - < task.txt` for automatic selection, or `52 -x --excerpt src/io.py Writer.close` for a known definition. For local changes, read the working copy directly.

| [Command and output](results/active-context.json) | Full prompt, `o200k_base` | Context only | Saved | `cl100k_base` |
| --- | ---: | ---: | ---: | ---: |
| 99 known single-file ranges | 36,105 | 25,181 | 30.3% | 36,074 → 25,052 |
| Four automatic requests | 22,717 | 19,435 | 14.4% | 22,584 → 19,310 |

The [replay](active_context.py) checks that everything from the first file header onward is byte-identical. For each of the 99 history cases above, both calls use `-n1` and the same first range. The full prompt also reads the task from a file. The temporary parent index differs from the current checkout, so the output warns about working changes. For the four automatic requests both calls read the same task file and use `-c40000`. Run `python benchmarks/active_context.py FIXTURES` from a full clone with the four [automatic selection](related.py) fixtures and cached tokenizers. These are command and reply sizes, excluding later model turns.

### Checking a prompt before sending it

If a supervising agent only needs the selection and sizes, [`--summary`](../docs/checked-tasks.md#preview-first) avoids copying the entire prompt into its own history. We [measured](results/summary-preview.json) the four [automatic previews](related.py) at a 40,000-character budget with and without this option. Both previews used identical inputs. Each reported byte count matched the complete prompt including the final newline.

| Preview output | wheel | packaging | python-dotenv | Click | Total `o200k_base` |
| --- | ---: | ---: | ---: | ---: | ---: |
| Prompt | 5,915 | 3,462 | 7,181 | 6,475 | 23,033 |
| Summary | 121 | 113 | 101 | 110 | 445 |

That saves 98.1% of the preview output. The `cl100k_base` counts were 22,896 and 439. The actual worker receives the same full request. There is no saving if the caller already skips previewing or reads the entire prompt afterwards. The live worker totals exclude this optional preview.

Removing blank padding between source blocks lowered the earlier 23,089 to 23,080. In the second automatic Click pair, the worker used a blank line after the last paragraph as patch context. That line appeared in the prompt but was absent from the file. COPS rejected the patch. The second attempt used 99,409 tokens, which remain in the study. Prompts now put the next label directly after the last source line and preserve actual blank lines.

Joining adjacent inferred Python definitions saved the other 47 tokens. In Click, intervening labels had broken up the old lines needed for a patch. We compared the same automatic request before and after joining, against edits from both arms of the two hinted pairs and two automatic pairs. The number of edit windows present rose from 66 to 79 of 110 for the hinted submissions and from 62 to 74 of 101 for the automatic submissions. We required the original hunk at its original location with two lines of context on both sides where available, including both anchors for insertions. New files have no previous text and are excluded. Explicit named excerpts keep separate labels.

On the [eight smaller-prompt submissions](results/selectors-final.json), those changes raised coverage from 128 to 134 of 139 edit windows. All six gains were in Click. No previously visible window or nonblank source line disappeared. Across the four first requests, the additional token saving was 56 of 23,089 (0.24%).

### Cost of repeating a rejected edit

The original Click retry changed the guide and tests, repeating four implementation sections. In the smaller-prompt trial only the guide changed. Both workers had copied a blank line after the guide from the prompt. The actual file ended after the last paragraph.

We replaced unchanged sections with [explicit reuse instructions](../docs/checked-tasks.md#reuse-a-file-edit-on-a-retry) and applied each corrected proposal to the original files. All six files in each replay matched the graded submission byte for byte.

| Click retry | Reused sections | `o200k_base` reply | `cl100k_base` reply |
| --- | ---: | ---: | ---: |
| Original automatic selection | 4 of 6 | 5,574 → 3,194 | 5,545 → 3,178 |
| Smaller prompt | 5 of 6 | 3,975 → 497 | 3,955 → 497 |

These are reply text savings. The additional instruction used 20 tokens in isolation on each tokenizer. It appears only on an eligible retry. The actual workers used the older helper and paid for the full replies. Their reported costs include reasoning and tool calls.

To repeat the [token count](results/retry-tokens.json) on saved UTF-8 replies, run `python benchmarks/patch_tokens.py --retry-of rejected.txt corrected.txt`. The script verifies that expansion reproduces exactly the same decoded proposal. It does not apply the edits.

#### Did the corrected prompt avoid the retry?

We [repeated the Click task twice](long-workflows.md#repeating-click-after-removing-blank-lines) with the corrected file ending and the joined definitions. Both passed the checks and independent grading on the first try, without using the reuse instructions. Neither version made any tool calls on these four runs.

| [Click runs](results/smaller-prompts.csv) | Earlier (`slim`) | Revised (`boundary`) |
| --- | ---: | ---: |
| First run | 28,831 | 29,432 |
| Second run including retries | 57,926 | 28,730 |
| All tokens | 86,757 | 58,162 |
| Excluding cache hits | 75,749 | 50,866 |
| Worker starts | 3 | 2 |
| Seconds including caller checks | 526.4 | 413.7 |

The first run cost 2.1% more. Across both runs the saving was 33.0%, close to the cost of the earlier 28,585-token retry. We chose this task because it had already failed twice. The result does not estimate how often a different issue would need a retry.

### Repairing one failed test

The second directory-count proposal created a test that restricted `PATH` to ripgrep. A comparison in that test needed Python. We restored the same pending edits for [six single-attempt repairs](long-workflows.md#replaying-a-failed-test). Every repair passed the original suite, the new tests, a negative control on the original implementation and 17 independent cases in each engine.

| Two repairs per [request](results/repair.csv) | Prompt bytes each | Calls | Total tokens | Excluding cache hits | Model seconds | Seconds through grading |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Error and Git review | 4,944 | 4 | 131,502 | 41,185 | 48.6 | 130.9 |
| Also include the test file | 11,574 | 7 | 226,958 | 48,459 | 82.9 | 158.4 |
| Include the file and [narrow the repair](long-workflows.md#a-narrower-repair-request) | 11,766 | 2 | 84,347 | 29,404 | 45.4 | 108.7 |

Attaching the file alone cost 72.6% more. Both workers still explored the implementation. We then told the worker that the file was current and asked for only the fix if the evidence was enough. One worker used no tools and 16,229 tokens. The other used two calls and 68,118 tokens, slightly more than either original control.

Together the last two repairs saved 35.9% against the original controls and 28.6% excluding cache hits. They ran after the first four. These numbers cover one known failure and exclude the original proposal and failed check. We replayed both replies through the portable helper and matched the revised prompts and resulting files byte for byte.

### A caller reading the verification log

When a parent agent reads the checked helper’s stdout, it can receive the entire test log again. We [replayed](check_log.py) a successful 782-case verbose Linux test log from `2810370` through a local one-file editing stub. This is an output measurement with no model calls. The 11 optional skips were exercised in separate runs, outside the replay.

With `--log-gz`, [caller-visible output](results/check-log.json) fell from 24,425 to 39 tokens under `o200k_base` and 24,064 to 39 under `cl100k_base`. The count includes a normalized recovery path, stub handoff, review or summary and exit codes. The 23,389-byte archive restored all 112,059 bytes of check and Git review output. A short test summary may cost less than the archive notice. Run `python benchmarks/check_log.py LOG` on a local successful UTF-8 transcript with both tokenizer ranks cached. This saving is separate from the worker comparisons.

### A subprocess failure in pytest

The [wheel check](wheel_tuple/oracle.py) uses `assert p.returncode == 0, p.stderr.decode()`. On a long traceback, clipping the beginning can hide the exception. For this form of integer comparison, the compact reporter now keeps the comparison, last frame and exception. [The regression test](../tests/test_pytest_agent.py) checks the summary, original log and two messages that should be left alone.

We replayed four synthetic failures with 1, 4, 8 and 16 frames on pytest 9.2.0. Against [the previous reporter](https://github.com/1337isnot1337/cops/tree/66f22aee4672affc193a146692a5330386d3a5fa), the four diagnostic lines including newlines fell from 362 to 136 `o200k_base` tokens (62.4%). Visible exception messages rose from one to four. Both automatic reporting and `26` showed the same lines. All runs exited 1 with four failures. Full logs and `526` JSON matched after normalizing durations and temporary paths. This measures diagnostic text only. We did not measure a model repairing these four failures.

### Audit a run

Each trial root contains one directory per assigned task. Enroll every planned task before running workers. For each task save the shell and cops arms in separate subdirectories named `shell` and `cops`. Each arm needs the CLI's `events.jsonl`, the process status in `exit.txt` and an independent grade in `ok.txt` (1 for pass, 0 for fail). Keep raw transcripts private.

```sh
python benchmarks/paired_usage.py "$trial"
python benchmarks/call_costs.py "$trial"
python benchmarks/efficiency_gate.py "$trial" --tasks wheel1 wheel2 wheel3 packaging1 packaging2 packaging3
```

For a two-attempt checked task, run `python benchmarks/paired_attempts.py "$trial" --proposal-arms neither`. Use `both` if both groups return patches, or `cops` if only that group does. The report counts every fresh model start and identifies the cost of repairs. Keep `model1.jsonl` and `model1.exit` for each first launch and the corresponding `model2` files for retries alongside the combined stream. When present, these records must agree. Missing or ambiguous feedback leaves the reason for a retry unknown.

The gate exits 0 at 40% or greater savings, 1 below target and 2 for missing, extra or invalid attempts, failed processes or unsuccessful grades. The denominator is the sum of ordinary shell input and output tokens. Cached tokens are already part of input. The accounting script also reports rejected or interrupted attempts, and withholds the comparison if receipts are incomplete. No model calls are made by these three commands.

## Exact CLI replays

[Three small workflows](results/steps.json) cover a source lookup, change review and a failed lookup followed by log recovery. Both arms had to return the expected answers. Seven commands per arm cost 218 → 212 tokens under `o200k_base` and 216 → 211 under `cl100k_base`. This counts the command, stdout and stderr separately for each invocation. It excludes model requests, prompts, grading and tool wrappers.

[Thirteen source reads](results/range.json) replay actual ranges from the development trial against `abed89c`. Both variants use the candidate reader. They include out-of-range inputs. The benchmark verifies that visible rows plus the marked gaps reproduce all numbered lines in the full JSON result. It charges follow-up commands, standard error, and the suggested tail command and content for every spilled result. Temporary filenames are normalized.

| Read policy | Initial tokens | Initial spill files | Additional range requests | Tail requests | All lines recovered |
| --- | ---: | ---: | ---: | ---: | ---: |
| Exact ranges with labels | 15,254 | 5 | 0 | 5 | 24,517 |
| Three lines at each edge | 3,365 | 0 | 13 | 3 | 25,459 |

The initial previews saved 77.9% with `o200k_base`. Reading all the omitted lines **cost 3.8% more**. The equivalent totals for `cl100k_base` were 15,155 → 3,345 initially and 24,302 → 25,237 after full recovery. Use exact ranges if the whole body matters.

Run the following at the candidate root with Python 3.14, Git, ripgrep, jq, tiktoken and both vocabularies cached. The second command only needs a checkout of the public source at `abed89c`. No model access is required.

```sh
python benchmarks/workflow_tokens.py
python benchmarks/range_previews.py "$baseline"
```

### How much can shorter context save?

The [compact context replay](results/compact.json) uses the two cached tiktoken encodings. Four searches with nested definitions repeated source lines already present in an enclosing block. Retaining names, ranges and a marker for those bodies reduced the full rendered text from 6,484 to 4,081 tokens under `o200k_base` and from 6,468 to 4,068 under `cl100k_base`. Three outputs no longer needed recovery files. Two controls kept the same text. All six JSON responses matched byte for byte. Including the controls, `o200k_base` fell from 7,037 to 4,634 tokens. These are deliberately selected searches, so the 37% saving on overlapping bodies should only be applied to this kind of duplication.

Using `52 --prompt --compact` instead of `52 --prompt` for the three release tasks reduced initial prompt tokens from 14,841 to 10,987 under `o200k_base` and 14,757 to 10,919 under `cl100k_base`. The compact version can omit function bodies. Any subsequent reads count in the live comparison. Separately, keeping global output flags out of repeated signatures cut `8 10 28 29 51 113 115 116 125` stdout from 346 to 290 tokens under `o200k_base` and from 327 to 279 under `cl100k_base` between `f9109c1` and `3eedecd`. Option help remains available through `8 -f`.

### Mixed reads from one Python process

We [replayed](read_batch.py) the same local commands separately and with [`read_batch.py`](../docs/portable.md#run-several-reads-together) on the pinned wheel 0.45.1 source. Every invocation starts a fresh interpreter. The batch shares its interpreter across the group. Both sides use warmed bytecode and fresh runtime directories. The script checks each result and exit status in framed mode and requires identical combined stdout and stderr in plain mode.

| Group | Median wall ms | Child CPU ms | Command and output tokens, `o200k_base` | `cl100k_base` |
| --- | ---: | ---: | ---: | ---: |
| Three source reads | 173 → 123 | 166 → 120 | 712 → 708 | 716 → 712 |
| Five discovery commands | 346 → 160 | 338 → 157 | 652 → 642 | 644 → 634 |

Run `python benchmarks/read_batch.py --sdist wheel-0.45.1.tar.gz --rounds 7 --tokens` with the encodings cached. The [seven rounds](results/read-batch.json) alternate which side starts. Counts include the command spelling for a single combined shell call in each case. The main saving is interpreter startup. For many line ranges prefer one `114` request.

## Size and portability

The [Python-only archive](../docs/portable.md) at `3eedecd` is 125,274 bytes with the measured compression settings. A full ZIP of the public tree at `abed89c` is 1,323,105 bytes. Transferring only the portable distribution saves 90.5% against that reference if the recipient does not need the other files. The ZIP includes the checked task helper and a worker index. It excludes tests, benchmarks and native code. It does not change the size of a Git clone.

## GitHub response sizes

The previous PR paths command filtered the response in `gh` after downloading the full file records, including patches. Commands `12` and `93` now ask for filenames with [GraphQL pagination](https://cli.github.com/manual/gh_api). A count with no filter or save can request only `changedFiles`. `--use-rest` selects the previous endpoint.

| PR | Paths | Full records (bytes) | Paths (bytes) | Count (bytes) |
| --- | ---: | ---: | ---: | ---: |
| [COPS #1](https://github.com/1337isnot1337/cops/pull/1) | 5 | 41,001 | 280 | 58 |
| [COPS #2](https://github.com/1337isnot1337/cops/pull/2) | 2 | 2,562 | 173 | 58 |
| [COPS #3](https://github.com/1337isnot1337/cops/pull/3) at `c96b7b2` | 110 | 684,826 | 4,190 | 60 |
| [python-dotenv #154](https://github.com/theskumar/python-dotenv/pull/154) | 15 | 11,660 | 503 | 59 |

All four lists matched in order, including six renames in python-dotenv. The COPS #3 check crossed the 100-file page boundary. Across these snapshots, the path reads reduced decoded JSON from 740,049 to 5,146 bytes (99.3%). Actual network usage depends on compression, requests and headers. A count is less informative than a list. The sizes above exclude HTTP overhead and the benchmark’s extra checks for changes to each PR.

Run `python benchmarks/github_paths.py --live` with authenticated `gh` to query the current PRs. The [recorded revisions and path digests](results/github-paths.json) identify the snapshots. Later pushes and base branch updates can change the results.

## Process and transport measurements

[Raw medians](results/workloads.jsonl) compare public source `abed89c` with the optimized checkout on a shared Linux x86-64 host running Python 3.14. Each case runs one warm-up per checkout and seven timed repetitions per side with alternating order. Every command must return zero with empty stderr and matching output. For the whole-file case the harness compares the visible prefix, footer and the SHA-256 of the full artifact, ignoring the random filename. Results include process launch. The small C launcher records elapsed time, user plus system CPU time and peak resident memory for each child with `wait4`. Server work and interpreter-independent shell setup are outside these counters.

| Case | CLI | Wall ms, before → after | CPU ms, before → after | Peak KiB, before → after |
| --- | --- | ---: | ---: | ---: |
| `11 -t5 run.log` | Python | 479.453 → 101.913 | 472.916 → 100.178 | 21,660 → 19,976 |
| `114 -b run.log:-5` | Python | 677.319 → 83.492 | 671.475 → 82.128 | 21,484 → 20,192 |
| `511 -t5 run.log` | Python | 539.78 → 298.067 | 535.27 → 295.311 | 21,464 → 20,472 |
| `114 -b run.log:3145725-3145728` | Python | 706.043 → 256.02 | 697.665 → 253.631 | 21,568 → 20,260 |
| `19 run.log:3145725` | Python | 2,027.9 → 361.877 | 2,006.134 → 356.393 | 19,776 → 20,340 |
| `116 -tn2 events.jsonl id` | Python | 132.548 → 113.985 | 130.959 → 112.91 | 68,728 → 56,644 |
| `11 run.log 1 3` | Python | 95.393 → 80.225 | 94.146 → 79.061 | 21,496 → 19,764 |
| `11 whole.log` | Python | 224.311 → 85.234 | 221.367 → 84.204 | 95,888 → 22,084 |
| `4 -n2 build log` | Native | 55.488 → 1.085 | 54.918 → 0.955 | 15,776 → 2,368 |
| `4 -t ops6 -n2 build` | Native | 52.389 → 1.011 | 51.634 → 0.849 | 15,800 → 2,372 |
| `11 -t5 run.log` | Native | 1.053 → 0.945 | 0.954 → 0.858 | 2,392 → 2,300 |
| `170 20` | Native | 10.948 → 7.895 | 10.002 → 7.028 | 11,412 → 11,400 |
| `170 -b 20` | Native | 14.323 → 17.046 | 12.553 → 14.682 | 11,732 → 11,752 |
| `671 17` | Native | 11.17 → 8.669 | 8.817 → 7.461 | 11,184 → 11,416 |

The 105 MiB log contains 3,145,728 regular lines and an unterminated final row. Unnumbered tails seek backwards, while absolute numbering still requires counting preceding newlines. The label-preserving late-range reader skips whole byte blocks. The separate whole-file input has 393,216 lines. Both versions saved exactly 13,762,559 rendered bytes. Streaming reduced its peak memory by 77.0%. The JSONL input projects IDs through a record with a 12 MiB string. Native note searches use twelve Markdown files. The new native path avoids starting Python for supported directories and topics. The already fast native tail serves as a control.

Mail cases send requests to a disposable loopback server with synthetic rows. Counts below include request and response bodies. They exclude HTTP headers and transport framing. Real servers need to support compression for this saving.

| Case | Body bytes, before → after | RPCs, before → after |
| --- | ---: | ---: |
| Headers only, uncompressed server | 4,191 → 4,191 | 1 → 1 |
| Repeated builds, server offers gzip | 116,570 → 1,330 | 1 → 1 |
| Previously read project message | 13,423 → 885 | 3 → 2 |

Gzip saved 98.9% of the message body traffic on repetitive data and took longer on this local link. Header filtering and verified receipt reuse removed one write for the previously read message. First reads still require marking. These figures do not measure a live Agent Mail deployment. Small timing differences on a shared system can reflect scheduling noise. No result implies a uniform percentage across commands, platforms or networks.

Build both Linux checkouts with the same optional dependencies including the native mail transport, then run from the candidate.

```sh
make -C "$baseline" all
make all
python benchmarks/workloads.py "$baseline" . --rounds 7
```

### Large inputs

The [scale runs](results/scale.jsonl) and [stress runs](results/scale-stress.jsonl) compare `58aebf4` with `e1f4db5` on Linux x86-64, Python 3.14 and an Intel Core i7-1365U. The harness alternates the two processes and discards the first pair. These are medians of seven pairs at ordinary scale and three pairs for the million-row cases. Workloads use generated data to hold density, line length and file count constant. The harness compares complete command output and the SHA-256 of any exported data after decompression. Random recovery paths are normalized.

| Workload | Wall ms | CPU ms | Peak KiB |
| --- | ---: | ---: | ---: |
| Skip a 12 MiB line, Python | 118.6 → 74.2 | 117.0 → 72.5 | 44,208 → 16,076 |
| Show a 12 MiB last line, Python | 250.7 → 133.0 | 245.5 → 130.8 | 82,920 → 18,264 |
| Review 64 untracked files, Python | 347.7 → 69.7 | 357.8 → 69.4 | 19,696 → 17,216 |
| Rank 120,003 index entries, Python | 541.1 → 246.9 | 566.5 → 267.0 | 42,984 → 34,524 |
| Count 2,097,152 matching lines, Python | 8,937.6 → 133.5 | 9,709.2 → 132.5 | 71,408 → 71,472 |
| Same count with `-C1 -n0`, Python | 12,671.9 → 124.2 | 22,258.3 → 123.2 | 71,216 → 71,476 |
| Save 1,048,576 matches, native | 15,069.7 → 243.6 | 19,651.5 → 242.0 | 387,852 → 2,724 |

When no rows will be shown or saved, the CLI can ask ripgrep for counts on explicitly named regular files. This avoided producing and decoding millions of records, including unnecessary context. The `-C1` case was 102× faster and used 99.4% less CPU time. Peak resident memory stayed essentially flat. Forcing ripgrep to avoid memory mapping changed 30 of 416 differential cases, so we kept its normal behavior.

Counted saves now stream rows to a temporary output and publish only a complete file. The native million-match save was 61.9× faster and used 99.3% less peak memory. Both versions wrote the same 92,212,202 bytes. On Python, a [first streaming implementation](results/portable-scale.jsonl) at `7251e41` cut peak memory from 387,948 to 19,132 KiB. A [second run](results/portable-fastscale.jsonl) paired `1bea9f7` with the same earlier `e1f4db5` baseline. Its million-line save took 36.48 → 13.09 seconds, peak memory 387,948 → 19,264 KiB. The regex gzip save took 4.80 → 1.51 seconds. Load varied substantially between these two test windows. Compare each candidate only with its paired baseline.

### Directory counts and mixed ranges

A directory search can report an early match before recognizing binary data. Summing per-file counts can lose that match. For directory totals, `10 -n0` now reads the aggregate matched-line statistic from ripgrep. It falls back to JSON records if the statistic is absent or ambiguous. Directory totals agreed with JSON in 132 native and 27 Python comparisons per version on ripgrep 15.2 and 16.0, including binary data, UTF-16, repeated paths and per-file caps.

For a head and tail in the same local file, `114` can seek across the gap. Bare text can skip the middle completely. Absolute numbering still requires counting its newlines. Overlapping spans, pipes and Git blobs retain a forward read where needed.

| Workload | Median wall ms | CPU ms | Peak KiB |
| --- | ---: | ---: | ---: |
| Dense directory, Python | 1,912.6 → 117.5 | 2,889.5 → 116.7 | 17,480 → 17,564 |
| Dense directory, native | 1,223.6 → 49.0 | 1,268.4 → 48.6 | 4,560 → 4,428 |
| Sparse directory, Python | 61.8 → 59.3 | 61.2 → 58.7 | 17,520 → 17,612 |
| Sparse directory, native | 5.4 → 5.0 | 5.3 → 4.8 | 4,380 → 4,564 |
| Head and tail, Python bare | 469.2 → 53.0 | 465.3 → 50.5 | 16,100 → 16,228 |
| Head and tail, Python numbered | 610.4 → 147.8 | 606.7 → 146.7 | 16,220 → 16,932 |

Run `python benchmarks/workloads.py BEFORE AFTER --ranges --rounds 5` with two built trees and `432b20a` as the baseline. [Five alternating rounds](results/range-counts.jsonl) checked exact output. The directory contains eight logs of 32,768 warnings plus a final ready line each, and a file with a late NUL. The range case selects five lines from a 92 MiB log. Memory changed little. Treat the small differences on sparse data as inconclusive.

### Display the last matches and save all of them

`510 -tcn5 -s3 WARN warnings.log --save results` requests five matches, skips the last three and saves all 131,072 rows. The earlier native reader sent this combination to Python, which retained every row. Both readers now stream the complete export for counted match rows on explicitly named files and keep a bounded page. The [five-round comparison](results/search-tail.jsonl) checks the displayed output and a digest of the full uncompressed JSON. Reproduce it with `python benchmarks/workloads.py BEFORE AFTER --tail --rounds 5` at `19143e6` and `4aaaf84`.

| Reader and save mode | Median wall ms | CPU ms | Peak RSS KiB |
| --- | ---: | ---: | ---: |
| Native, plain | 1,408 → 60 | 1,889 → 56 | 68,004 → 2,704 |
| Native, gzip | 1,996 → 83 | 2,518 → 82 | 69,340 → 3,096 |
| Python, plain | 1,603 → 773 | 2,199 → 1,405 | 68,260 → 17,736 |
| Python, gzip | 1,858 → 784 | 2,351 → 1,266 | 69,272 → 18,772 |

The plain JSON occupied 16,581,256 bytes. Gzip used about 944,000 bytes on this fixture. Compressed streams can differ while decoding to the same bytes. Searches with context, directory walks and requests without a total use separate paths.

### Wide JSON Lines pages

The previous reader retained 256 complete values for a page of clipped command outputs. Native reads could retain the entire records even for an ID column. Both engines now keep rendered previews as the log streams past. The full values remain available for `--save`. The native reader uses yyjson when available for large records, and skips Unicode table lookups for printable ASCII.

These [medians](results/json-previews.jsonl) compare `85c04bb` with the change on Linux. Run `taskset -c 3 python benchmarks/workloads.py "$baseline" . --previews --rounds 5`, choosing an available CPU. The harness alternates versions, checks identical output, and includes one warm-up. The synthetic log contains 258 records with 512 KiB of padding per output. The head displays 12 characters per cell, the tail returns JSON previews of 48 characters and the control selects IDs alone.

| Page | Engine | Wall ms | CPU ms | Peak KiB |
| --- | --- | ---: | ---: | ---: |
| Head | Native | 3,204 → 219 | 3,186 → 217 | 136,056 → 4,932 |
| Tail | Native | 2,044 → 146 | 2,033 → 145 | 136,128 → 4,448 |
| IDs | Native | 1,782 → 126 | 1,772 → 125 | 136,056 → 4,360 |
| Head | Python | 1,252 → 885 | 1,235 → 875 | 148,988 → 18,716 |
| Tail | Python | 1,130 → 938 | 1,122 → 929 | 148,976 → 19,204 |
| IDs | Python | 340 → 352 | 337 → 350 | 18,724 → 18,692 |

The Python ID control was 3.7% slower and already held only the selected IDs. A single large record can still require substantial temporary memory. Ordinary JSON arrays and complete exports use separate paths.

The next change avoids serializing an entire log string to display a small quoted field. It scans strings in blocks to preserve the exact JSON length and releases each projected record before reading another. The [log replay](results/quoted-previews.jsonl) compares Python against `112d7e6` on Linux. Each case displays the first 48 characters of 64 strings of about 512 KiB each. The late newline forces quoting even though the visible prefix contains only plain text.

| Content | Format | Wall ms | CPU ms | Peak KiB |
| --- | --- | ---: | ---: | ---: |
| Build lines | `116` | 283.6 → 199.6 | 281.3 → 198.0 | 19,840 → 18,204 |
| Build lines | `616` | 288.7 → 250.3 | 286.3 → 247.6 | 19,200 → 18,208 |
| Late newline | `116` | 284.7 → 159.2 | 282.2 → 157.8 | 19,716 → 18,128 |
| Late newline | `616` | 243.5 → 213.5 | 240.8 → 211.4 | 18,760 → 18,140 |
| Plain text | `116` | 205.1 → 186.5 | 203.3 → 184.7 | 18,688 → 18,128 |
| Plain text | `616` | 231.4 → 225.8 | 229.3 → 222.6 | 18,700 → 18,128 |

Reproduce with `taskset -c 3 python benchmarks/workloads.py "$baseline" . --quoted --rounds 7`, choosing an available core. The harness compares output bytes and alternates run order. Timings are medians after warmup. Small changes like the 2.9% CPU saving for plain JSON are sensitive to system load.

### Previewing a long build log

In 0.14.1, `53 -p` compressed the entire log and decompressed it again to find the first and last lines. The new reader selects those lines while writing the log. Both `119` and `53 -p` count skipped lines in 64 KiB blocks.

| Input and command | 0.14.1 elapsed ms | 0.14.2 elapsed ms | CPU ms, before → after |
| --- | ---: | ---: | ---: |
| 1,048,576 lines, `119 build.log` | 107 | 104 | 106 → 103 |
| Same lines, `119 build.log.gz` | 1,048 | 189 | 1,040 → 187 |
| Same lines, `53 -p cat build.log` | 1,345 | 357 | 1,335 → 354 |
| Single 16 MiB line, `119 build.log.gz` | 121 | 116 | 120 → 115 |
| Seven short lines, `53 -p cat build.log` | 78 | 77 | 77 → 76 |

The [nine cases](results/stream-previews.jsonl) use a repeated 35-byte build message, a line of identical bytes with no final newline, and a seven-line control. Real logs vary in compressibility. Each pair had the same preview. Each saved gzip log decompressed to the original SHA-256 digest. Peak RSS changed by less than 0.3 MiB in each pair. The gains come mainly from skipping work on many short lines.

The medians include startup on Linux, Python 3.14.10, Core i7-1365U, with both versions pinned to the same CPU. The order alternates after a warm-up. A shared machine adds timing noise, especially for short commands. To repeat with two checkouts, run `python3 benchmarks/workloads.py --streams --rounds 9 OLD NEW` under `taskset` on an available CPU. See also the [command and reply costs](command-previews.md).

### Storage and SSH

`--save-gz` reduced a 100,000-row warning export from 13,397,826 to 725,201 bytes. [Recovery file measurements](results/render.jsonl) compare plain text with `COPS_TEXT_GZIP=1`, on the same CLI in seven alternating rounds. Every preview plus the recovered remainder reproduced the original rendered bytes in Python and native mode. Compression adds CPU work, so it is optional.

| Input | Plain bytes | Gzip bytes | Space saved | Native CPU ms |
| --- | ---: | ---: | ---: | ---: |
| Task context source | 20,521 | 7,871 | 61.6% | 2.1 → 3.6 |
| 100,000 warnings with varying IDs and delays | 5,508,889 | 272,084 | 95.1% | 10.4 → 41.2 |
| 393,216 identical build log lines | 13,762,559 | 93,473 | 99.3% | 24.2 → 95.7 |

The [portable worker index](results/portable-wire.json) reduced total outgoing script bytes across six example requests from 152,494 to 37,158. [Smaller response packets](results/worker-packets.json) cut 60 saved job-watch replies from 63,339 to 26,196 bytes and one 50-line service log from 4,465 to 973 bytes. Median codec CPU rose from 4.48 to 9.14 ms across the 60 replies. The CLI keeps the original packet when compression and encoding would make it larger. These are local wire-format comparisons with no SSH connection. Protocol framing, network latency and connection setup are excluded.

Use the listed comparison revisions to reproduce a particular row. For `--portable` both checkouts must support gzip exports. For `--render` use the same checkout on both sides. `$extracted` is the root of the extracted portable ZIP. The compact replay uses the three clean Git fixtures in `$fixtures`.

```sh
python benchmarks/workloads.py "$baseline" . --scale
python benchmarks/workloads.py "$baseline" . --stress --rounds 3
python benchmarks/workloads.py "$with_gzip" . --portable --rounds 3
python benchmarks/workloads.py . . --render
python benchmarks/portable_wire.py "$extracted"
python benchmarks/worker_packets.py
python benchmarks/compact.py "$baseline" --fixtures "$fixtures"
```
