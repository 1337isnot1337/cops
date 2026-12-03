# Check feedback after a Click edit

Four fresh agents repaired the same two synthetic regressions in a Click 8.2.1 conditional atomic-output release candidate. The task, native runner, visible check, pytest modules, shell tools and starting files were identical. Both groups could run the installed `atomic-check` command. In the hook group a successful first-class edit to Click source also ran that check and returned its result to the model. The prompt asked the agent to verify the repair. It allowed the agent to choose how.

| Per correct repair | Ordinary tools | Post-edit feedback |
|---|---:|---:|
| Provider tokens | 93,141 | 107,590.5 |
| Active seconds | 21.61 | 25.48 |
| Provider requests | 6 | 7 |
| Correct repairs | 2/2 | 2/2 |

Both feedback runs received `atomic-check ok 28` from one multi-file edit and then manually reran the same 28 tests on unchanged source. One also repeated them using direct pytest. One ordinary run subsequently tried a broader full suite, first encountering a collection error and then passing. All four final submissions passed 11 independent behavior checks, the 28 focused cases and 739 upstream tests. The original upstream suite also reported 21 skips and one expected failure.

One matched pair spent 34,557 more provider tokens with feedback, while the other spent 5,658 fewer. Across both pairs, feedback consumed 29,696 more cached-input tokens, 755 fewer uncached-input tokens and 42 fewer output tokens. The campaign used short repairs and two pairs. First-request inputs were 10,532, 10,532, 10,534 and 10,532 tokens in enrollment order. Both arms could inspect the underlying check and the active system hook configuration.

[Results, exact check commands, source hashes and grading receipts](results.json) · [Repair brief](brief.txt) · [Longer comparison design](LONG_STUDY.md)

## Reproduce

The upstream source distribution is pinned by SHA-256 in the existing Click benchmark. The patch adds the earlier graded conditional-atomic candidate and two seeded faults. The Python source retains the upstream license and copyright. [Click 8.2.1](https://github.com/pallets/click/tree/8.2.1) · [Upstream BSD license](UPSTREAM-LICENSE)

Use the registered harness commit `ccda4fc` for the original plan and its first-pass analysis. The subsequent reporter corrects the spelling of positive receipts and separates actual check invocations from tool-discovery text. To reproduce the runtime, use the v0.7.0 pytest modules and build the native hook from commit `76d2d26`. Run from the corresponding cops checkout with a host-local, already authenticated standalone Codex app-server. The offline transport test uses an empty account and a loopback model stub.

```bash
python3 benchmarks/agent_click_task.py --prepare
python3 benchmarks/edit_feedback_trial.py prepare --fixture /path/to/fixture \
  --archive "$HOME/.cache/cops-benchmark/click-8.2.1.tar.gz"
cp -a /path/to/fixture /path/to/fixed
git -C /path/to/fixed apply "$PWD/benchmarks/edit_feedback/control-fix.patch"
python3 benchmarks/edit_feedback_smoke.py --fixture /path/to/fixture --fixed /path/to/fixed \
  --hook /path/to/cops-after-edit --out /path/to/unused-offline-evidence
args=(--fixture /path/to/fixture --hook /path/to/cops-after-edit --out /path/to/unused-private-results)
python3 benchmarks/edit_feedback_trial.py plan "${args[@]}"
python3 benchmarks/edit_feedback_trial.py check "${args[@]}"
systemd-run --user --collect --unit=cops-edit-feedback --working-directory="$PWD" \
  --setenv="CODEX_HOME=$CODEX_HOME" --setenv="COPS_BENCH_CODEX=$COPS_BENCH_CODEX" \
  /usr/bin/taskset -c 0-3 /usr/bin/python3 -u benchmarks/edit_feedback_trial.py run "${args[@]}"
```

After all four sessions finish, grade each saved submission against an untouched unpacked Click 8.2.1 distribution. The reporter uses tree-sitter, tree-sitter-bash and tiktoken. Choose available CPU sets on the reproduction host.

```bash
taskset -c 4-7 python3 benchmarks/report_edit_feedback.py --out /path/to/unused-private-results \
  --upstream /path/to/pristine-click-8.2.1
```

The check invoked by the managed hook runs the edited code in a separate, network-isolated Bubblewrap mount namespace. All model and grader processes use their own snapshot or fixed source mounts. The published receipt hashes identify the verification evidence without distributing model transcripts or local account data.
