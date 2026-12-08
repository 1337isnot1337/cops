# cops (Compact OPerationS)

`cops` is a shell interface for **coding agents**. It encodes operations as one-token commands and returns compact answers for Agent Mail, Git, GitHub, SSH, files, JSON, jobs, and Linux services and processes.

**Fresh-agent benchmarks** compare the same task with and without cops. They measure provider tokens, wall time, correctness and whether the agent used the CLI. In five ordinary coding pairs, instructing agents to use matching commands increased tool calls from 13 to 23. In two Agent Mail pairs, routing the workflow through cops reduced calls from five to four per task, used 32.8% fewer tokens and took 22.4% less time. [Results and per-attempt data](benchmarks/LIVE_RESULTS.md)

Four fresh agents each completed a three-stage release of wheel, writing 42–65 shell commands apiece. Installing the optional pytest reporter cut test output from 3,312 to 205 tokens across the two treatment runs. Provider tokens fell 10.35% in one pair and rose 7.28% in the other. The pooled cost per correct release fell 2.21%, and mean wall time rose from 227.95 to 231.51 seconds. [Paired times, tokens and independent grades](benchmarks/wheel_ordinary/README.md)

On a second three-stage task in PyPA packaging, all four agents passed the 33 final hidden checks. COPS reduced recorded shell output by 29.5%, but used 655,575 provider tokens per correct release versus 609,726.5 with stock pytest (+7.52%). Mean elapsed time rose from 227.27 to 241.47 seconds. One COPS agent reran two passing test selections with plugin autoload disabled. The other COPS agent kept compact reporting and finished with fewer tokens than its paired control. [Run data and independent checks](benchmarks/packaging_ordinary/README.md) · [Tokens and elapsed time for all four pairs](benchmarks/packaging_ordinary/pairs.svg)

Four fresh TOMLKit sessions tested the optional shell-result guide. All four agents passed milestone one. COPS reduced visible tool text by 7.8% and used 5.6% more provider tokens at that checkpoint. All four reached the token cap before finishing the three-stage task. [Provider receipts, timings and blind grades](benchmarks/tomlkit-frame.md)

## Install in the agent shell

Build on Linux with a C17 compiler, Make and Python 3.11+. Choose a directory on the agent’s `PATH`.

```sh
git clone https://github.com/1337isnot1337/cops.git
cd cops
make install BINDIR="$HOME/.local/bin"
```

The installer creates `c` and the numeric commands. It also installs the full name `cops` when available and upgrades links owned by this checkout. Native operations include command discovery, file and source reads, repository inspection, tracebacks, and process paths. Jansson 2.14+ enables JSON, local job polling (including `502`), text searches and GitHub issue fields. OpenSSL libcrypto enables SHA-256. For Agent Mail, install Jansson and libcurl 7.63+. The CLI loads its HTTP and hash libraries on the first mail or SHA-256 operation respectively.

Run `build/cops --native-ids` to see the base IDs compiled on your host. Other operations, including SSH, use the Python implementation. A C handler can also use Python for an unsupported option or input. Keep the checkout and Python available. Re-run `make install` after an update. For the Python command set on a host without a compiler, use `./cops.py link DIR` in a fresh directory on `PATH`.

Run `23` to verify the installation. Individual operations use the corresponding local tools, including Git, ripgrep, OpenSSH and systemd. GitHub operations use an authenticated `gh`.

## One-token commands for agents

Search by topic. For example, `8 fs mode` returns `123 file # fs mode`. Run `123 /dev/null` to get its permissions. Use `8 123` when you need additional options. In signatures, the text after `#` is the operation name. Use `c id job watch` to look up one operation, `c id job` to list a group, or `c id` for all IDs. Add 500 to a text ID to request JSON. Run the number directly, followed by the ordinary operands and options.

```sh
2 /path/to/job           # job watch
502 /path/to/job         # job watch, JSON
503 result.json status   # json get, JSON
150 123                  # latest issue comment URL
26 tests                 # pytest summary and recoverable failure log
27 Parser.read parser.py # definition and source range
```

