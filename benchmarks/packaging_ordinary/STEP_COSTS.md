# Why 42 actions occupied more steps than 44

In the first packaging pair, COPS used **36 provider usage steps vs 30** for stock, even though it started **42 shell commands or file changes vs 44**. Its overall mean was **468 fewer tokens per step**, even though each milestone had a higher COPS mean. The mix shifted toward cheaper early steps. The release used 124,602 additional provider tokens. Both releases passed the same checks. [Original four-arm study](README.md)

| Packaging arm | Steps | New shell/edit starts | Steps with zero / one / multiple starts | Additional starts grouped in an occupied step¹ | Empty terminal inputs |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 stock | 30 | 44 | 3 / 16 / 11 | 17 | 2 |
| 1 COPS | 36 | 42 | 5 / 24 / 7 | 11 | 2 |
| 2 stock | 24 | 22 | 8 / 10 / 6 | 6 | 3 |
| 2 COPS | 25 | 26 | 4 / 17 / 4 | 5 | 2 |

¹ If a step started three actions, it accounts for two additional starts. For each arm, steps equal actions minus additional grouped starts plus zero-start steps. Pair 1 had two fewer actions, six fewer additional grouped starts and two more zero-start intervals with COPS, yielding six additional steps. Pair 2 had four more actions, one fewer additional grouped start and four fewer zero-start steps, yielding one additional step. Multiple actions in a receipt interval can have dependencies. Grouping alone does not establish which actions could have been combined.

The Pair 1 step difference was **+7 in milestone 1, +2 in milestone 2 and −3 in milestone 3**. All three stock zero-start intervals and three of the five COPS zero-start intervals contained milestone final answers. Both other COPS intervals occurred in milestone 1.

| COPS interval | What the event stream establishes | Provider tokens in interval |
| --- | --- | ---: |
| Milestone 1, step 9 | A passing 15.749-second pytest process launched in step 6 finished. Step 7 had already recorded an empty terminal input to that process. Step 9 recorded its completion with zero new actions or terminal inputs. | 17,799 |
| Milestone 1, step 13 | An empty terminal input targeted a pytest process launched in step 11. No new command or edit started. That test finished in step 15 after 15.893 seconds. | 19,372 |

Both stock empty terminal inputs shared an interval with a new action, as did the other COPS empty input. The provider tokens in the table cover each entire step. The session recorder captures command launches, completions and terminal inputs. These are ephemeral app-server threads. The recorded stream lacks the original outer tool-call payloads and the full provider request bodies, so it cannot establish the agent’s reasons, the exact wait arguments, or a saving from removing either interval. [Similar wheel intervals and a separate wait control](../wheel_request_review/README.md)

## Cost per step and break-even

For each matched pair, let `n` be the count of increasing cumulative provider-usage receipts and `m` the mean total tokens per receipt. The table splits the exact difference in `n × m` symmetrically. The count contribution is the difference in counts times the average of the two means. The mean-cost contribution is the difference in means times the average of the two counts. The two contributions sum to the measured difference before rounding.

| Study | Steps, stock → COPS | Mean tokens/step, stock → COPS | Count contribution | Mean-cost contribution | COPS minus stock tokens | COPS break-even steps² |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Packaging 1 | 30 → 36 | 23,578 → 23,109 | +140,062 | −15,460 | **+124,602** | 30.61 |
| Packaging 2 | 24 → 25 | 21,338 → 19,168 | +20,253 | −53,158 | **−32,905** | 26.72 |
| Packaging, pooled | 54 → 61 | 22,582 → 21,494 | +154,269 | −62,572 | **+91,697** | 56.73 |
| Wheel 1 | 24 → 21 | 22,791 → 23,352 | −69,214 | +12,609 | **−56,605** | 23.42 |
| Wheel 2 | 20 → 22 | 23,468 → 22,886 | +46,354 | −12,205 | **+34,149** | 20.51 |
| Wheel, pooled | 44 → 43 | 23,099 → 23,114 | −23,106 | +650 | **−22,456** | 43.97 |

² Break-even equals the observed stock token total divided by the observed COPS mean. At that fixed mean, Packaging 1 could spend at most 30 whole steps to stay within stock’s cost. Its observed count was 36. Across the two packaging releases the corresponding threshold was 56 steps vs 61 observed. Pooled rows use pooled receipts and means. Each arm produced two correct releases per study in the pooled comparison. These thresholds are arithmetic sensitivities. A changed trajectory can also change the amount of context and output in its remaining requests. [Wheel enrollments and grades](../wheel_ordinary/README.md)

### Milestone mix changes the comparison

In packaging Pair 1, stock spent nearly half its steps in the most expensive milestone (14/30). COPS spent under one third there (11/36). Within **each** milestone the COPS mean per step was higher. Splitting costs within each milestone before summing gives **+64,610 tokens from the change in counts and +59,992 from higher within-milestone means**. The whole-release comparison instead assigns part of this shift to its lower combined mean. Both sum to the same observed 124,602-token excess.

| Pair 1 milestone | Mean tokens/step, stock → COPS | Count contribution | Mean-cost contribution | Total change |
| --- | ---: | ---: | ---: | ---: |
| 1 | 14,943 → 16,789 | +111,062 | +23,068 | +134,130 |
| 2 | 21,871 → 24,005 | +45,876 | +17,074 | +62,950 |
| 3 | 29,982 → 31,570 | −92,329 | +19,851 | −72,478 |

Packaging Pair 2 had a lower COPS mean in all three milestones. Its stage-by-stage split assigns +3,366 tokens to counts and −36,271 to means, yielding the observed 32,905-token saving. Comparing the same milestone matters when using token cost per step to choose an optimization.

## Reproduce

Run `python benchmarks/packaging_ordinary/step_costs.py` for the action histograms, decomposition and thresholds from the public receipts. Operators retaining the four original submission directories can add `--events /path/to/submissions` to verify each source event against the public receipt. [Anonymized receipt intervals](step-receipts.json) · [Verifier](step_costs.py)

Each interval ends at the next increasing `thread/tokenUsage/updated` event within its milestone, using recorded event order. The verifier checks the incremental and cumulative token fields agree and ties them to the frozen study totals. Each shell start must be a distinct `unifiedExecStartup` item. Each shell or file-change start must match exactly one completion in the same milestone. An empty terminal input must identify the active process by both item and process ID. A command that spans several receipts contributes one start; its later completion is identified separately. Shell commands can contain several operations, including writes. Only explicit app-server file-change items count separately as edits here.
