# Repeated source reads in coding-agent sessions

A compact range command can save invocation tokens on its first use. References can also save output when the agent rereads unchanged code. The relevant decision is whether recovering omitted code costs another model request. We measured both the shell interaction and complete independent coding tasks. [Reader setup and syntax](../README.md#native-source-reads-for-agents) · [Earlier pytest and source-read audit](PYTEST_FEEDBACK.md)

## Recorded source reads

We replayed 18 large shell results from four earlier python-dotenv sessions. Their original commands accounted for 731 tokens and their output for 43,250. A short native reader grouped neighboring file ranges and recognized unchanged source that moved after an edit. Invocation cost fell to 639 tokens and output to 38,869. The combined saving was **4,473 tokens (10.17%)**. All 37 references expanded to the original bytes with both in-place edits and atomic file replacements. Median process times summed across the four sessions fell from 104.31 to 92.53 ms for in-place edits and from 115.07 to 101.56 ms for replacements.

Fetching one 481-byte helper added 124 tokens and left 4,349 saved. Fetching every omitted span in batches added 4,871 tokens and **cost 398 more than ordinary shell**. A model request for a recovery can also carry the entire preceding context. The shell replay excludes that cost. [Per-arm timings, exact recovery and portable reproduction](source-refs.md) · [Replay data](results/source-refs-replay.json)

## Fresh-agent trials

Each agent implemented an atomic rename, a source preview and a CI checker in three successive assignments on the same checkout. We used fresh conversations, the same model and reasoning effort, and the same v0.6.0 pytest feedback in both arms. Provider totals count input and generated tokens on every request, including cached input. Wall time covers the agent and tools during the three assignments. Grading runs separately against saved submissions. [Task and independent grader](dotenv_lifecycle/README.md)

### Matched range-reader prototype

Both arms received the same short guide and the same native executable. The baseline returned raw ranges. The prototype could also replace identical lines at the same file offsets with recoverable references. All enrolled sessions used a frozen binary. The later version learned to recognize shifted lines and batch operands. This comparison isolates the prototype's reference mode from the cost of introducing a command.

In the intact second pair, raw reads used 848,925 provider tokens across 27 requests in 325 seconds. References used 1,035,169 across 32 requests in 387 seconds. The enabled agent used the reader 18 times but saw just one reference and never fetched it. Expanding that one span in its original shell result added an estimated 52 output tokens. Stage-specific request counts explain 160,295 of the 186,244 excess provider tokens at the enabled arm's observed stage averages. Average request size accounts for the other 25,949. The enabled agent made two failing full-suite runs and then repaired the code in the CI stage. The baseline agent's two CI-stage pytest runs passed. The agents also used different editing tools.

The first ordinary session completed. Its enrolled reference session was interrupted by the process supervisor during startup. The saved checkout was still pristine and no usage receipt survived. A fresh replacement was enrolled separately. The primary accounting keeps the interruption and its unknown provider usage. Replacement results are supplemental.
