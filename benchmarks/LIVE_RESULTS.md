# Fresh coding-agent benchmarks

The [sustained runtime comparison](RUNTIME_COMPARISON.md) follows fresh agents across a three-stage repository change with dozens of commands.

The same model attempted each task twice in fresh Codex sessions. The control had ordinary tools. The treatment also had the public cops v0.3.0 commands on its shell path. On the primary workload, giving the agent access to cops increased total provider tokens by 4.1% and elapsed time by 10.4% across nine fully measured pairs. Both agents solved all nine. Neither of the two observed cops invocations found an operation. In a separate two-pair Agent Mail experiment, explicitly using four numeric operations saved 32.8% of provider tokens and 22.4% of wall time. Every agent completed that workflow correctly.

## Results

The six experiments assigned 50 fresh sessions. Forty-nine returned complete provider usage. Each row is a separate experiment. Time is summed CLI process wall time. The arrows go from control to treatment. Adoption counts treatment sessions that invoked cops at least once, including unsuccessful invocations.

| Workload and treatment hint | Pairs with usage / assigned | Correct, control → treatment | Total tokens, control → treatment | Seconds, control → treatment | Adoption |
| --- | ---: | ---: | ---: | ---: | ---: |
| [Five ordinary tasks, optional discovery](results/primary.json) | 9/10 | 10/10 → 9/10 | 327,531 → 340,981 | 91.54 → 101.04 | 2/9 measured |
| [Same task families, explicit instruction to use matching commands](results/taught.json) | 5/5 | 5/5 → 5/5 | 185,066 → 298,654 | 63.42 → 80.77 | 5/5 |
| [Same task families, optional concrete examples](results/short.json) | 5/5 | 5/5 → 5/5 | 184,515 → 187,493 | 59.01 → 60.66 | 0/5 |
| [Held-out inventory CLI repair, optional discovery](results/coding.json) | 1/1 | 1/1 → 1/1 | 70,079 → 58,384 | 22.48 → 19.60 | 0/1 |
| [Agent Mail, optional numeric interface](results/mail-optional.json) | 2/2 | 1/2 → 2/2 | 162,236 → 125,702 | 35.21 → 35.77 | 0/2 |
| [Agent Mail, treatment explicitly routed through cops](results/mail-routed.json) | 2/2 | 2/2 → 2/2 | 161,987 → 108,870 | 35.22 → 27.34 | 2/2 |

The primary driver was interrupted during one treatment attempt and recorded no provider usage for it. Its paired control passed. Both attempts count toward correctness. Only the nine pairs with usage in both arms contribute to the token and time comparison. The median paired increase was 297 tokens and 0.39 seconds. Treatment used fewer tokens in one pair and less time in three. Eighty percent of the total token difference came from one Git handoff where the control issued one shell call and the treatment issued three without invoking cops.

![Paired total tokens and wall time across the ten primary assignments](results/live-agent-primary.svg)

The held-out repair used a different synthetic codebase. Both agents produced the same required source change and passed all eight hidden checks. The treatment agent also wrote a regression test. All four optional Agent Mail sessions used five direct MCP calls apiece. One control returned the right IDs but marked the assignment read after releasing its lease, which failed the state-order check. The lower token counts in these two rows cannot be attributed to executing cops.

The routed mail cohort measured the CLI in use. Each agent had to take one assignment, reserve its file, reply while the lease was active, release the lease and return the three requested values. Each control used five direct MCP calls. Each treatment used four successful shell calls. `178` read the message and marked it read together. Mean tokens per correct task were **80,994 direct versus 54,435 through cops**. Both pairs favored cops in total tokens and elapsed time. The timing includes the benchmark’s isolated local fixture bridge. Two synthetic pairs provide an initial workload-specific measurement.

## Where the tokens went

- **Discovery.** Two primary treatment agents copied the literal example `8 KEYWORDS`. It exited 1 with no output. Both completed the task with shell commands. The public agent guide now uses `8 fs mode`, which returns the operand and ID in one response. The historical runner revisions preserve the original hint. New trials use the concrete example by default. During an offline audit of 30 authored queries, loosening keyword matching raised command and menu tokens from 320 to 628 and produced suggestions on two of four unsupported queries. [Discovery audit](agent_discovery.py)
- **Extra model rounds.** Explicitly asking agents to run matching operations achieved adoption on all five tasks. It also raised visible tool calls from 13 to 23, with 44 cops invocations across those calls. Every treatment session used more total tokens. Cached input rose from 143,872 to 285,312, uncached input fell from 40,172 to 12,020, and generated output rose from 1,022 to 1,322. Billing depends on rates for each category.
- **Optional concrete examples.** A 36-token hint mentioned a folded read, a JSON projection and a working discovery query. None of the five treatment agents used cops. Total usage rose 1.6% and time rose 2.8% on a fresh seed. We designed this comparison after seeing the earlier results.
- **Command output.** Across the nine complete primary pairs, shell output fell from 2,997 to 2,748 locally tokenized tokens while total provider usage rose. On both crash-log fixtures, an offline replay of one `24 logs/worker.log` call recovered all graded fields. It used two calls and 340 output tokens across the two seeds. The live treatment agents used four calls and 892 output tokens. These are candidate savings when a model selects the folded read. [Command-level measurement](agent_command_costs.py)

## Reading or replaying a result

The CLI was Codex 0.173.0 with `gpt-6.2-sol` at low effort. Each pair used identical task text and fixture bytes, fresh workspaces, and the same tool schemas. The treatment got the installed CLI, its hint and the related shell permission entries. The shell had no general network access. The mail fixture exposed the same synthetic direct MCP tools in both arms. Each arm got its own mailbox. A hidden grader checked the final answer and relevant state changes.

Totals are provider-reported input, including cached input once, plus output across all requests in the session. The elapsed timer includes the model, CLI startup, command metering and tool work. Neither measure isolates C startup. The small samples, variable provider caches and model choices limit generalization. Each linked JSON file contains individual outcomes, token classes, tool counts and elapsed times. The published fixtures include the task prompts. Raw session logs stay on the machine that ran the trials. [Reproduction instructions](AGENT_TRIALS.md) · [Deterministic command and native process benchmarks](RESULTS.md)
