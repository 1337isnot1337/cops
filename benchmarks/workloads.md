# What changes the cost of a coding task?

A short command can still add a model request. A request can include the task, earlier messages and previous tool output again. The measurements below count that repeated input every time the provider reported it. Each row pools **all attempts** in one experiment before computing the change. Negative values mean fewer tokens with cops.

## Live comparisons

The final workflow used **49.1% fewer total tokens** across six completed pairs on two Python projects. All 12 submissions passed the independent checks. The treatment included a prepared prompt, advice about grouping work, the CLI and compact pytest. The comparison measures that combination. Giving shell workers more specific batching advice in a separate trial also substantially reduced their total. Seven interrupted starts have no usage receipts and are accounted for [below](#study-design).

| Trial | Shell tokens | Cops tokens | Change | Completed exec calls, shell → cops | Correct attempts |
| --- | ---: | ---: | ---: | ---: | ---: |
| [Six different development tasks](results/astra-pairs.json) | 3,790,329 | 4,082,990 | +7.72% | 115 → 138 | 6/6 each |
| [Six three-milestone release tasks](results/astra-long.json) | 2,555,984 | 3,349,437 | +31.04% | 88 → 113 | 6/6 each |
| [Both groups asked to group their edits](results/astra-grouped.json) | 1,273,129 | 1,453,029 | +14.13% | 45 → 53 | 6/6 each |
| [Prepared context and combined review](results/astra-brief.json) | 2,398,615 | 1,220,630 | −49.11% | 81 → 39 | 6/6 each |

### What changed in the final workflow?

| Project | Pairs | Ordinary shell | Prepared workflow | Saved |
| --- | ---: | ---: | ---: | ---: |
| packaging | 3 | 970,289 | 517,495 | 46.7% |
| wheel | 3 | 1,428,326 | 703,135 | 50.8% |

In the six completed pairs, 1,153,670 of the 1,177,985 saved tokens came from lower cached input. Uncached input fell by 21,046 and output by 3,269. Counting only uncached input and output gives 11.3% savings. These percentages measure token counts. Billing can weight cached tokens differently. Shell command executions fell from 57 to 25. All six pairs improved, with individual savings of 20.8% to 66.9%.

For context, the final cops total was just 4.1% below the *earlier* grouped shell total, a cross-trial observation. The 49.1% result cannot be attributed to the CLI alone. Combining all three completed long experiments, including the two earlier designs, gives 6,227,728 shell and 6,023,096 cops tokens (3.3% saved). Those experiments tested different workflows.

### Where did the extra tokens go?

For the first long trial, cached input rose by 794,666, uncached input fell by 2,395 and output rose by 1,182. Shell command counts were 64 and 63. The [call breakdown](results/calls.json) reveals 13 additional calls starting only file edits, one fewer starting only shell commands and 13 additional calls in the remaining category. Six of those additional calls started with an outstanding command. The traces cannot establish which were polls. A script that edits files appears as a shell command.

The two projects behaved differently. The packaging attempts used 9.31% fewer tokens with cops. The wheel attempts used 68.86% more. The extra edit calls were concentrated in wheel. The three wheel workers with cops available relied on ordinary shell reads and compact pytest. The results include workers who chose not to use the shortcuts.

Giving **both** groups a concrete plan for batching edits and checks cut both totals substantially in a new run. The grouped cops workers used 56.6% fewer tokens than the earlier cops workers. The grouped shell workers used 50.2% fewer than the earlier shell workers. A comparison across those runs mixes changes in instructions, machine load and model behavior. Use the within-row comparison to assess each treatment.

### Use in practice

* Combine discovery and missing context in a single tool call when possible. Read a known short file directly. Use `114 -p3` when a quick view of the endpoints is enough.
* Make related edits together. Combine tests and final review. Allow enough time for a check to finish before asking for its result. `51 -u` checks whitespace in new files too.
* Before the first request, run `cops 52 --prompt - < task.txt` from the project being inspected. It prints the entire prompt locally, including up to ten paths and 18,000 source characters from the Git index by default. It does not send prompts, run an agent or change the project. An indexed file may differ from its working copy. Inspect the paths first with `cops 52 - < task.txt` for sensitive projects and review the prompt before sharing.
* The prompt is optional. If the agent already has the source or the problem needs only a small lookup, sending whole files can increase cost.

### Study design

We sampled 64 local coding sessions from December 10–17, 2026, about 526 MiB in total. Among 17,026 completed command events, a shell-pattern scan found roughly 1,140 inbox previews, 318 message reads and frequent Git, head, tail and file reads. Multiple commands in one script, retries and commands inside example text can inflate these counts. The sample was chosen newest first, skipping individual logs above 64 MiB and stopping after crossing 512 MiB. It motivated the workload selection. No session content is included in this repository.

All live workers used the same local Codex CLI, GPT-6.3 Astra with high reasoning effort, and ephemeral sessions with user configuration, project instructions, hooks, web search and additional agents disabled. Workers were instructed to use their checkout only, avoid installations and network use, add tests, run focused checks and report the result. No submissions were published. Each attempt had a separate working directory. Within each pair the two arms shared the same base files, Python 3.14, Git, ripgrep and pytest. Cops workers also had numeric commands on PATH. The trials used concurrent workers and local locking to serialize pytest invocations on the release fixtures. Time spent waiting can affect tool counts. This small adaptive study does not establish a population average or isolate the effect of an individual command.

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

Long trial inputs follow the same order within a project. The final trial limited concurrency after interruptions. The machines were shared and the order of arms varied. Exact totals will vary with the worker, test duration and environment.

### Audit a run

Each trial root contains one directory per assigned task. Enroll every planned task before running workers. For each task save the shell and cops arms in separate subdirectories named `shell` and `cops`. Each arm needs the CLI's `events.jsonl`, the process status in `exit.txt` and an independent grade in `ok.txt` (1 for pass, 0 for fail). Keep raw transcripts private.

```sh
python benchmarks/paired_usage.py "$trial"
python benchmarks/call_costs.py "$trial"
python benchmarks/efficiency_gate.py "$trial" --tasks wheel1 wheel2 wheel3 packaging1 packaging2 packaging3
```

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

## Size and portability

The [Python-only archive](../docs/portable.md) is 114,805 bytes with the measured compression settings. A full ZIP of the public tree at `abed89c` is 1,323,105 bytes. Transferring only the Python CLI saves 91.3% if the recipient does not need the other files. It excludes tests, benchmarks, developer tools and native code. It does not change the size of a Git clone.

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
