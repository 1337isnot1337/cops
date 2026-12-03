# Configured wheel release trial

Four fresh Codex sessions implement three cumulative release milestones against the
wheel 0.45.1 sdist. Each handles unpacking, packing and retagging in one
conversation, including read-only planning APIs, public CLI behavior, examples,
regression tests and backwards compatibility. The source includes three
**seeded** defects. None is attributed to an actual wheel release. Source, fixtures
and examples originate from the wheel project and its contributors.
[PyPA wheel 0.45.1](https://pypi.org/project/wheel/0.45.1/)

The baseline uses the COPS v0.7.1 pytest plugin. The candidate changes the handling
of failed subprocess status/stderr tuple assertions. Both sides receive identical
tools, permissions, stage prompts, staged editable tests and checkout. Each new
stage adds one test file to the existing checkout. Agents choose their own test
selection and when to run it. The cost of exposing diagnostics is included.

The published sdist requests custom pytest skip summaries with `-rsfE`. Both
reporters preserve those when requested, so unmodified wheel bypasses the compact
reporter. The enrolled fixture removes that one reporting option in both arms.
It also sets pytest's `pythonpath` to `src` to resolve the checkout.
The separate upstream grading panel uses the sdist's original pytest configuration.
The canary measures default-config bypass, configured faulty code and configured
working code under both reporters.

The order is base/tuple, then tuple/base. Model, effort, prompts, module bytes,
source snapshot, stage tests, grade, reporting code and CPU affinity are recorded
in the plan before the first provider call. The primary endpoint divides all
provider input and output tokens (including cached input) by independently correct
complete three-stage releases. An attempt succeeds only if all three saved
milestones pass. Interrupted assignments remain enrolled; costs lacking a provider
receipt stay unknown. No replacement calls are specified.

The grader uses independent generated wheels with different names, nested and
empty members, unusual permissions, repeated metadata tags and multiple inputs.
It checks Python APIs, real CLI subprocesses, pre-existing targets, file bytes,
build overrides, error cases and normal behavior. It also reruns the immutable
stage cases and 33 original library tests. The documentation check recognizes a
runnable `wheel COMMAND ... --dry-run` example, and the test check looks for
a new or changed test function covering preview behavior for each released command.
These last two mechanical checks do not establish the quality of the examples
or of contributed assertions.

## Observed results

All four fresh sessions passed all three independent grades. Each final submission
passed 15 independent behavior tests, the three immutable CLI regressions, and all
33 original library tests. Each milestone also passed the example and contributed
test checks. The untreated seeded checkout failed 4/4, 10/10 and 15/15 independent
behavior tests at the three milestones. A working reference passed every test.

| Matched session | Provider tokens | Cached input | Uncached input | Output | Requests | Written shell commands | Wall seconds |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 base | 486,726 | 456,192 | 21,508 | 9,026 | 22 | 41 | 224.77 |
| 1 tuple | 568,206 | 523,392 | 34,469 | 10,345 | 23 | 46 | 254.45 |
| 2 tuple | 513,153 | 464,896 | 39,245 | 9,012 | 22 | 50 | 227.59 |
| 2 base | 420,796 | 381,696 | 30,610 | 8,490 | 18 | 48 | 217.81 |

Provider tokens per correct release rose from **453,761 to 540,679.5 (+19.16%)**.
Mean wall time rose from 221.29 to 241.02 seconds (+8.91%). Every attempt has a
complete provider usage receipt. Initial request input was 10,640 tokens in three
sessions and 10,639 for the second tuple session.

**The candidate diagnostic appeared zero times.** The agents ran pytest 17 times.
Twelve invocations omitted `-q`. The five quiet invocations all came from the
second tuple session. Two of them failed in ordinary in-process pack tests, where
the pre-existing formatter already showed the project source line. None of the
agents reopened a compact failure log. The current configuration allows broad
upstream tests to expose other seeded defects before the associated brief arrives.
Three deliberately failing quiet canaries independently demonstrated the new
source line in the new format. Both reporters bypassed compact output for all
three when the sdist's custom pytest options were restored.

Across both pairs the candidate sessions used five more provider requests and
173,837 more provider tokens. Cached input increased by 150,400, uncached input by
21,596, and output by 1,841. The sums of all shell outputs were 27,933 and 28,137
local `o200k_base` tokens. The fresh-session differences include variation in
agent choices and provider caching. With zero displays of the additional tuple
diagnostic, this trial supplies no evidence that the diagnostic changed behavior.
[Full per-stage receipts](results.json)

## Reproduction

Use a Linux host with bubblewrap, Git, Python 3.14, pytest, the standalone Codex
0.173.0 binary, and the host's authorized Codex account. Obtain the exact wheel
archive pinned by the command below. Extract a second pristine copy to `$ORIGINAL`.
Use empty private destinations `$FIXTURE`, `$OUT`, and `$CANARY`.

```sh
python benchmarks/wheel_tuple_trial.py prepare --archive "$ARCHIVE" --fixture "$FIXTURE"
python benchmarks/wheel_tuple_canary.py --fixture "$FIXTURE" --fixed "$ORIGINAL" --out "$CANARY"
python benchmarks/wheel_tuple_trial.py plan --fixture "$FIXTURE" --out "$OUT"
python benchmarks/wheel_tuple_trial.py check --fixture "$FIXTURE" --out "$OUT"
taskset -c 0-3 python benchmarks/wheel_tuple_trial.py run --fixture "$FIXTURE" --out "$OUT"
python benchmarks/report_wheel_tuple.py --root "$OUT" --original "$ORIGINAL" --grades "$OUT/grades" --out "$OUT/report.json"
```

The report command also needs `tree-sitter` and `tree-sitter-bash`. Run enrollment
under a persistent supervisor, with `COPS_BENCH_CODEX` pointing at the installed
standalone Codex executable. Keep raw events, submissions and provider account
data private. The original package SHA-256 is
`661e1abd9198507b1409a20c02106d9670b2576e916d58f520316666abca6729`.

To check stage isolation and generate portable aggregates after enrollment, run
the following with a Python environment that also contains `tiktoken`.

```sh
python benchmarks/wheel_tuple_isolation.py --root "$OUT" --fixture "$FIXTURE" --out "$ISOLATION"
python benchmarks/wheel_tuple_summary.py --root "$OUT" --canaries "$CANARY/summary.json" --invariance "$ISOLATION/summary.json" --out results.json
```
