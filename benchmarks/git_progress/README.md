# Git checkout progress in coding-agent tool results

Git's existing `GIT_PROGRESS_DELAY` environment variable can postpone the percentage meter on checkout. In a file-disjoint historical holdout, **50,858 local output tokens came from verified checkout-progress rows on commands that finished in under 10 seconds**. Extending the threshold to 30 seconds covered another 2,443 tokens. The main use case was an ordinary `git worktree add` in an agent shell.

| Whole command duration | Successful direct calls emitting progress | Rows in shell captures | Model-facing returns with matches | Matched rows | Tool-result tokens occupied by those rows |
|---|---:|---:|---:|---:|---:|
| Under 10 s | 82 | 6,185 | 78 | 3,394 | 50,858 |
| 10 s to under 30 s | 7 | 757 | 3 | 163 | 2,443 |
| At least 30 s | 1 | 126 | 0 | 0 | 0 |
| Total | 90 | 7,068 | 81 | 3,557 | 53,301 |

The 81 affected returns contained 158,963 tokens including shell metadata and any sibling results. Removing the matching progress rows left 105,662 tokens, a 33.5% reduction on those returns. The table measures a counterfactual deletion from the recorded tool result. The historical commands ran with their original environment. A 10-second delay could still remove early rows from a command that eventually runs for 20 seconds. The transcript lacks per-row timing for that estimate. The totals cover only complete commands below each threshold. Provider usage, cache behavior, response to fewer progress updates, and whole-task time require a live comparison.

## What the agent could still see

Of the 81 positive returns, 78 visibly included the final Git HEAD line and two more contained the worktree preparation line. The remaining polling result had no visible Git receipt after the progress rows were removed. All 81 included elapsed-time metadata. Fourteen were returned by polling a shell session. The captures lack command-start events for these 90 calls, so they establish terminal exposure and leave pre-completion polling frequency unresolved. On a long operation, an early percentage can be useful to an agent deciding whether to wait or interrupt.

The 203 ordinary direct Codex worktree-add invocations and four already-quiet direct invocations included three progress-producing failures. Those failures and explicit output controls are excluded from the estimate. One compound Git shell elsewhere in the holdout explicitly requested progress. A caller that wants the meter can set its own delay for that process. The native control belongs in the agent's process environment when delayed updates suit the task.

## Measurement

The selection and thresholds were frozen before inspecting the Git outcomes. The holdout contained 633 Codex and 186 Claude main or worker session files from a 90-day window ending 2026-12-03 07:37:20 UTC. It excluded all 112 files from the earlier discovery set and selected files of at least 8 KiB that had been inactive for at least 30 minutes. This is an operational sample from one environment. Across both samples the eligible holdout captures had zero repeated shell IDs or exact command/output pairs.

The extractor pairs a successful direct Git invocation with its first subsequent terminal tool return in Codex, or with the matching Bash tool-use ID in Claude. Matching requires the canonical local `Updating files: N% (n/N)` progress text from the actual shell capture. Each progress row may match at most once in a return. On this holdout every credited return had exactly one candidate shell and a distinct return ID. The public extractor accepts a single Git command, including global options and ordinary shell file redirection. All 90 qualifying invocations had this form, including one with a redirection. One malformed JSON event was skipped.

The token count is the difference in `o200k_base` length of the serialized tool-return text before and after deleting matched progress rows. All other return text and metadata stay in the measurement. A stricter matcher requiring each row's literal or JSON-escaped terminator found **3,555 rows and 53,275 tokens**. The two additional partial matches in the primary result came from exact row text without a matched terminator.

The broader scan found 223 Git shell captures with recognized percentage/count progress, all from the local checkout meter. The scan saw 219 in Codex and four in Claude. All four Claude results were compound Git scripts and contributed zero to the table. Across those four results, 201 checkout rows were visible, worth 3,005 local output tokens. A checkout on the local side of a clone, compound scripts, failures, remote transfer progress and status output from other commands are outside the primary estimate.

## Recheck on local sessions

Install `tiktoken`, `tree-sitter` and `tree-sitter-bash` in a benchmark environment. Supply a JSONL manifest with a local file path and a format of `codex` or `claude` per line. The extractor reads those files and prints aggregate counts. It never executes commands from the transcripts.

```sh
python benchmarks/git_progress/audit.py manifest.jsonl
python benchmarks/git_progress/audit.py manifest.jsonl --strict
```

[Aggregate receipt](holdout.json)

## Reproduce the Git behavior

The [Git fixture](fixture.py) uses a temporary repository, a slow checkout filter and a post-checkout hook. It checks the resulting branch, HEAD, tracked bytes, stdout, stderr and failing exit statuses. It covers stderr on a terminal and a pipe, ordinary worktree creation, quiet worktree creation, and an explicit checkout progress request. Run `python benchmarks/git_progress/fixture.py --help` for receipt output options. [Recorded 16-case panel](fixture-results.json)
