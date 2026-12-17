# A trained, paired python-dotenv release lifecycle

One pair starts from python-dotenv 1.0.1 at `d6c0b9638349a7dd605d60ee555ff60421c1a594`. The installed cops runtime is v0.4.0. A single ephemeral gpt-6.2-sol conversation, low effort, carries the work across practice and all three requests in each arm. The control runs first. The practice fixture seed is 5301. Each scored request has a 900-second timeout. Timing excludes grading and the separate copies saved for verification.

Both agents practice the same source-reading question on separate files before seeing the repository. The control demonstrates ordinary shell reads and the treatment demonstrates cops operations 11, 111 and 19. Correct practice requires the seeded answer and a successful shell call. The treatment also has to execute each practiced operation successfully. A second practice try is allowed. Scored briefs are identical across arms, including the request to use the practiced source reads where they fit. Both can batch operations, write scripts and use ordinary development tools. There is no command quota.

1. Implement and document atomic batch renaming in the public API and CLI.
2. Add a read-only planner with physical source-line evidence for CI review.
3. Build a multi-file CI command that consumes that plan and reports clean, pending and invalid migrations.

The driver installs the same byte-checked fixture after practice. It reveals the next maintenance request only after the previous turn is finished, keeping all prior code and conversation. Immutable snapshots are graded separately. The hidden checks exercise duplicate bindings, quote and whitespace preservation, simultaneous rename validation, line accounting, schema validation, ordered partial success, relative-path resolution and process exit codes.

Before model launch, the pristine upstream failed all 38 rename, 14 planner and 20 CI checks and passed the 149 original compatibility tests. A separate private reference implementation passed the three contract suites. For milestone checks use the 38 rename cases at every stage, add 14 planner cases from stage two onward, and add 20 integration cases at stage three. Run the same 149 immutable upstream tests at every stage. Report individual failures, added tests and docs separately. A full-workflow pass requires that all applicable feature and compatibility cases pass at all stages.

Report each phase's provider tokens, cache split, elapsed time, model tool calls, shell calls, and nested cops invocations. Count distinct written Bash commands separately when the trace analyzer is available. Keep practice and CLI startup costs explicit, and report the full training-inclusive totals. This is one matched comparison with control first. It was designed after the shorter pilot results.

Run from the benchmark checkout with the same isolated shell prerequisites as [the warm tests](../WARM_WORKFLOWS.md). The prepared upstream tree includes its pinned offline sh wheel and test configuration. COPS_BENCH_SOURCE points to a built v0.4.0 tree. The private output path must be new.

To prepare an equivalent fixture from a local upstream clone, export commit `d6c0b9638349a7dd605d60ee555ff60421c1a594` with `git archive` into an empty directory. Put the wheel `sh-2.2.2-py3-none-any.whl` in `.bench/` (SHA-256 `e0b15b4ae8ffcd399bc8ffddcbd770a43c7a70a24b16773fbb34c001ad5d52af`). Write the following `pytest.ini` and commit the fixture to a fresh local Git repository before handing it to the runner.

```ini
[pytest]
testpaths = tests
pythonpath = src .bench/sh-2.2.2-py3-none-any.whl
```

The plan hashes the entire fixture, including local Git metadata. Make every arm copy the same prepared directory. Two independently prepared repositories can have different plan hashes.


```bash
python3 benchmarks/dotenv_lifecycle.py --fixture /path/to/prepared-dotenv --seed 5301 --out /path/to/new/private-results
```

### Comparing two cops runtimes with an ordinary shell

Build both revisions with `make` in separate checkouts. Supply the same prepared fixture used above and a new private output directory. Register and check the full plan offline before starting the three model sessions.

```sh
args=(--old /path/to/old --candidate /path/to/candidate --fixture /path/to/fixture --out /path/to/new-results)
python3 benchmarks/compare_lifecycle.py plan "${args[@]}"
python3 benchmarks/compare_lifecycle.py check "${args[@]}"
python3 benchmarks/compare_lifecycle.py run "${args[@]}"
```

The default order is baseline, candidate, plain. To counterbalance a repetition, supply a new output directory and include `--order plain candidate baseline` in all three commands. The defaults reproduce the practice seed, model, effort and 900-second scored turn budget above. The two cops arms practice the same operations. Only the first scored brief adds the arm-specific suggestions for reading a definition and diagnosing pytest failures. The other two briefs give all arms the same optional batching cue.

The plan records the briefs, order, fixture, harness and SHA-256 hashes of both runtimes, including Python modules, native source and built plugins. Each arm starts a fresh conversation. The driver refuses to overwrite a started run. Per-turn usage, timing and the three gradeable snapshots are under `submissions/ARM/{control,treatment}/`, with `control` for the plain shell. Apply the milestone grading protocol above to every snapshot. A completed agent turn still requires independent correctness grading.

To explore the effect of practicing the new commands, include the optional fourth arm in `--order baseline candidate plain practiced`. It uses the candidate runtime and the same first-brief cue as the candidate arm, with a dedicated symbol and pytest exercise. Report this training intervention separately and include its practice tokens and time.

## Replaying the grader

The model run used runner revision `044bfb9`. The standalone verifier replays the original checks against a saved snapshot. Supply an untouched v1.0.1 repository for the upstream tests and a Python prefix containing `bin/python3`. The independent grading host used CPython 3.11.17, pytest 8.4.2, Click 8.1.8 and sh 2.4.0. Install these plus their dependencies into a separate local directory for the read-only dependency mount. The model's coding fixture used sh 2.2.2.