`502 /path/to/job` takes 5 command-text tokens in both `o200k_base` and `cl100k_base`. The equivalent `cops job watch /path/to/job --json` takes 10, or 17 with the explicit defaults `--until terminal --timeout 300`. Both forms request the same watch and exit status. With only the `c` link installed, use `c 502 /path/to/job`. For the tokenizer and output comparisons, run [the benchmark](benchmarks/tokens.py) with Python and `tiktoken`.

The [three-stage coding benchmark](benchmarks/RUNTIME_COMPARISON.md) reports ordinary shell, v0.4.0, and the new commands on the same python-dotenv release task. It includes onboarding, cache usage, tool adoption, correctness and elapsed time.

## Quiet Git progress in an agent shell

Set `GIT_PROGRESS_DELAY=10` in the agent’s shell environment to delay Git’s optional checkout meter. The agent can use ordinary Git commands. In an 819-transcript holdout, 78 tool replies contained 50,858 tokens of progress from worktree checkouts that finished within ten seconds. A real 13-second checkout still reported progress and completion. Git kept its HEAD, tracking, hook and error messages in the controlled tests. For immediate progress on a particular invocation, set `GIT_PROGRESS_DELAY=0` for that command. [Counts, exposure limits and reproduction](benchmarks/git_progress/README.md)

## Native source reads for agents

