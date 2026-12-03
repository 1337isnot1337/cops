# A three-milestone CI dependency audit for PyPA packaging

This study compares ordinary pytest with the installed COPS v0.9.0 pytest entry point across a sustained Python maintenance task. An agent starts with the complete **packaging 24.2** upstream tree and receives three briefs in the same session. The proposed feature is specific to this benchmark. It introduces target matching for PEP 508 markers, a release-tooling report, and a JSON command line. The upstream project has not been asked to adopt it. [Upstream source pin](https://github.com/pypa/packaging/tree/d8e3b31b734926ebbcaff654279f6855a73e052f) [Stage 1](1.txt) [Stage 2](2.txt) [Stage 3](3.txt)

## Enrollment design

| Decision | Registered setting |
| --- | --- |
| Arms | Ordinary shell and stock pytest in both. Only treatment installs the released COPS pytest wheel and sets `COPS_PYTEST=1`. |
| Attempts | Four fresh sessions in two counterbalanced pairs. Order is `1-shell`, `1-cops`, `2-cops`, `2-shell`. No practice, replacement or automatic retries. |
| Client | GPT-6.2 Sol, low effort, same ordinary tool schema, same three briefs and CPU affinity 0–3. |
| Stop conditions | 600 seconds per milestone, at most three milestones per session. Stop the app-server on the first observed receipt reaching 64 increasing usage updates or 1,000,000 cumulative input plus output tokens in an attempt. |
| Primary measurement | Full provider input plus output per independently correct three-stage release, alongside success count, paired differences, cached/uncached input, output, observed requests, shell calls, pytest usage and wall time. |
| Grading | Grade the immutable snapshot after each stage against that stage's cumulative independent behavior panel. Grade authored tests and documentation with the separately frozen rubric. Retain every incomplete or failed attempt in accounting. |

The attempt marker is created before starting a client. A file lock enforces order and one enrollment per ID. The existing runner flushes its app-server event stream and fsyncs usage and terminal-turn events. The study persists the assigned thread ID before its first turn, then records each boundary crossing and snapshot. Usage can arrive after a request has been issued. The stop thresholds bound action on reported usage; a disconnect or an in-flight response can leave the final billed quantity unknown. Sum surviving cumulative receipts once per attempted thread as lower bounds and keep missing costs unknown.

## Offline qualification

The starting Git tree matches upstream exactly. A new local repository contains that tree, one commit and no remote. Each arm imports `packaging` from `/work/src`, runs the original Python project configuration and sees the same standard tools. The isolation check found no COPS command executable or private grader path. The two installed system copies of packaging and five mounted Python wheel archives contained no implementation of the new module. The final shared dependency installation contains no direct-URL metadata referring to the source host.

A genuine Codex client in each arm sent its first request to a loopback mock. A scripted response made the genuine shell tool execute the same pytest command in each arm. All 11 selected tests passed. Stock pytest produced its ordinary result and treatment activated the entry point. The tool schema matched exactly. The startup input contained a client-generated six-character temporary-directory suffix in each arm's permission description. The verifier accepts only this specific difference, checks every other input byte after normalization and reports the raw JSON token difference. Model usage supplied by the mock is synthetic. [Schema probe](schema_probe.py)

The public upstream release had 26,921 tests in this environment. Both arms selected identical node IDs and returned identical statuses and failure counts on the ordinary, quiet, coverage-driver, newly failing and repaired commands. The natural command choices below come from the checkout's tests and its Nox invocation. They are local controls; agents remain free to select their own commands during enrollment.

| Command selection | Cases | Failures | Stock output tokens | COPS output tokens | Stock seconds | COPS seconds |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Ordinary marker tests | 2,225 | 0 | 342 | 4 | 1.39 | 1.99 |
| Quiet requirements tests | 5,286 | 0 | 535 | 4 | 5.20 | 5.15 |
| Nox coverage step on markers | 2,225 | 0 | 342 | 4 | 1.71 | 2.02 |
| Entire upstream suite | 26,921 | 0 | 3,706 | 22 | 17.56 | 16.70 |
| New API regression before repair | 7 | 7 | 1,506 | 97 | 0.63 | 0.57 |
| Same regression after repair | 7 | 0 | 121 | 3 | 0.57 | 0.63 |

[Full results and registration fingerprints](results.json)

The wall measurements include the isolated local shell startup. The full original suite was run once per arm, and other rows show medians of three launches per arm. Output counts use o200k on the combined, untruncated stdout/stderr captured through a pipe. Actual agent tools can truncate large outputs and can recover full pytest logs. These figures do not establish a provider-token saving or predict which tests a model will run.

| Reference checkpoint | Independent stage 1 | Independent stages 1–2 | Independent stages 1–3 |
| --- | ---: | ---: | ---: |
| Original packaging 24.2 | 0/7 | 0/12 | 0/33 |
| After reference stage 1 | 7/7 | 7/12 | 7/33 |
| After reference stage 2 | 7/7 | 12/12 | 12/33 |
| After reference stage 3 | 7/7 | 12/12 | 33/33 |

The independent assessor received only the three pinned briefs, upstream pin and stage boundaries. The briefs were written before the calibration implementation and committed on their own before blind grading or enrollment. The independent grader and rubric are fingerprinted in the manifest and withheld from agent workspaces. All 12 checkpoint–panel combinations were verified using source-only copies in isolated grading shells. The author's separate 27 calibration checks also isolated each stage, and the final reference passed all 26,921 original tests plus three authored regressions. [Local preflight](preflight.py) [Grading wrapper](grade_checkpoint.py)

Tomli's pinned contributor workflow uses unittest. Tomlkit specifies pytest 7, below the COPS wheel's minimum pytest 8. We also rejected reproducing packaging's released Android-tag and lock-marker features after detecting complete implementations in the mounted system and vendored wheels. The new contract uses packaging's existing public marker/requirement machinery without exposing a ready-made implementation.

## Rerun the offline controls

Use an existing clone of PyPA packaging containing `d8e3b31b734926ebbcaff654279f6855a73e052f`, a Linux stand-alone Codex client with the benchmark's bubblewrap support, Python 3.14 and pytest 9.2.0 for the sandbox, plus a driver Python with tiktoken. Run from this directory. Set `state` to a new private path for this run and `upstream` to the public upstream clone.

```sh
mkdir -p "$state/dependencies"
python -m pip download --only-binary=:all: --no-deps -d "$state/dependencies" pretend==1.0.9 coverage==7.13.5
python preflight.py --upstream "$upstream" --release-wheel "$release_wheel" --dependency-wheels "$state/dependencies" --out "$state/prepared"
python schema_probe.py --prepared "$state/prepared" --out "$state/schema"
python test_budget.py
```

The downloaded COPS v0.9.0 asset has SHA-256 `0b37901f01ad349d5026ffea50caf3696a044e86f3e1afc88d9695ca5f105afa`. A preliminary deterministic rebuild from the same tag had SHA-256 `3e9afc29412bb18a31981902e6a50a80de878ff6d7cb15568aab4c6fa1addb48`. The eight ZIP members are byte-identical, including RECORD, all Python modules and the entry-point declaration. ZIP timestamps differ. The final preflight and enrollment manifest use the exact released artifact. [Released wheel](https://github.com/1337isnot1337/cops/releases/download/v0.9.0/cops_pytest_agent-0.9.0-py3-none-any.whl)

The coordinator's `harness.py manifest` command freezes the fixture, runtime files, sealed grader, rubric, scripts and limits. `check`, `smoke`, and `budget_probe.py` operate without a provider. The smoke uses four local scripted agents and verifies twelve distinct milestone snapshots. A separate real-client mock set a one-response threshold and verified that its partial receipt survived termination. Only an explicit `harness.py run --arm ID` enrolls a paid attempt. Use the authenticated store on the host that authorized it. The agent shell gets the restricted environment, and the private harness keeps grader and reference materials outside the checkout. [Harness](harness.py) [Receipt-boundary control](budget_probe.py)

## Scoring a registered run

Use the accounting helper from commit `98a1ee7fbb51e11c9dc426c9ef4385e7055eee56`. The reporter checks its file digest. Set `run` to the private enrollment directory.

```sh
git show 98a1ee7fbb51e11c9dc426c9ef4385e7055eee56:benchmarks/attempt_usage.py > "$state/attempt_usage.py"
COPS_ATTEMPT_HELPER="$state/attempt_usage.py" python -B test_report.py
python -B report.py --manifest "$run/plan.json" --submissions "$run/submissions" \
  --grades "$run/independent" --reviews "$run/review" --usage-helper "$state/attempt_usage.py"
```

Each milestone needs all held-out cases to pass and an independent review confirming the submitted tests and documentation. Each behavioral receipt must match the frozen grader and submitted snapshot. The release succeeds when all three milestones pass. Group cost includes every enrolled attempt, including failed releases. The denominator counts independently correct releases. A zero denominator or an unresolved judgment leaves the ratio undefined.

The reporter sums the latest durable usage once per attempt, reconciling it with stage deltas. Partial usage has an open upper bound. Pending sessions and missing receipts are visible in the output. Each stage lists its observed tokens, shell calls, tool calls, completed pytest runs and elapsed seconds. The attempt’s final wall time includes runner startup and teardown. Paired token differences require two independently correct releases and exact usage. [Accounting reporter](report.py)

## Four completed agent runs

The stock shell used **609,726.5 tokens per correct release**. COPS used **655,575**, an increase of **45,848.5 tokens (+7.52%)**, and took **14.20 seconds longer** per correct release. Each group produced two independently correct releases. Each release required three maintenance milestones in one persistent conversation. With two matched pairs on one package, these measurements describe this task and model.

| Pair and arm | Provider input | Cached input¹ | Provider output | Total tokens | Steps² | Shell calls | All tool calls | Pytest runs | Wall seconds |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 shell | 697,897 | 636,032 | 9,442 | 707,339 | 30 | 33 | 44 | 7 | 254.97 |
| 1 COPS | 822,102 | 758,400 | 9,839 | 831,941 | 36 | 32 | 42 | 9 | 272.06 |
| 2 COPS | 471,527 | 435,328 | 7,682 | 479,209 | 25 | 17 | 26 | 6 | 210.89 |
| 2 shell | 505,444 | 465,408 | 6,670 | 512,114 | 24 | 15 | 22 | 4 | 199.57 |

¹ Input includes cached and uncached tokens. Total is input plus output. ² One step is an increasing cumulative provider-usage receipt. We deduplicated unchanged receipts and checked each arm’s count and final usage against the independent stop monitor. All four attempts reconciled exactly.

Pair 1 cost **124,602 more tokens** with COPS. Pair 2 cost **32,905 fewer**. Across both pairs the increase of 91,697 comprises **92,288 additional cached input tokens**, **2,000 fewer uncached input tokens**, and **1,409 additional generated tokens**. Average wall time rose from 227.27 to 241.47 seconds. Billing rates and invoice amounts were outside the measurement.

In Pair 1, COPS used 36 steps for 42 shell or edit actions; stock used 30 steps for 44 actions. COPS had 468 fewer tokens per step overall but a higher mean within each milestone, as more of its steps occurred early. Its actions were spread across more intervals, including two additional intervals with no new action. [Event-level reconciliation and per-step break-even across packaging and wheel](STEP_COSTS.md)

### Shell output, repeated checks and steps

The following cells list stages 1, 2 and 3 in order. The autoload column counts test commands explicitly setting `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`. The duplicate column counts extra executions of a previously selected set of pytest node IDs within the same stage.

| Arm | Provider steps | Shell calls | Pytest runs | Compact replies | Autoload disabled | Duplicate selections | Provider tokens |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 shell | 9 / 7 / 14 | 10 / 7 / 16 | 1 / 2 / 4 | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 1 | 134,490 / 153,098 / 419,751 |
| 1 COPS | 16 / 9 / 11 | 16 / 6 / 10 | 4 / 2 / 3 | 2 / 0 / 0 | 2 / 2 / 3 | 2 / 0 / 0 | 268,620 / 216,048 / 347,273 |
| 2 COPS | 9 / 8 / 8 | 7 / 4 / 6 | 2 / 2 / 2 | 2 / 2 / 2 | 0 / 0 / 0 | 0 / 0 / 0 | 127,180 / 158,774 / 193,255 |
| 2 shell | 7 / 8 / 9 | 5 / 4 / 6 | 1 / 1 / 2 | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 | 101,451 / 173,426 / 237,237 |

Pair 1's COPS arm received compact results on its first two runs, then disabled autoload on its remaining seven. Within the first milestone it ran the same selection of 26,924 tests twice (selection digest prefix `dc205a2c`) and the same 7,514 tests twice (`7f7b1852`). Each selection got one compact and one stock run. A separate `tail -8` of a stock log showed a `PytestRemovedIn10Warning` message and the elapsed test summary. The shell arm also repeated a selection, running its final 26,945-case selection (`28474b14`) twice, once under coverage. A matching selection identifies the same ordered node IDs. Files or coverage settings may differ.

Pair 2's COPS arm received compact results on all six runs. Its shell control disabled warning summaries twice using `--disable-warnings`. Neither arm in this pair repeated a selection hash. Across both COPS releases, 8 of 15 pytest sessions produced compact output. The agent sessions received zero tokens of guidance about the reporter.

| Observed quantity | Shell, two releases | COPS, two releases |
| --- | ---: | ---: |
| Captured shell output, local tokens | 24,213 | 17,069 |
| Portion from shells launching pytest, local tokens | 7,085 | 1,024 |
| Elapsed pytest time, sum of neutral observer receipts | 142.81 s | 125.37 s |
| Provider usage steps | 54 | 61 |
| Total provider tokens | 1,219,453 | 1,311,150 |

Shell output is the app-server’s captured stdout/stderr, tokenized once per completed shell item with `o200k_base`. Some pytest invocations shared a shell with other commands or redirected output to files. The pytest row includes other output in those same shell items. These counts describe recorded tool bytes and exclude repeated model inputs and provider framing. The seven-step increase and the higher cached-input total quantify the direction of the loss. The effect of changing any one reply on subsequent agent decisions remains unknown.

### Cost of an optional warning headline

Four compact passing runs returned six warnings and a saved-log path. The agents opened none of those logs. A later stock-log read in pair 1 showed the pytest warning about passing a non-Collection iterable to `parametrize`. Adding that warning’s first line to the four recorded shell outputs costs exactly 20 `o200k_base` tokens each. The runs had 28, 18, 10 and 2 usage steps remaining at command completion. Keeping the same trajectory and retaining each added line in every subsequent input would add **1,160 input tokens**. Counting from the earliest streamed output gives **1,200**. Excluding the first subsequent receipt in case its request was already in flight gives **1,080**. The recording contains shell output events and no context-compaction events. Exact prompt delivery, retention and cache reuse are unknown. This sensitivity assigns zero avoided requests. An opt-in mode can convey the warning to agents that need it while preserving the measured default cost for other sessions.

### Verification and reproduction

All twelve checkpoints passed their frozen cumulative panels of 7, 12 and 33 behavior checks, and the separate submitted-test and documentation reviews. The independent reviewer also ran all four documented CLI examples. As an additional control, each checkpoint’s submitted source passed all 7,511 cases in pristine upstream `tests/test_markers.py` and `tests/test_requirements.py`, with matching checkpoint digests and exit status zero.

The full aggregate includes the preregistration hash, runner and brief hashes, independent grader and rubric hashes, exact provider components, selection digests, per-stage wall and pytest times, and upstream control counts. Holders of the private receipt and submission directories can verify the recorded aggregates with the provided analysis commands. The public briefs, isolated harness, local controls and reference patches support independent reruns. [Machine-readable results](trial.json)

With the private run directory and accounting helper from the scoring procedure, run the secondary checks using a Python environment with `tiktoken`, `tree-sitter` and `tree-sitter-bash`. It verifies every completed shell count, the number of observed pytest sessions, and the per-arm usage step totals before emitting aggregate data.

```sh
python -B diagnostics.py --run "$run" --usage-helper "$state/attempt_usage.py"
```

## Prospective documentation fixture

Three of the four enrolled agents ran Sphinx in stage one. Their commands exited before testing an example because the base environment lacked a documentation extension declared in upstream `docs/requirements.txt`. Two agents invoked the standard-library doctest runner in their next request. The third combined dependency inspection with other work. One of these agents also attempted Ruff in the same request as Sphinx. [Replay results](docs-runtime.json)

For a new study on the same Linux/Python 3.14 system fixture, populate a local wheelhouse and add `--docs-wheels "$state/doc-wheels"` to the preflight command above. Use a new `--out` directory and register its manifest before enrollment. The 15-wheel supplement assumes the measured system stack, including Sphinx 9.1.0 and Furo 2025.12.19. The offline installer verifies every supplied wheel hash, installs identical doc dependencies in both overlays, and gives each session a fresh writable cache in its private temporary filesystem. The original enrolled fixture used the base environment.

```sh
python -m pip download --only-binary=:all: --no-deps --require-hashes \
  -r docs-requirements.txt -d "$state/doc-wheels"
```

Preflight runs the real Sphinx doctest builder against pristine upstream and a separate copy containing a deliberately incorrect example. In replays on the three submitted stage-one snapshots, the prospective fixture ran 232, 233 and 232 examples. All three incorrect-example controls returned status 1. The agent commands allowed warnings and returned 0 after two remote inventory warnings. Upstream nox also passes `-W`. Adding that flag to the replayed command returned 1 for the inventory warnings even though every example passed.

Running the full Sphinx checks increased command output to 883 tokens per call, versus 298–299 tokens for the recorded extension error. These are diagnostic and coverage improvements. The provider-token cost of a fresh agent using this fixture remains unmeasured.
