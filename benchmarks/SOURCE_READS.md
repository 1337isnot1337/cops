# Repeated source reads in coding-agent sessions

A compact range command can save invocation tokens on its first use. References can also save output when the agent rereads unchanged code. The relevant decision is whether recovering omitted code costs another model request. We measured both the shell interaction and complete independent coding tasks. [Reader setup and syntax](../docs/reference.md#native-source-reads-for-agents) · [Earlier pytest and source-read audit](PYTEST_FEEDBACK.md)

## Recorded source reads

We replayed 18 large shell results from four earlier python-dotenv sessions. Their original commands accounted for 731 tokens and their output for 43,250. A short native reader grouped neighboring file ranges and recognized unchanged source that moved after an edit. Invocation cost fell to 639 tokens and output to 38,869. The combined saving was **4,473 tokens (10.17%)**. All 37 references expanded to the original bytes with both in-place edits and atomic file replacements. Median process times summed across the four sessions fell from 104.31 to 92.53 ms for in-place edits and from 115.07 to 101.56 ms for replacements.

Fetching one 481-byte helper added 124 tokens and left 4,349 saved. Fetching every omitted span in batches added 4,871 tokens and **cost 398 more than ordinary shell**. A model request for a recovery can also carry the entire preceding context. The shell replay excludes that cost. [Per-arm timings, exact recovery and portable reproduction](source-refs.md) · [Replay data](results/source-refs-replay.json)

## Fresh-agent trials

Each agent implemented an atomic rename, a source preview and a CI checker in three successive assignments on the same checkout. We used fresh conversations, the same model and reasoning effort, and the same v0.6.0 pytest feedback in both arms. Provider totals count input and generated tokens on every request, including cached input. Wall time covers the agent and tools during the three assignments. Grading runs separately against saved submissions. The six completed assignments consumed 5,106,430 provider tokens in total. One additional interrupted startup had no recoverable usage receipt. [Task and independent grader](dotenv_lifecycle/README.md)

### Matched range-reader prototype

Both arms received the same short guide and the same native executable. The baseline returned raw ranges. The prototype could also replace identical lines at the same file offsets with recoverable references. All enrolled sessions used a frozen binary. The later version learned to recognize shifted lines and batch operands. This comparison isolates the prototype's reference mode from the cost of introducing a command.

In the intact second pair, raw reads used 848,925 provider tokens across 27 requests in 325 seconds. References used 1,035,169 across 32 requests in 387 seconds. The enabled agent used the reader 18 times but saw just one reference and never fetched it. Expanding that one span in its original shell result added an estimated 52 output tokens. Stage-specific request counts explain 160,295 of the 186,244 excess provider tokens at the enabled arm's observed stage averages. Average request size accounts for the other 25,949. The enabled agent made two failing full-suite runs and then repaired the code in the CI stage. The baseline agent's two CI-stage pytest runs passed. The agents also used different editing tools. In the supplemental first pair both agents hit the same two shadowed builtins. Most of its extra model requests already arose in the first milestone.

The first ordinary session completed. Its enrolled reference session was interrupted by the process supervisor during startup. The saved checkout was still pristine and no usage receipt survived. A fresh replacement was enrolled separately. The primary accounting keeps the interruption and its unknown provider usage. Replacement results are supplemental.

| Frozen prototype enrollment | Raw tokens | References tokens | Model requests, raw → refs | Active seconds, raw → refs | Expansions by agent |
| --- | ---: | ---: | ---: | ---: | ---: |
| Pair 1 with supplemental replacement | 737,868 | 997,612 | 25 → 32 | 325.20 → 395.03 | 0 |
| Pair 2 as enrolled | 848,925 | 1,035,169 | 27 → 32 | 325.34 → 386.57 | 0 |

On the original grading panel both raw tasks passed every milestone, as did the one completed reference task. Raw used **793,397 tokens per successful task**. References used **at least 1,035,169** per success, at least **30.5% more**. The exact primary figure is unknown because the lost startup could have incurred provider usage.

In the four completed assignments, the two reference sessions returned nine confirmed markers. Expanding all nine in their original shell results would add an estimated 1,831 tokens. Neither agent explicitly retrieved a marker. Total provider usage increased by 445,988 tokens, of which 426,240 were cached input. The agents made 12 more model requests while the number of shell calls differed by just two. A small read can make the current tool result cheaper. Separate editing and debugging requests can each send the existing conversation to the model again. All four completed submissions passed 609/609 checks across their three stages. Their added regressions and runnable documentation examples also passed. The completed comparisons averaged **793,397 vs 1,016,391 tokens per successful task** (+28.11% for references) and **325.27 vs 390.80 seconds**. [All enrollments, token components, observed references and grades](results/source-refs-lifecycle.json)

### Ordinary shell vs offering the final reader

A separately registered exploratory pair used fresh environments. The control had the ordinary shell and the same pytest reporter. The treatment additionally had the final grouped reader, an empty private history and one sentence describing it. The sentence cost 32 local tokens. Initial provider input was 10,752 tokens for the control and 10,785 for the offered reader, including 9,856 cached tokens apiece. [Registered plan and reproducible package](source_package/README.md)

| Three-stage session | Provider tokens | Model requests | Shell calls | Time | Native read calls |
| --- | ---: | ---: | ---: | ---: | ---: |
| Ordinary shell | 844,190 | 29 | 22 | 385.02 s | 0 |
| Final reader offered | 642,666 | 24 | 12 | 370.61 s | 0 |

Both agents passed all 609 independent checks across their saved submissions, and their documented examples produced the expected exit codes. The offered session used **23.87% fewer provider tokens**. It used ordinary file utilities throughout and its reader history stayed empty. The measured difference therefore provides no evidence of savings from executing the final reader. The CI milestone accounted for 178,569 of the 201,524-token gap. The ordinary agent encountered 13 failed tests and later passed twice. The offered agent's single CI-stage pytest command passed. The time spent inside recorded tools rose from 10.87 to 11.55 seconds, while overall time fell by 14.41 seconds. [Per-stage usage, adoption and independent grades](source_package/results.json)

The two matched prototype pairs also had 22 model requests containing only patch calls in their enabled arms. Five were immediately followed by a request beginning with validation, and nine by another patch-only request. Those boundaries are observable opportunities to study how agents group work. The receipts cannot establish that combining two particular requests would have preserved the result. [Stage-level attribution and patch-to-validation counts](results/source-reader-request-costs.json)
