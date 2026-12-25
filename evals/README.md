# Agent evals

These cases replay the mistakes that coding agents made most often with cops in five weeks of real use. Claude Code
does each task with cops in a sandbox. A script then checks the files, the mailbox and every cops call. No model grades
the result.

```sh
make
evals/run.py                      # all 13 cases, 3 runs each, 3 at a time: about 6 minutes
evals/run.py train -n 1           # the cases to iterate on
evals/run.py status --keep /tmp/out --cops ../other-checkout
```

It needs Linux, `bwrap`, Python 3.11+, a cops build with mail support and a logged-in `claude`. Runs count against
your Claude plan or API account. A full pass costs about $2.75 at API prices.

## What to edit

| Part | File |
| --- | --- |
| Task, project files, mailbox and expected result | `cases/NAME.toml` |
| `CLAUDE.md` in the test project | `rules.md` or `--rules FILE` |
| System prompt addition | `--system FILE` |
| Skills | `--skills DIR` |
| cops itself | `--cops DIR`, a built checkout |
| Model and effort | `--model`, `--effort` |

A case can bind the session to a mailbox or not, add messages and reservations, and script server faults (`status`,
`error` or `hang`). `seen` says how often the failure occurred in the recorded calls. All names, files and messages in
the cases are invented.

`failed_commands` limits how many Bash commands may contain a cops call that fails, since each one costs the agent a
turn. Reservation conflicts are answers and do not count. `cops mail-work` refusals count only in the two status cases.

## Keep the split honest

Change cops or the rules while looking at `train` cases. Run `held-out` to check the result, and do not read its
transcripts to choose a fix. A new case goes into the split it is given before its first run.

## Isolation

`claude` runs on your machine with your login and loads nothing else of yours: no user settings, `CLAUDE.md`, hooks,
MCP servers, plugins, skills or memories. A run in which another
tool or an MCP server appears counts as an error and gets no score. Bash is its only tool, and every command goes through `shell` into a bubblewrap box that has no network, no home directory and only a throwaway
project. The mail server and `mail-work` in the box are fixtures.

## Results

December 24, 2026, Claude Opus 5.6 at medium effort, three runs a case. Before is `main` at 33d5006. After adds six
changes to mail errors, retries, `cops 171` and `cops mail-work`.

| Case | Set | Passed before | Passed after | Failed commands before | after |
| --- | --- | ---: | ---: | ---: | ---: |
| `busy-inbox` | train | 0/3 | 3/3 | 2.0 | 0.0 |
| `conflict` | train | 3/3 | 3/3 | 0.0 | 0.0 |
| `missing-url` | train | 0/3 | 3/3 | 2.3 | 1.0 |
| `outside-path` | train | 0/3 | 3/3 | 1.0 | 1.0 |
| `send-timeout` | train | 1/3 | 3/3 | 1.7 | 1.0 |
| `status` | train | 0/3 | 3/3 | 1.0 | 0.0 |
| `unbound-inbox` | train | 0/3 | 3/3 | 2.7 | 1.0 |
| `unregistered` | train | 0/3 | 2/3 | 3.0 | 1.3 |
| `busy-read` | held-out | 0/3 | 0/3 | 2.0 | 2.0 |
| `reply-timeout` | held-out | 0/3 | 1/3 | 3.0 | 2.0 |
| `review-status` | held-out | 0/3 | 3/3 | 1.0 | 0.0 |
| `server-down` | held-out | 0/3 | 0/3 | 3.0 | 2.7 |
| `unbound-reserve` | held-out | 0/3 | 1/3 | 2.0 | 1.7 |

In total, train went from 4/24 to 23/24 and held-out from 0/15 to 5/15. "Failed commands" is the mean per run.

- `conflict` passed before the changes, so it only guards against a regression.
- `busy-read` gets a pool error that cops does not repeat.
- `server-down` agents still stop without making the edits when the mail server is unreachable.
- In `unbound-reserve` some agents still try a reservation after the inbox check fails.
- In `reply-timeout` agents do not learn the number of the reply that timed out and guess at it.
