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