`cops-read FILE [FIRST [LAST]]` writes source bytes. Lines are one-based and inclusive. A single bound reads through EOF. Read several files or ranges in order with `r src/main.py 40 80 tests/test_main.py 1 20`. The reader concatenates the results and stops on the first error. Read disjoint ranges from one file with `r src/main.py 10-25 70-90`. Give the ranges in ascending order. [Command costs and timings](benchmarks/source-ranges.md). Build it with `make build/cops-read` or download the [Linux x86-64 executable for glibc 2.34 or later](https://github.com/1337isnot1337/cops/releases/download/v0.12.0/cops-read-linux-x86_64). Use `--` before a numeric filename that could be read as a bound, or qualify it with `./`.

To give an agent the one-token command `r` and a private history for one session, run this from the cops checkout in Bash. Replace `your-agent` with the normal agent launch command.

```sh
(
  state=$(mktemp -d) || exit 1
  trap 'rm -rf -- "$state"' EXIT
  make -s install-reader BINDIR="$state/bin" || exit 1
  PATH="$state/bin:$PATH" COPS_READ_SESSION="$state" your-agent
)
```

With `COPS_READ_SESSION` set, a repeated span can appear as `@3` or `@3:42-76`. Run `r @3:42-76` to recover exactly those original bytes, even after the file changes. If an earlier tool result was truncated, request just the original lines you need with the same range syntax. Passing several handles reads them in order. The reader compares the actual lines and can recognize unchanged blocks moved by an edit. Files over 1 MiB and binary inputs pass through as raw bytes. If a source line itself looks like a reference, the reader reports literal output on stderr. In a batch it identifies raw byte ranges as `[start,end)`. A session keeps up to 8 MiB of private history. Give each agent its own directory. For a byte-exact stream into another program, use `cat`, `sed`, or `env -u COPS_READ_SESSION r FILE`. The shell setup above removes the history when the agent exits. [Agent comparisons, replay and recovery costs](benchmarks/SOURCE_READS.md)

For numbered ripgrep context, `make install-context BINDIR=/path/to/agent/bin` installs the optional `g` command in that directory. For example, `g -n -C3 parse src` gives contiguous source lines once per group. Its header lists the original line range and the matching line numbers. `g --unpack` restores the original stdout bytes. Ordinary `rg --heading` is also inexpensive for multi-file results. [Compared commands, recovery and timings](benchmarks/CONTEXT_OUTPUT.md) · [515 held-out searches and individual regressions](benchmarks/CONTEXT_OUTPUT_REPLAY.md)

For complete filename lists, `g --paths` groups adjacent files in the same directory. On 93 held-out listings it cost the same 2,454 invocation tokens as `rg --files` and removed 7,534 tokens from the recorded tool replies. One reply grew by one token. Use it for a final display and run `g --unpack` to recover the uncolored newline-separated output. [Paired commands and pipeline controls](benchmarks/rg_file_lists/README.md)

For a filename list already produced by a pipeline, append `| g ---`. For repeated compiler diagnostics, `g ---- COMMAND ARG...` folds identical blocks of stdout and preserves the child’s exit status. `g --unpack` restores either stream. [Compiler replay and recovery costs](benchmarks/diagnostic_blocks/README.md)

## Compact feedback for ordinary pytest commands

In the environment your agent already uses for pytest, install the optional [release wheel](https://github.com/1337isnot1337/cops/releases/download/v0.12.0/cops_pytest_agent-0.12.0-py3-none-any.whl) or run `/path/to/venv/bin/python -m pip install .` from the cops checkout. Set `COPS_PYTEST=1` in the agent's **shell environment**. With normal pytest plugin discovery, only interpreters with this wheel installed activate the filter. The model receives no new instructions or tool definitions. If a specific environment disables plugin autoload, explicitly add `cops_pytest_agent` to its comma-separated `PYTEST_PLUGINS` instead.

Set `COPS_PYTEST=warnings` to include one bounded warning example on a successful run. The full warning report remains available through the printed log path. An explicit `--disable-warnings` suppresses the example. [Measured cost on a release task](benchmarks/pytest_warnings.md)

The agent can keep running `pytest`, `pytest -q`, or `PYTHONPATH=src python -m pytest`. With ordinary reporting to a pipe, a passing run returns the pytest counts. Project settings that request skip reasons alongside failure and error summaries retain their full report when a test skips. On failure it shows up to five distinct diagnostics and the private log path for the complete report. A count such as `8x` groups matching failures under one example test. Indented rows share the source location above them. To read a full report directly in that session, run `python -m pytest -p no:cops_pytest_agent -q`. Explicit reporting modes, interactive terminals and redirected log files use pytest's regular reporter. When pytest abbreviates an assertion comparing a child process’s traceback, the compact failure also shows the child exception and source location when available. The native CLI and numeric commands are installed with `make install`. [Fresh-agent comparisons and reporter measurements](benchmarks/PYTEST_FEEDBACK.md)

Subprocess tests that compare `(returncode, stderr)` with `(expected_code, "")` also show the child exception when pytest abbreviates it. Across five failing checkouts, the two-element comparison change reduced compact output from 1,349 to 634 tokens with matching full reports. [Replays and recovery checks](benchmarks/pytest-status-pair.md)

The 17 original pytest commands from four fresh wheel release tasks were replayed against v0.8.0 and the ordinary-output candidate. On the original upstream project configuration, compact stdout fell from 3,079 to 284 tokens with the same test selections, failure counts and exit statuses. Reading a full log for every failed compact report left 1,379 tokens saved in aggregate and made one task cost 108 more. [Paired commands, time and recovery](benchmarks/wheel_pytest_replay/README.md) · [Controls using pytest’s own flags](benchmarks/PYTEST_CONFIG_CONTROLS.md)

## Experimental feedback after an edit

An optional native `cops-after-edit` hook can return a short check result when an edit succeeds inside a configured checkout. Build it with `make install-edit-hook BINDIR=/absolute/path/to/bin`. Configure the client’s PostToolUse hook for its edit tool with an absolute command, for example `/path/to/cops-after-edit --root /work --glob 'src/*.py' --label unit -- /trusted/bin/unit-check`. The checker runs from the checkout with the hook process’s permissions. When it executes edited code, give it the same isolation as the agent’s test command. The benchmark uses a separately mounted, network-isolated checkout. A successful check adds one short receipt. A failure includes the exit status and a bounded output tail.

In four fresh Click repair sessions, all four agents passed. The two agents with the hook manually repeated the test it had just run. Average provider tokens per successful repair rose from 93,141 to 107,591. This hook is opt-in. [Receipts, commands, time and correctness](benchmarks/edit_feedback/README.md) · [Cost of checking intermediate patches](benchmarks/PATCH_CHECK_SELECTION.md)

## Agent Mail

`178` takes one unread message in one server call. It prints the sender, subject, and up to 320 characters of the body. When the body continues, the last line is the exact command to read it in full. `170` peeks at unread headers without changing their read status. After a peek, use its highest ID in `170 @ID [N]` to return only higher IDs in the recent unread page. An unchanged page produces zero bytes. If another newer row follows a full page, the command returns status 1 and asks for a larger limit. Keep the same ID while increasing the limit. Plain `170` shows the current unread page, including older messages. A server can silently cap either page. In a replay of 34 repeat checks, the ID filter saved 907 command-plus-output tokens. Three other checks needed previously unseen older headers. [Historical polling replay](benchmarks/mail-peek-history.md) `174` acknowledges a message explicitly.

| Agent command | Operation |
| --- | --- |
| `170 [@ID] [N]` · `178 [N]` | Peek at unread headers (default 20), or take unread messages (default 1). |
| `179` · `179 CURSOR [N]` | Position at the delivery tail, or fetch the following delivery headers (default 20, maximum 1000). |
| `171 ID` · `172 ID BODY` | Read a delivered message in full, or reply in its thread. |
| `173 TO SUBJECT BODY` | Send a message. Add `--thread` or `--topic` when needed. Send and reply accept `--key` for server idempotency. |
| `174 ID` · `177` | Acknowledge a message, or list project agents. |
| `175 [-i] PATH...` · `176 ID...` | Reserve paths exclusively, or release the specified lease IDs. With `-i`, an exact, ordered grant prints just the IDs. Partial or conflicting responses show paths. Use `--reason TEXT` for a reservation note and `--ttl SECONDS` to change the one-hour lease (minimum 60 seconds). Conflicts report the owner and return status 1. |

For a restart-safe monitor, use `179` to start at the current tail or `179 0` to replay all deliveries if none have expired. Bind each saved delivery cursor to its project and recipient. Each event line contains the message ID, sender and subject, followed by `high` or `urgent` and `ACK` when applicable. Process every line before saving the decimal cursor on the final line. A trailing `+` means another page is ready. Pass that line directly to `179`, including the optional `+`. An unchanged empty poll emits zero bytes. Use `679 CURSOR [N]` for JSON with per-event cursors and all delivery metadata. `cops mail events` accepts the same arguments. On `cursor_expired`, the server detected lost history. To continue with later deliveries, use the reported `oldest_available_cursor` minus one, or use `179` to start fresh at the tail. A future cursor also returns an error. [Monitor benchmark](benchmarks/mail_events.md)

Set `COPS_MAIL_URL` to your Agent Mail MCP endpoint and `COPS_MAIL_PROJECT` and `COPS_MAIL_AGENT` to the registered project and identity. Agents with a session binding can use the numbers immediately. A session hook can write a private, owner-only JSON file at `$XDG_STATE_HOME/cops/mail/SESSION.json` (default `~/.local/state`) with string fields `url`, `project`, and `agent`. Set `COPS_MAIL_SESSION` for an explicit binding. Codex children with distinct `CODEX_SESSION_ID` and `CODEX_THREAD_ID` use the file named `SESSION.THREAD.json`. A missing or invalid child file leaves the call unbound. A completed Codex child can receive another task without a second start hook. Release its work leases on each stop and retain its exact route until the parent session ends. A top-level Codex thread uses its thread ID. Claude can use `CLAUDE_CODE_SESSION_ID` for a top-level session. A Claude child whose shell inherits its parent’s identity must set its supplied `COPS_MAIL_SESSION` on every shell invocation that uses mail. An Antigravity conversation uses `ANTIGRAVITY_CONVERSATION_ID`, and each Antigravity subagent has its own. When one client starts another, its commands inherit both session IDs. cops reads the process tree and uses the innermost client’s session, and ignores a `COPS_MAIL_SESSION` that only names an enclosing client’s session. A session that is not registered stays unbound. Where the tree cannot show the order, `COPS_MAIL_SESSION` applies first, then the Antigravity, Codex and Claude IDs. Explicit routing variables take precedence. Supply an optional bearer credential through `COPS_MAIL_TOKEN`. Remote bearer authentication requires HTTPS. The client sends each mutation once.

Nine fixture workflows took **1,346 tokens through the shell CLI versus 2,852 with direct MCP calls** in `o200k_base` with both interfaces already known. Each workflow checked its result and mail state. [Benchmark method and cold-session results](benchmarks/RESULTS.md#agent-mail)

## Fewer tool calls

| Task | Invocation |
| --- | --- |
| Find operations by keyword, with argument order | `8 file size` |
| Read the final exception, innermost location and its first displayed source line | `25 build.log` |
| Read several ranges together and fold consecutive identical lines | `24 build.log 1-30 90-120` |
| Recover original lines from the same file | `11 build.log 90 120` |

`25` reads only the log. An absent recorded source line returns status 1 with the known frame and exception. `24` returns numbered runs covering the union of the requested ranges in file order. Use `N`, `N-M` or `N-`. Each invocation defaults to 40 runs. A final `+N` gives the first unread selected line. Resume at that line and retain any later range boundaries. `524` gives JSON triples of first line, last line and text, plus the continuation. For a known command, call its ID directly.

[Whole-interaction token counts and C latency measurements](benchmarks/RESULTS.md) include the lookup cost, recovery calls and cases where a native shell command wins.

## Examples

The [command reference](SHORTCUTS.md) gives invocations and output fields. Replace `HOST` with the configured SSH destination.

| Operation | Agent command |
| --- | --- |
| Show Git changes and check whitespace | `50` |
| Read lines 8–22 of a file | `11 README.md 8 22` |
| Locate the innermost frame and exception in a Python traceback | `20 build.log` |
| Read a JSON field | `3 result.json status` |
| Inspect a remote job as JSON | `501 /remote/job --host HOST` |
| Execute a remote command with its arguments | `22 HOST -- git status -sb` |
| Inspect a pull request as JSON | `600 OWNER/REPO 39` |

Run `ID --help` for the arguments of one operation. Named forms in the reference also work after `c`, for example `c repo check`. Add `--json` for machine-readable output. Inspectors accept `--save FILE` for full data. These flags work before the command or after the subcommand; SSH options must precede the remote command's `--` separator. Saved files use an atomic replacement and mode 0600; saving over a local input file is rejected. For job directories, all three reserved input filenames are protected even when absent, so a saved snapshot cannot become a watch input. Large selected values, comment bodies, file lists, and context passages are bounded on stdout. `--save` retains complete selected values/comments/passages and fetched file lists.

Default text is capped at 6,000 characters. When the rendered text exceeds that budget, cops saves the complete rendered text in a private mode-0600 artifact under `$XDG_STATE_HOME/cops/output` and prints its path with the preview. Per-field truncation still applies; `--save` is the route to full fetched data. JSON schemas and existing list/field limits are unchanged. Prefer default text for reading and `--json` when a caller needs to process fields.

## Concise local QA

`23` runs the local regression suite from the source directory, regardless of your working directory, and prints a short PASS/FAIL result plus a full log path. Failure names are bounded; tracebacks remain in the log. `--json` returns counts, status, timing, and the log path. The suite finishes as soon as its tests exit. The default budget is 600 seconds. Pass `--timeout 120` for the shorter deadline. A timed-out run retains its partial log. The tests use local fixtures rather than making live SSH/GitHub calls. This command does not recursively invoke itself.

## SSH and remote inspection

`22 HOST -- COMMAND ARG...` transports argv without requiring callers to build nested shell quotes. `--cwd` selects a remote working directory; quoted `~`/`~/…` expands on that host. `--script FILE` reads a local Bash script; `--script -` reads the script from stdin. Command mode does not forward additional stdin data. Bash is invoked explicitly through a fixed `bash -s` SSH command, so a Fish login shell does not interpret user script syntax.

The cops-owned profile uses batch authentication, an 8-second connection timeout, keepalives, and `ControlMaster=auto` with a 60-second idle persistence period. It inherits existing SSH aliases/keys and does not edit SSH configuration. Sockets live in a private, ownership-checked `cops-ssh-UID` directory under `$XDG_RUNTIME_DIR` or `/tmp`. `--no-reuse` disables this profile's connection sharing. `--timeout` bounds the client operation and pipe draining (60 seconds by default for explicit SSH commands), including when its parent exits before local child processes release their pipes. Cleanup signals only the local process group created for that call. No arbitrary remote command is retried. A disconnected/timed-out client does not prove remote work stopped: `remote_completion_unknown` records that limit, and cops does not cancel remote jobs.

SSH previews default to 4,000 bytes per stream (`--chars`). Full binary stdout/stderr logs are retained under `$XDG_STATE_HOME/cops/ssh` (default `~/.local/state/cops/ssh`), in private directories with mode-0600 files. Results include the log paths. These logs may be removed when no longer needed; no automatic log-deletion job is installed. `--save` on `ssh` saves the structured result and log references.

Add `--host HOST` to job, JSON, repository, process, service, and disk inspection. The local source is sent to a Python 3.9+ worker and loaded in memory; no remote cops installation or persistent source files are needed. Remote results identify hostname, user, home, OS, and release. Input paths resolve on the target; quote `~/…` to prevent local shell expansion. `--save FILE` always writes locally, with full fetched data. Remote watch results stream as they change. Transport failures expose stderr and full log paths, including failures after a stream has begun.

## Job inspection

Pass a JSON file or a local directory containing `result.json`, `status.json`, or `progress.json` (in that order). Summaries expose common status/stage/progress/decision/error fields and `coverage.search_complete`. The opened file's timestamp and age are always shown, preserving the timestamp of that snapshot across atomic file replacements. A saved `running` status alone does not establish that a worker is alive. Pass `--pid`, or put a numeric top-level `pid` in the JSON, for a fresh process snapshot. PID reuse is possible; a PID check reports observed process health rather than verifying job ownership.

`watch` prints the initial snapshot and meaningful changes, polling every 5 seconds by default. It compares the full selected status fields, including content beyond stdout previews. It stops on a terminal status, `--until change`, interruption, or `--timeout` (default 300 seconds). The timeout budget bounds process checks and partial-write retry waits. Timeout output retains the last valid snapshot; a local timeout before any valid snapshot has an empty summary and saved `result: null`. Freshness and CPU/RSS updates alone do not emit repeated snapshots. `--json` produces JSON lines. `--save` replaces the latest emitted full snapshot rather than appending a history. Reads do not start, resume, stop, or otherwise control jobs. Both local and `--host` modes inspect job files; job HTTP APIs are not used.

A process-command error, including an invalid PID, returns exit code 2. A successful check for an absent process reports `alive: false`.

## Process, service, disk, and PR inspection

`process inspect PID` combines process health, a bounded descendant list, ancestors, IO, and cgroup accounting. Command previews are bounded; `--save` retains the fetched tree/details. Linux `/proc` and cgroup files may be unavailable for some PIDs; that limitation is reported explicitly. A missing/dead process returns 1.

`service inspect UNIT` combines systemd properties (state, result, PID, resource accounting, restart count) with a journal window. It uses the user manager by default; `--system` selects the system manager. `--since` defaults to one hour and `--lines` to 20; message previews use `--chars`. Missing units return 1. Query failures return 2 with partial results. Journal warnings/access limits appear in `warnings` and make `complete` false; inspectors do not run sudo or restart services.

`disk inspect PATH` combines filesystem free space with the largest immediate entries, using allocated bytes from GNU `du -a -x --max-depth=1`. It stays on one filesystem and lists up to 20 entries. Directory totals require scanning descendants, so `--timeout` bounds the scan; available partial entries are marked incomplete. GNU du is required on the machine being inspected. Scans never delete files.

`pr inspect OWNER/REPO NUMBER` bundles the exact head, merge/review state, normalized check results, recent review states, and file/addition/deletion summary. It makes a single `gh pr view` read. A failing check is reported as data rather than a failed inspection command. Display lists use `--limit` (default 20). `files_incomplete` flags when GitHub returned fewer files than the reported total; full saved data means the complete fetched response, not an assertion of unlimited upstream pagination. Patch hunks and review/merge writes are not requested.

## Compact reads

Use these commands when the requested answer fits a scalar or a few rows. GitHub commands use the current checkout and accept `-R OWNER/REPO` elsewhere. The default text omits field names. Use `--json` for named fields and `--save FILE` for the selected result.

| Command | Default answer |
| --- | --- |
| `150 123` | Newest comment URL. Use `78 123` for its body or `151 123` for the count. |
| `77 'search text' -n 5` | Issue number and title across all states. |
| `97 -n 5` | Open PR numbers and titles. Accepts a search query. |
| `99 123` | Full merge commit SHA. |
| `84 -w ci.yml -n 5` | Run ID, status and conclusion. Optional `-b BRANCH` and `-c SHA` filter the runs. |
| `83 123456` | Job name, status and conclusion for each job. |
| `47 main` | Full SHA of that exact branch on `origin`. Use `--remote NAME` for another remote. |
| `48 ANCESTOR [TIP]` | Exit 0 for yes, 1 for no. The default tip is `HEAD`. Ordinary text output is empty. |
| `21 -i REGEX DIR` · `21 -g GLOB` | First 30 matching paths from `rg --files`. Use repeated `-g GLOB` and `--hidden` to scope traversal or `-n N` for another limit. |
| `146 'backup*'` | Matching user timers with next, remaining, last, elapsed, unit and service. Supports `--all`, `--system` and `--host`. |

Issue and PR listings accept `--state` and `--show-state`. GitHub lists emit tab-separated columns, escaping tabs, newlines and backslashes in values. Empty lists succeed. A missing comment, merge SHA, remote branch, or file match returns 1. An issue with zero comments returns the count 0 successfully. Git errors such as an unknown revision return 2. Timer JSON contains systemd's native values.

Compare both the command text and the returned output on equivalent inputs when adding shortcuts.

## Source and operational reads

| Command | Returned information |
| --- | --- |
| `10 REGEX [PATH ...]` | First 20 matching source lines, grouped by path. Use `-g '*.py'` to include matching paths, `-g '!tests/**'` to exclude them, and `--hidden` to search hidden files. Globs apply in the supplied order. Use `-i` for case-insensitive matching and `-n N` for a different global limit. |
| `11 FILE FIRST LAST` | Inclusive physical line range, including blank lines. Use `-n` to include the original line numbers. |
| `31 [REF]` | Abbreviated commit hash and subject. Defaults to HEAD. Use `--full` for the full object ID. |
| `32 [REV [REV]]` | Changed paths from Git. Text groups three or more consecutive entries in the same directory. JSON has the exact full paths in Git order. Accepts `--staged` or a Git `--filter` such as `U`. |
| `98 NUMBER` | State, full head SHA, merge SHA and PR URL. An empty third column means there is no merge commit. |
| `67 [RESOURCE ...]` | Remaining requests, limit, used requests and reset epoch. Defaults to core, search and graphql. Use `core --remaining` for a single count. |
| `144 UNIT ...` | Unit ID, active state, substate and main exit status. Missing units are identified and return exit 1. |
| `145 UNIT -n N` | The last N journal messages in order, default 20. Supports `--since`. |
| `132 PID` | Elapsed process time, lifetime CPU percentage and resident KiB, in that order. An absent PID returns exit 1. |
| `6 URL` | Final HTTP status after a GET and redirects. Use `152 URL` to include the final URL. A received 404 is a successful status read. Transport failures return an error. |

Both service reads default to the user manager and accept `--system`. They and `process usage` also support `--host HOST`. The selected source range or matching lines are available through `--save FILE` when a text preview reaches the output limit.

## GitHub issues and Actions runs

```sh
79 OWNER/REPO 123 --last 2
85 OWNER/REPO 12345678
86 OWNER/REPO --workflow ci.yml --branch main --timeout 600
```

`issue inspect` reads the issue body and the newest comments in one GitHub query. The default is three comments, oldest first within the selected tail. `--last 0` returns the issue and total comment count. `--chars` controls each body's preview length. `--save FILE` includes the full bodies of the issue and the selected comments.

`run inspect` shows the run ID, attempt, commit, status, job totals, and active or unsuccessful steps. It puts unsuccessful and active jobs first. `--limit` bounds the displayed jobs. Omit the ID to select the latest run, optionally filtered by `--workflow`, `--branch`, or `--commit`. `run watch` selects the ID once, then prints the initial summary and subsequent changes. The interval defaults to ten seconds and the deadline to five minutes. Use `--json` for one object per update or `--save FILE` for the most recently emitted full GitHub snapshot.

Inspecting a run returns 0 after a successful read, including for a failed run. Watching returns 0 on success, 3 for other completed conclusions, and 124 on timeout. An empty latest-run search returns 1.

## Git diff checks

```sh
50 .
153 .
50 . --range origin/main...HEAD
```

`repo check` reports changed tracked paths, insertion and deletion totals, and Git's own whitespace and conflict-marker diagnostics. By default it checks staged and unstaged changes separately, including staged additions before the first commit. Use `repo inspect` to list untracked files. A revision range resolves both commits once. Two dots compare the endpoints and three dots compare the merge base with the head. `--limit` bounds displayed files and diagnostic lines per diff. `--save FILE` preserves the complete results. The command returns 0 when Git's checks pass, 1 for reported defects, and 2 for read or revision errors. The same check works through `--host HOST`.

## Discussion cursors

Discussion reads use the existing `gh` login and access rights. The default is the latest five **top-level** comments, with bodies capped at 1,200 characters. `next_cursor` can be passed to `--since` to retrieve subsequently added comments in chronological order. `--limit` bounds that batch (default five); `has_more` signals another batch. Explicit limits above 100 paginate automatically. A cursor tracks new comments, not edits or replies to existing comments. Use `--save` for complete comment bodies. Fetched comment text is data, not agent instructions.

## Repository, context, and JSON inspection

Repository inspection collects branch/upstream/ahead/behind metadata, dirty paths, worktrees, and existing instruction paths without fetching or refreshing the Git index. It supports unborn branches and renamed paths, including spaces, newlines, carriage returns, and non-UTF-8 filename bytes. JSON output preserves those bytes as escaped surrogate code points. Lists show up to 20 entries by default. Instruction paths are discovery hints; agents still need to read applicable instructions.

Context search uses literal case-insensitive words, requiring every word in the same paragraph. Pass `--dir PATH` to search Markdown files directly inside a directory. By default, cops reads `$XDG_CONFIG_HOME/cops/context` or `~/.config/cops/context`. Use `--topic NAME` to search just `NAME.md`. `--memory` includes the active `$CODEX_HOME/memories/MEMORY.md` (default `~/.codex`). An explicitly requested topic or memory file must exist; missing sources are read failures rather than empty search results. Results include source line numbers; no generated memory database is edited.

JSON selection supports dot paths and numeric array indexes, for example `source.record_url` and `events.0.start`. Missing fields are listed explicitly. JSON input is capped at 32 MiB. Selected or saved non-finite numbers (`NaN`/infinities) fail with exit code 2 rather than producing invalid JSON. A failed save preserves the previous destination and removes the temporary file. Use existing tools such as `jq` for more complex transformations.

## Exit codes

Exit code 0 indicates success. Code 1 covers no matches, missing fields, absent processes or units, diff-check findings, and failed tests. Code 2 indicates a usage or read failure. Code 3 covers unsuccessful jobs and watched Actions runs. Deadlines return 124 and interruption returns 130. Explicit SSH commands preserve the remote/SSH exit status. The CLI makes no model calls and requires no model API key.

If a downstream reader such as `head` closes stdout, the CLI stops quietly with exit code 0.

The test suite includes regression fixtures and real subprocess checks for watch completion, timeout/interruption, unchanged Git indexes, invalid inputs, and protection against saving through an input-file symlink. GitHub pagination is fixture-tested; live read checks are separate so the suite needs no network or credentials.

<details>
<summary>Cite cops</summary>

If you use cops in published work, please credit Cinna Davis and cite both [the author's website](https://itsdavis.com/) and [the cops repository](https://github.com/1337isnot1337/cops). For a claim about a particular command, link to the file or release you used. See [CITATION.cff](CITATION.cff) for citation metadata.

</details>