```bash
python3 benchmarks/dotenv_lifecycle/verify.py \
    --snapshot /path/to/sealed/control/milestone-3 --stage 3 \
    --upstream /path/to/python-dotenv-v1.0.1 --deps /path/to/test-dependencies \
    --python-prefix /path/to/cpython-3.11 --out /path/to/new/grade-receipts
```

The verifier saves individual JUnit receipts and full failure details. Inspect the added repository tests and documentation separately. Resolve new candidate test modules against the submission, then against pristine upstream in the same isolated environment to check which cases distinguish the change.

## Cold pytest output experiment

The four fresh conversations receive the three unmodified release briefs, with no practice or command suggestions. Their order is ordinary shell, compact pytest, compact pytest, ordinary shell. All four have the ordinary shell tool schema and the same filesystem permissions. A read-only Bubblewrap overlay on the system Python site-packages directory contains a receipt-only observer and the candidate modules. In the compact arms pytest also loads the opt-in reporting plugin. Each run checks both pytest entry points with `PYTHONPATH=src` before starting the conversation. Agents retain ordinary control over pytest arguments and can inspect their environment.

Pass the directory containing `cops_pytest_agent.py` and `cops_pytest.py` as the candidate (`src/` in this checkout). Supply the same prepared repository as above, an unused output directory, and the standalone Codex executable and account environment described in the warm-workflow guide.

```bash
args=(--fixture /path/to/prepared-dotenv --candidate src --out /path/to/private-results)
python3 benchmarks/pytest_lifecycle.py plan "${args[@]}"
python3 benchmarks/pytest_lifecycle.py check "${args[@]}"
python3 benchmarks/pytest_lifecycle.py run "${args[@]}"
python3 benchmarks/report_pytest_lifecycle.py --out /path/to/private-results \
  --upstream /path/to/pristine-dotenv --deps /path/to/grader-deps --python-prefix /path/to/python
```

The reporter uses `tree-sitter` and `tree-sitter-bash` for written Bash command counts and the independent grader described above. Its summary includes model requests, provider token components, test invocations observed by the plugin, sessions selecting the compact reporter, output signatures observed in completed shell items, and stage correctness. The selected-reporter flag is recorded at session start. A session can still replay its ordinary output later. Ambiguous shell item outputs are counted separately. Completed pytest sessions that disable all plugins cannot emit observation receipts. A preflight is excluded from model timing and pytest counts.

An optional `--panel uniform` on the reporting command evaluates the entire four-arm set again in `grades-uniform/` and `summary-uniform.json`. Both reports record grading times, priority and CPU affinity. Keep the original panel in the primary results.

## Stateful source reads

Two independent pairs receive the same three release briefs, checked-out files, pytest feedback, shell permissions, and short reader instructions. Each session starts cold. The ordinary reader returns raw text. The other mode can replace previously shown text with a reference and can recover the original bytes after edits. The experiment compares the output modes of the same native binary. Both arms can use their usual shell commands and batch reads. The enrolled order is raw, references, references, raw.

Prepare the same pinned checkout and held-out grader as above, a native `cops-read` executable, a directory containing the stable pytest modules, and an unused private results directory. Keep the three source inputs fixed across enrollment. This runner uses the existing host-local Codex login and the isolation settings from the cold pytest experiment.

```bash
args=(--fixture /path/to/prepared-dotenv --candidate /path/to/pytest-modules
      --reader /path/to/cops-read --out /path/to/private-results)
python3 benchmarks/source_refs_lifecycle.py plan "${args[@]}"
python3 benchmarks/source_refs_lifecycle.py preflight "${args[@]}"
python3 benchmarks/source_refs_lifecycle.py run "${args[@]}"
python3 benchmarks/report_source_refs.py --out /path/to/private-results \
  --upstream /path/to/pristine-dotenv --deps /path/to/grader-deps --python-prefix /path/to/python
```

The preflight checks both pytest entry points, byte-exact first reads, and historical expansion of a repeated range. It clears its temporary source state before every model run. The reporter requires `tree-sitter`, `tree-sitter-bash`, and `tiktoken`. Run it after the sessions finish, at ordinary process priority. It scores all saved stages independently. A source marker must appear in completed shell output and resolve against retained state to count. Numbered marker lines have their own count. Only bare marker lines enter the reconstructed-output estimate. Provider usage comes from the app-server receipts. Raw stdout, model transcripts, saved source chunks and repository snapshots stay in the private results directory.

For long enrollments, start the runner under a persistent user service and give it the existing host-local account and executable paths. On a systemd host with the variables above configured in the calling shell:

```bash
systemd-run --user --collect --unit=cops-source-trial --working-directory="$PWD" \
  --setenv="CODEX_HOME=$CODEX_HOME" --setenv="COPS_BENCH_CODEX=$COPS_BENCH_CODEX" \
  /usr/bin/python3 -u benchmarks/source_refs_lifecycle.py run "${args[@]}"
```

`run --arm 1-plain` launches just the next registered slot. On restart the runner checks the frozen artifacts and continues with the first unstarted directory, preserving every interrupted enrollment. The reporter grades any durable snapshots of interrupted sessions and records the last cumulative usage receipt as a lower bound. An absent usage receipt leaves total cost unknown.
