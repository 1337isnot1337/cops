# cops reference

[Quick start](../README.md) · [Command list](../SHORTCUTS.md) · [Exit codes](#exit-codes)

| Topic | Sections |
| --- | --- |
| Setup | [Install](#install-in-the-agent-shell) · [Use across projects](#use-cops-across-projects) · [Parsers](#optional-parsers-and-rebuilds) · [Check the installation](#concise-local-qa) |
| Commands | [IDs](#one-token-commands-for-agents) · [Examples](#examples) · [Saving output](#output-and-saved-files) · [Log files](#fewer-tool-calls) |
| Code | [Search](#source-navigation) · [Declarations](#declarations-and-references) · [Source reader](#native-source-reads-for-agents) · [JSON](#markdown-and-json) |
| Git | [Review](#reviews-and-structured-data) · [Diff checks](#git-diff-checks) · [Progress](#quiet-git-progress-in-an-agent-shell) |
| Tests | [pytest](#compact-feedback-for-ordinary-pytest-commands) · [After-edit hook](#experimental-feedback-after-an-edit) |
| Collaboration | [Agent Mail](#agent-mail) · [Issues and Actions](#github-issues-and-actions-runs) · [Discussions](#discussion-cursors) |
| System | [SSH](#ssh-and-remote-inspection) · [Jobs](#job-inspection) · [Processes, services and disks](#process-service-disk-and-pr-inspection) |
| Measurements | [Agent benchmarks](#benchmarks) · [Command costs](../benchmarks/RESULTS.md) |

## Install in the agent shell

For Windows, macOS or a Linux installation without a compiler, see [the portable Python CLI](portable.md).

Build on Linux with a C17 compiler, Make and Python 3.11+. Reuse an existing installation if available. For a new install, keep the checkout outside any project so the links survive project cleanup.

```sh
git clone https://github.com/1337isnot1337/cops.git "$HOME/.local/share/cops"
cd "$HOME/.local/share/cops"
make install BINDIR="$HOME/.local/bin"
```

The installer creates `c` and the numeric commands. It also installs the full name `cops` when available and upgrades links owned by this checkout.

### Use cops across projects

For Claude Code projects that run pytest, you can start with just the [compact reporter](#compact-feedback-for-ordinary-pytest-commands). It works on ordinary `pytest` calls without adding anything to `CLAUDE.md`. [Measure it separately](#compare-token-usage) before adding command shortcuts.

For a persistent setup, check the agent’s startup `PATH`. If the install directory is missing, add it to the agent’s launch environment so new sessions can find the commands.

If the numeric commands are installed, copy [the three-line rule](../prompts/cops-rules.md) once into the active agent’s user instructions. Without the [optional parsers](#optional-parsers-and-rebuilds), change `batches definitions` to `batches Python definitions` in the rule. Preserve existing rules and update any previous cops entry in place. Leave project files alone.

The rule uses `114 -u` to [stop at the end of each file](../benchmarks/command-previews.md#reading-up-to-the-end-of-a-file). If `114 -h` lacks `--up-to`, as in v0.15.0, use `114 -C0` in the rule. Use `-C0` for any read where the last line must exist.

- [Codex](https://developers.openai.com/codex/guides/agents-md/) reads `AGENTS.md` in `$CODEX_HOME` (default `~/.codex`). An existing nonempty `AGENTS.override.md` there takes precedence.
- [Claude Code](https://code.claude.com/docs/en/memory) reads `~/.claude/CLAUDE.md` or `$CLAUDE_CONFIG_DIR/CLAUDE.md` with a custom configuration directory.

Once during setup, verify `command -v 29 114 53` in a fresh agent shell in another Git checkout. Check that all three paths belong to this install. Skip this step on subsequent tasks.

### Build options and updates

Native operations include command discovery, file and source reads, repository inspection, tracebacks, and process paths.

Jansson 2.14+ enables JSON, local job polling (including `502`), text searches and GitHub issue fields. OpenSSL libcrypto enables SHA-256. For Agent Mail, install Jansson and libcurl 7.63+. The CLI loads its HTTP and hash libraries on the first mail or SHA-256 operation respectively.

Run `build/cops --native-ids` to see the base IDs compiled on your host. Other operations, including SSH, use the Python implementation. A C handler can also use Python for an unsupported option or input.

Keep the checkout and Python available. Re-run `make install` after an update.

Run `23` to verify the installation. Individual operations use the corresponding local tools, including Git, ripgrep, OpenSSH and systemd. GitHub operations use an authenticated `gh`.

### Python-only setup

Without a compiler, run the following from the checkout. Replace `DIR` with a fresh directory on the agent’s `PATH`.

```sh
./cops.py link DIR
```

## Optional parsers and rebuilds

The native front end runs fast paths for common operations, including numeric help on ordinary 80-column pipes. Some options, encodings and large inputs use the Python implementation.

The build detects optional MD4C and utf8proc libraries for native Markdown reads. For Markdown support in Python, install `markdown-it-py` in the interpreter used by cops.

For both Markdown and non-Python source navigation, `make parsers` installs the pinned binary wheels in `requirements-parsers.txt` under `build/grammars`. This target requires Linux x86-64 and CPython 3.14 with pip and zstd support. The base CLI runs on Python 3.11 or later. Ordinary CLI calls never install dependencies.

The parser installer stages a complete hash-checked tree before replacing the current one. Replacing an existing tree needs GNU `mv` with `--exchange` and `--no-copy` on a filesystem that supports exchanging directories.

Large grammar libraries use zstd. The reader expands only the grammars requested by a cold lookup, using an anonymous memory file or a temporary file. A Python-only change regenerates command metadata.

When only the command table changes, for example when a Python command gains a flag, Make recompiles the table and relinks the executable. It can reuse the compiled handlers even if the number of flags changes. When a checkout only changes timestamps, Make can reuse the command handlers and executable after checking the inputs and outputs against their saved hashes.

Make tracks `CC`, `CPPFLAGS`, `CFLAGS`, `LDFLAGS` and the selected library options for each target. A linker flag change leaves the compiled handlers alone. If the compiler or system headers change in place, use `make -B` to force compilation.

```sh
make parsers
make install BINDIR="$HOME/.local/bin"
23 --json
```

## Concise local QA

To test the project in your working directory, run its usual test command. For a compact reply, `8 run tests` lists `26` for pytest and [`53` for a command you supply](#run-a-quiet-local-check). For example, use `26 -q tests` or `53 make test`.

To check the COPS installation itself, use `23`. It runs the COPS test suite from its own checkout. The full run gives each test module its own process and runs up to four at once. Use `-j N` to change that, or `-j1` for a single process. It prints a summary and the path to the log. Failure names are bounded. Tracebacks remain in the log. `523` returns `"suite":"cops"`, counts, status, timing and the log path.

Use `23 pytest_agent` to discover only the reporter module. The `test_` prefix is optional. To run a few tests within one module, try `23 efficiency -k test_check_`. The JSON form `523` includes the module name when you select one.

Use `23 -k NAME` to search the whole suite. Repeat `-k` to include other names. For example, `523 -k test_pytest_agent -k test_portable_checked_patch` runs both groups and includes the filters in the JSON output. Each filter matches part of a test’s full name. Quote patterns that use `*` so the shell leaves them intact. If nothing matches, the check fails. A clean filtered pass takes one line. On a filtered failure, `23` shows the location and exception from the first report when it has a readable traceback. `523` puts that preview in `first_failure` and keeps the original test names in `failures`. If tests skip, the summary shows how many and where to find the log. Use `523` to keep a log for every run.

The suite finishes as soon as its tests exit. The default budget is 600 seconds. Pass `--timeout 120` for the shorter deadline. A timed-out run retains its partial log. The tests use local SSH and GitHub fixtures. This command does not recursively invoke itself.

## One-token commands for agents

The model can call a known ID directly or search by topic. For example, `8 fs mode` returns three matches, starting with `123 file # fs mode`. Run `123 /dev/null` to get its permissions. Use `8 123` when you need additional options. The operation name follows `#`. `8 cops tests` labels the [installation check](#concise-local-qa) with `(COPS only)`.

If you know the [shell tool](../benchmarks/command-previews.md#finding-a-shell-shortcut), try its name. `8 rg` finds `10 pattern [PATH ...] # match`. For a read like `sed -n '8,12p'`, `8 sed` suggests `11` for one range and `114` for several. Use the arguments in the returned signature. These lookups never run the tool.

You can also [look up a Git operation](../benchmarks/command-previews.md#finding-a-git-shortcut). Try `8 git diff` for a review, then use `51 -p` if you need patch hunks. `8 git diff --name-only` finds the path list. Quote the phrase when combining it with lookup options. Results point to related operations. Check their arguments and defaults before use.

Use `c id job watch` to look up one operation, `c id job` to list a group, or `c id` for all IDs. Add 500 to a text ID to request JSON. Run the number directly, followed by the ordinary operands and options.

```sh
2 /path/to/job           # job watch
502 /path/to/job         # job watch, JSON
503 result.json status   # json get, JSON
150 123                  # latest issue comment URL
26 tests                 # pytest summary and recoverable failure log
27 Parser.read parser.py # definition and source range
```

`502 /path/to/job` takes 5 command-text tokens in both `o200k_base` and `cl100k_base`. The equivalent `cops job watch /path/to/job --json` takes 10, or 17 with the explicit defaults `--until terminal --timeout 300`. Both forms request the same watch and exit status.

With only the `c` link installed, use `c 502 /path/to/job`. For the tokenizer and output comparisons, run [the benchmark](../benchmarks/tokens.py) with Python and `tiktoken`.

The [three-stage coding benchmark](../benchmarks/RUNTIME_COMPARISON.md) reports ordinary shell, v0.4.0, and the new commands on the same python-dotenv release task. It includes onboarding, cache usage, tool adoption, correctness and elapsed time.

## Examples

The [command reference](../SHORTCUTS.md) gives invocations and output fields. Replace `HOST` with the configured SSH destination.

| Operation | Agent command |
| --- | --- |
| Show Git changes and check whitespace | `50` |
| Read lines 8–22 of a file | `11 README.md 8 22` |
| Locate the innermost frame and exception in a Python traceback | `20 build.log` |
| Read a JSON field | `3 result.json status` |
| Inspect a remote job as JSON | `501 /remote/job --host HOST` |
| Execute a remote command with its arguments | `22 HOST -- git status -sb` |
| Inspect a pull request as JSON | `600 OWNER/REPO 39` |

### Output and saved files

Run `ID --help` for the arguments of one operation. Named forms in the reference also work after `c`, for example `c repo check`. Add `--json` for machine-readable output. Inspectors accept `--save FILE` for full data.

Place output flags after a numeric ID. For example, `34 --json` and `534` produce the same result. Named commands accept both `cops --json repo branch` and `cops repo branch --json`. SSH options must precede the remote command's `--` separator.

Saved files use an atomic replacement and mode 0600. Saving over a local input file is rejected. For job directories, all three reserved input filenames are protected even when absent, so a saved snapshot cannot become a watch input.

Large selected values, comment bodies, file lists, and context passages are bounded on stdout. `--save` retains complete selected values/comments/passages and fetched file lists.

Default text is capped at 6,000 characters. When the rendered text exceeds that budget, cops saves the complete rendered text under `$XDG_STATE_HOME/cops/output` and prints its path with the preview. On Unix these files use mode 0600. Set `COPS_TEXT_GZIP=1` to compress recovery files for long text. This leaves QA logs alone. The reported offset is one-based in the decompressed bytes. Follow the printed recovery command or use [Python](portable.md#compressed-output).

By default, recovery files stay on disk. To limit retention, set `COPS_OUTPUT_DAYS=7` in the agent’s environment. COPS marks new text, QA and verification logs in this directory with `expiring-`. After a successful capture it removes marked files last modified more than seven days ago. The current setting applies to all marked files. Use 1 to 9999 whole days without leading zeros. Unset, zero or invalid values disable both marking and removal.

Existing unmarked logs, links and ordinary `--save` destinations stay in place. Reserve the generated `expiring-text-`, `expiring-qa-` and `expiring-verify-` names for COPS. For a permanent copy, save elsewhere. This setting leaves SSH and pytest logs in their own directories alone.

When the command lists `--save-gz FILE`, you can use it in place of `--save FILE` for the same JSON with gzip compression. The option controls the format regardless of the file name. It requires zlib. For example, `510 -cn3 WARN service.log --save-gz warnings.json.gz` displays a page of three hits and saves every matching line. On ordinary explicit files this streams matches to disk, so memory use depends mostly on the current match and visible page.

Per-field truncation still applies. `--save` is the route to full fetched data. JSON schemas and existing list/field limits are unchanged. Prefer default text for reading and `--json` when a caller needs to process fields.

## Fewer tool calls

| Task | Invocation |
| --- | --- |
| Find operations by keyword, with argument order | `8 file size` |
| Read the final exception, innermost location and its first displayed source line | `25 build.log` |
| Read several ranges together and fold consecutive identical lines | `24 build.log 1-30 90-120` |
| Recover original lines from the same file | `11 build.log 90 120` |
| Preview both ends of a long file | `119 build.log.gz` |
| Get independent counts for several strings and an example of each | `54 timeout,retry,ERROR build.log.gz` |
| Read a signature and two lines around its uses | `29 -sC2 read src/io.py` |
| Read just the matching lines inside two functions | `29 -e return read,write src/io.py` |
| Send the task and two local reads to stdout | `55 -p 28 -l src/io.py :: 11 src/io.py 1 10 < task.txt` |
| Check the size and Git state of selected context | `52 --summary -r - < task.txt` |
| Run a local check once and keep failure output | `53 python3 -m unittest` |
| Sample command output and keep the rest | `53 -p git log -30 --oneline` |

`25` reads only the log. An absent recorded source line returns status 1 with the known frame and exception.

`55` runs local text reads in order. Separate them with `::`, for example `55 11 FILE 1 10 :: 54 timeout,retry FILE`. Each read has its own preview limit. The batch returns the first nonzero status. Use `55 -f` for a header with the ID, status and byte lengths of stdout and stderr before each reply, or `555` for JSON. On Linux, batches of supported local reads can run entirely in C. If any read needs Python, the native reader discards its buffered output and passes the original batch to Python.

`24` returns numbered runs covering the union of the requested ranges in file order. Use `N`, `N-M` or `N-`. Each invocation defaults to 40 runs.

A final `+N` gives the first unread selected line. Resume at that line and retain any later range boundaries. `524` gives JSON triples of first line, last line and text, plus the continuation. For a known command, call its ID directly.

[Whole-interaction token counts and C latency measurements](../benchmarks/RESULTS.md) include the lookup cost, recovery calls and cases where a native shell command wins.

### Find examples of several terms

`54 timeout,retry,ERROR build.log.gz` counts lines containing each case-sensitive literal, including substrings. It shows the first line for each term even if one common term fills the beginning of the log. A line containing two terms counts for both and appears once. A line with two copies of one term counts once.

- Use `-t` for the last examples and `-n N` for up to N examples per term. Across several files, the sample covers the whole input in order. `-n0` gives counts only. `-b` prints counts without names in argument order, including repeated terms.
- `-W24` keeps 24 characters on either side of each term’s first occurrence on the selected line. Overlapping windows merge. An ellipsis marks a gap. Use `-l` for the sampled line numbers or `-L` for ranges. Both work with `114`. For example, `54 -Ln4 error,retry log` selects up to four lines per term, removes duplicates and merges consecutive lines into ranges like `log:3-8,12`.
- `-i` uses Unicode case folding. Separate literals with commas. Quote the entire list if it contains spaces. For a literal containing a comma, use `10 -F`.
- Named files, including gzip files, need no external search program. Use `-` alone for plain stdin. For directories, or with no paths, cops uses `rg --files` in path order with ignore rules. `-g` and `--hidden` control discovery. Discovered gzip files and files with a NUL in the first 64 KiB are skipped. Name a gzip file explicitly to search it.
- Each path counts once, even if you name both a file and its directory. Paths through symlinks or `..` can count separately.
- `554` returns counts and sampled matches or locations. `--save FILE` and `--save-gz FILE` store all matching rows, without clipping, or all matching line numbers with `-l`. With `-L`, both the sample and the saved file use inclusive `[first, last]` pairs in `locations[].ranges`. Exit 0 means at least one term matched, 1 means none matched, and 2 indicates an error.

For a single term with a short answer, a [single ripgrep call](../benchmarks/command-previews.md#several-literals) can cost less.

### Compare token usage

`56 run.jsonl` prints input, cached input, output, total tokens, and the total after subtracting cache hits. It reads locally and returns no prompts, commands or replies. It accepts `.gz` files and standard input (`-`). Give it every attempt, including retries.

```sh
56 before.jsonl :: after.jsonl repair.jsonl
56 -d before.jsonl :: after.jsonl repair.jsonl
56 -w.05,5,1.25 -m0 before.jsonl :: after.jsonl repair.jsonl
56 --usd -m0 before.jsonl :: after.jsonl repair.jsonl
```

In text output a negative change means fewer tokens. The first line includes cache hits and the second excludes them. `556` returns both groups as JSON. Its `saved_percent` uses positive numbers for savings. A zero denominator gives `n/a` in text and `null` in JSON.

Version 0.16.0 adds `-d`, `-w` and `--usd`. `-d` separates plain input, cache reads, cache writes and generated output. It counts each Claude tool-use ID once. In Codex session logs it counts function and custom tool calls. It also reports completed commands and file-change items separately. A single call can run several commands. Each `FileChange` item counts once even when it touches multiple files. A log with only token counters has no recorded calls or actions.

In `codex exec --json` logs, `tool_calls` counts completed tool calls and standalone commands and edits. In `556 -d`, `exec_tool_calls` counts just the completed `exec` calls. A single `exec` can run several commands. An action with a recorded ID can finish in a later turn of the same invocation. COPS treats actions that start during an `exec` as part of that call. Overlapping independent calls can make this estimate low. For the [method used in issue #16](https://github.com/1337isnot1337/cops/issues/16), add `command_executions` and `file_change_items` from `556 -d`. That sum includes actions inside `exec`. Keep it separate from `tool_calls`.

To check for repeated lookups, run `556 -d run.jsonl`. Look for `"8"` in `numeric_commands`. COPS counts a known numeric ID at the start of a recorded command, including `cops 8 rg`, `bash -c '8 rg'` and simple unquoted assignments such as `PYTHONPATH=src 53 python -m pytest`. It skips aliases and later commands in a script. A match shows what the agent requested. It cannot confirm which executable ran or whether it worked.

`commands_with_text` counts Claude Bash calls and completed Codex command items that include command text. If there are none, `numeric_commands` is `null`. An empty object means COPS saw command text and found no matching IDs. For Claude, `tool_counts` groups common built-ins by name and puts unfamiliar tools under `other`. The report omits arguments and custom tool names. See the [six-session replay](../benchmarks/claude-networkx/README.md#replay-the-counts).

`-w READ,OUTPUT[,WRITE]` gives each plain input token weight 1. Use prices relative to that unit. The example above counts a cache hit as 0.05, an output token as 5 and a cache write as 1.25. These are example weights. Use your own rates. Writes default to 1. Claude reports writes separately. Codex includes all input outside the read cache in plain input. The same weights apply to both groups.

For Claude CLI logs with cache writes, check `cache_creation` in `556 -d` before picking a write weight. It separates five-minute and one-hour writes. COPS counts a result’s writes under `unclassified_input_tokens` if either duration is missing or invalid, or the two counts fail to sum to that result’s write total. The `-w` option uses one weight for all writes. Use `--usd` to compare the CLI estimates when available.

Claude CLI can also split out thinking tokens in `usage.output_tokens_details`. When every result with output supplies a valid count, `56 -d` shows it as `thoughts` and `556 -d` returns `thought_tokens`. These tokens already count toward `output_tokens`. The rest of the output can include tool calls as well as the answer.

Use `56 -d -w.025,5 before.jsonl :: after.jsonl` to find the [cache-read weight where the two totals tie](../benchmarks/workloads.md#cache-read-break-even). The output and write weights stay fixed. When there is one nonnegative answer, the last comparison line names the cheaper group above that weight. In `556`, `read_break_even` gives `weight` and `cheaper_above`, or `null` for equal read counts or a negative crossing. The minimum check still uses the weights you supplied.

`-m40` checks total tokens by default. Supply `-w` to check weighted tokens or `--usd` to check Claude CLI cost estimates. The check uses the unrounded amounts. Exit code 0 means at least 40% savings, 1 means less and 2 means an input error. Use `-m0` to flag an increase. Two zero totals pass only `-m0`. JSON includes the chosen `minimum_metric`. Check that both runs finished the same work and passed the same tests. Weighted totals cannot predict subscription limits or account for different tokenizers.

Use one format per group and supply disjoint logs. COPS rejects repeated files, including aliases, and checks for shared Codex session IDs, Claude message IDs or Claude CLI result IDs across groups.

#### Compare paired log files

Use `56 -p` to count how often the second setup used less. Use one file per run and list the tasks in the same order on both sides of `::`. COPS pairs the first file on the left with the first on the right, regardless of the filenames.

```sh
56 -p -w.025,5 stock/click.jsonl stock/fmt.jsonl :: cops/click.jsonl cops/fmt.jsonl
```

In [12 Codex pairs](../benchmarks/maintenance/profile.md#by-project), total use fell 3.89% across the group. The paired line shows how often it fell within a pair.

```text
5/12 lower total, 8/12 lower without cache, 6/12 lower weighted
```

Ties count toward the denominator. `556 -p` returns `pairs.count` and `lower`, `equal` and `higher` counts for each metric. Use `--usd` for Claude CLI estimates. The minimum saving in `-m` still applies to the combined amounts. If a Claude message spans files, keep those records together in one file per run before pairing.

With at least two pairs, `556 -dp` recalculates savings after dropping each pair in turn. For each metric, `pairs.leave_one_out` gives the lowest and highest `saved_percent` as `min` and `max`. `omitted_pair` counts from 1 in file order, and ties use the first matching pair. A metric is `null` if any remaining baseline is zero or the percentage is too large to represent. In the [12 saved-rule pairs](../benchmarks/maintenance/profile.md#results), leaving out the first fmt pair turned a 3.89% saving into a 0.19% increase. Savings excluding cache hits stayed between 1.58% and 5.32%.

With at least two pairs, `56 -dp` shows the median change beside each count. A negative change means the second setup used less. In JSON, `556 -dp` reports savings in `pairs.median_saved_percent`, so a positive number means the second setup used less. Each pair has equal weight. The top-level `saved_percent` compares the combined amounts. In the [ten patch trials](../benchmarks/workloads.md#complete-workflow-comparison), excluding cache hits gave 18.7% at the median and 10.4% overall. A zero baseline in any pair makes the median for that metric `n/a` in text and `null` in JSON.

#### Comparing a Claude export with a saved session

A Claude run can appear in both files. With a matching session ID, COPS checks for shared assistant event UUIDs. Even for result-only JSON, it can match a saved `cost-state` record by cumulative API time and each model’s input, cache read, cache write and output counts. These counters help identify the run. The token totals still come from `usage`. If the logs omit these identifiers or counters, check for overlap yourself.

In an offline Claude Code replay, three CLI invocations each reported 102 synthetic tokens. The saved session grew from 102 to 204 and then 306. Comparing the first export with the final session used to show a 200% increase because the session included the first invocation. `56` now exits 2 for that pair. The second export can still be compared with the earlier 102-token snapshot.

#### Usage by log format

When `thread.started` includes a thread ID, COPS also checks each Codex exec run for duplicates. A copy still counts as a duplicate after gzip compression, JSON key sorting or a change of line endings. Separate resumes of one thread can have equal totals and different records. Keep a cumulative session and its exec exports out of the same comparison because they can cover the same turns. Check partial copies, edited events and logs without IDs yourself.

- **Codex exec** logs from `codex exec --json` count each completed turn once. Include the start and completion records. A failed or unfinished turn prevents a comparison.
- **Codex app-server** accepts the incoming JSONL stream for one fresh thread per file, as in the [maintenance trials](../benchmarks/maintenance/README.md). Run `56 -d stock/events.jsonl :: cops/events.jsonl` locally. Each change in cumulative usage must match the reported increment. Keep every turn and usage update. Resumed threads with prior usage, mixed threads, incomplete turns and overlapping session or exec logs fail the check. Commands and edits count separately.
- **Codex sessions** use the last cumulative `total_token_usage` snapshot. Input already includes cache reads and any reported `cache_write_input_tokens`. Only reads come off the second total. Set a separate price for writes with the third weight in `-w READ,OUTPUT,WRITE`. A falling counter or repeated session ID is an error. COPS marks interrupted or open tasks as incomplete. It also flags a task with an explicit final answer if usage never advances between its start and the next task or end of file. A missing final update can still go undetected if usage advanced earlier in that task. You can inspect that group's recorded totals but cannot compare it.
- **Gemini CLI** accepts one fresh session per file. Save the full report with `gemini -o json -p '…' > run.json` and run `56 -d run.json`. Input includes prompt and tool input tokens. Output includes the answer and thought tokens. `556 -d` shows `tool_input_tokens` and `thought_tokens` separately within those totals. COPS counts each model once and checks the sum against its reported total. The CLI’s `stream-json` format omits the split, so use full JSON for comparisons. A repeated session ID fails the check. A report with an error or no response counts as incomplete.
- **Antigravity CLI** uses one fresh `agy --output-format stream-json` log per file. Its `total_tokens` already includes thinking and excludes cache reads. In one file lookup the CLI reported 25,932 tokens and 20,906 cache reads. `56` showed 46,838 total and 25,932 without cache. In `556 -d`, `reported_total_tokens` preserves the CLI figure and `thought_tokens` is part of output. COPS checks completed steps against the final result and counts each completed tool step once. Repeated conversation IDs, unfinished steps or mismatched totals fail the check.
- **Claude Code session logs** can repeat the same assistant usage across content blocks. Each message ID counts once. Conflicting counts are an error. Input includes cache reads and writes. Only reads are subtracted on the second line.
- **Claude Code CLI** uses the final `result.usage` for each invocation. Early assistant events can still have partial output counts. Repeated result IDs are an error. Failed or interrupted runs cannot be compared.

To see whether an agent replaced file reads with shell calls, run `556 -d before.jsonl :: after.jsonl` and compare `before.tool_counts` with `after.tool_counts`. Gemini CLI supplies counts by name. Antigravity counts each completed tool step once. COPS keeps common labels such as `read_file` and `run_shell_command` and groups unknown or unreported names under `other`. The counts omit tool arguments.

For Codex sessions and app-server logs, `56 -d` also counts changes to cumulative usage. Repeated snapshots count once. In `556 -d`, look for `usage_updates`. A single update can include several tool calls or none.

To see how much context was already cached at the start, check `first_update.cached_input_tokens` in `556 -d`. The `first_update` object sums the first recorded usage snapshot in each Codex session or app-server file. Those counts are part of the totals. Subtract `first_update.uncached_plus_output` from `uncached_plus_output` for later updates. In [eight python-dotenv pairs](../benchmarks/maintenance/profile.md#repeat-the-first-dotenv-request), this separated the initial cache difference from the cost of later calls. A partial session log can start after the first model call.

A Codex shell command can finish in a later turn. COPS matches it to the original thread, turn, item ID and command text. The detailed JSON counts it once in `command_executions` and once in the subset `late_commands`. Starts with no recorded completion appear under `unfinished_commands` and stay out of completed tool counts.

| Claude Code flags | What `56 -d` can count |
| --- | --- |
| `-p --output-format json` | Tokens and turns. The final result omits tool events. |
| `-p --verbose --output-format json` | Tokens, turns and tool calls from a JSON array. |
| `-p --verbose --output-format stream-json` | The same counts, including when `--include-partial-messages` is set. |

For a long session, use streaming output. The 32 MiB record limit applies to a whole verbose JSON array or to each line of a stream. With `556 -d`, `tool_calls` counts recorded calls and `result_only_runs` counts Claude CLI results without assistant events. For example, `0 recorded tool calls 1 result-only` means the log cannot tell you how many tools ran.

For Claude CLI results, `-d` includes the number of turns and the CLI’s estimated USD cost. `556 -d` calls these fields `num_turns` and `reported_cost_usd`. A resumed run can include earlier charges in `total_cost_usd`. COPS adds each result’s per-model costs only when the input, cache and output counts match that result. Otherwise it shows `n/a` (`null` in JSON).

For resumed Claude Code sessions, include each result once. If the per-model counters show that a result includes an earlier balance from the same session, COPS marks the input incomplete and stops comparisons. It leaves the reported totals intact for inspection. The check needs both cumulative and incremental model counters. If the increment omits helpers, COPS checks the earlier balance with and without their tokens. An omitted helper alone cannot establish overlap.

For Claude Code, `56 -d` shows permission denials when either side reports a positive count. For example, `2→0 denied` means the first run reported two denials and the second reported none. A missing or malformed list gives `n/a` for that side.

In `556 -d`, `permission_denials` counts entries in the permission lists that Claude Code reports. `denied_tool_counts` groups them by built-in tool and labels custom tools `other`. A denied call can already appear in `tool_calls`, so don’t add the counts together. If any CLI result lacks a usable list, both fields are `null`. An empty list counts as zero.

Use `56 --usd` for the Claude CLI estimate alone. Every result must include model costs whose input, cache and output counts agree with usage. Missing or inconsistent estimates stop the check. You can add `-d` to see the token and call counts alongside the estimate. Choose either `--usd` or `-w`. In JSON, `saved_percent.reported_cost_usd` gives the percentage saved. The percentage needs both estimates and a positive baseline. The estimates may differ from your bill. [Replay a case where fewer tokens cost more](../benchmarks/claude-networkx/README.md#when-fewer-tokens-cost-more).

If Claude reports different token counts in `model_usage_since_last_result` and `usage`, `--usd` points to the first affected input and line. `556 -d` gives the number of affected results in `model_mismatches` and the first difference in `first_model_mismatch`. For example, `"delta":{"output_tokens":32}` means the models reported 32 more output tokens than the request. COPS keeps the request count and leaves the cost null. It skips this diagnostic for cumulative counters alone.

To test a Claude setup, run the same task in three fresh sessions with COPS absent, installed but unused, then active. Hold the model, effort, inputs and grading fixed. Count retries and check the result independently. Compare each group with the first. From a source checkout without numeric links, run `python3 cops.py 56 -d off.jsonl :: on.jsonl`. Share just the totals if your logs contain private material.

See the [counter replay](../benchmarks/command-previews.md#counting-tokens-in-saved-runs) and [checked edit trials](../benchmarks/lookups.md).

## Source navigation and review shortcuts

Use `52 -xe src/io.py Writer.close` for a definition or `52 -xi src/io.py` for the whole indexed file. The first flag selects the output, and the second takes the path. You can also combine `-s` (`--summary`) or `-p` (`--prompt`) with `-e` (`--excerpt`), `-i` (`--include`) or `-r` (`--related`). For example, `52 -sr - < task.txt` shows the related paths and prompt size without printing the source.

Use `52 -p` to prepare a new task with a reminder to batch reads, group edits and test edge cases. In an existing conversation, `52 -x` supplies just the indexed evidence and working tree status. It omits the task text and instructions.

For a task that names modules, try `52 project.module` once, or feed the task on stdin with `52 -`. The command ranks regular source files, tests and documentation in the Git index. It skips symlinks, unmerged entries and untracked files. `552 -c5000 -` includes complete indexed files within a shared character limit. Check for working changes before relying on the indexed version. [The workflow report](../benchmarks/workloads.md) covers preloading this material and its token cost.

For a Python release task without a file list, preview `52 --prompt --related -`. Starting from matching Python modules, the command considers static top-level imports within the source tree. It follows shared or named dependencies one step further, for two steps at most. It also looks for project metadata, pytest setup and documentation. A large module can contribute a named definition or an outline. The same path and character limits apply. Review the whole prompt for sensitive data, especially configuration and test setup. Dynamic imports, local changes and project conventions can require more context.

For example, `Change output format` might match a file named `format.py`. That word alone no longer pulls in the file's dependencies or project guides. Ask for `Change format.py` to make the match explicit. One- and two-word requests still support module shorthand. The [checked task preview](checked-tasks.md#preview-first) can list selected paths and sizes without displaying the task or file contents.

For [package exports](../benchmarks/command-previews.md#package-exports-in-the-git-index), try `52 -xr 'Edit __all__ in src/pkg/__init__.py'`. A path like this identifies the package. It no longer asks for every constructor named `__init__`. Naming `__all__` narrows import following to names in the task and dependencies shared by implementation files. Name any guides you need as well.

For a current definition in a known directory, use `29 -r0 NAME DIR`. For the Git index, try `52 -xr save_batch` or `52 -xr saveBatch`. With one distinctive identifier and no strong path match, cops looks for a unique parsed definition. In tasks longer than 16 words, put the snake_case or camelCase name in backticks. Python works out of the box. [Optional parsers](#optional-parsers-and-rebuilds) cover C, C++ and the other supported languages. A single exact occurrence can still supply context without a parser.

When two classes share a method, try [`52 -xr Writer.save_batch`](../benchmarks/command-previews.md#methods-shared-by-several-classes) or `52 -xr Writer::writeChunk`. In a sentence, put the full name in a single pair of backticks. Use a capitalized class name, optionally with leading underscores, or the `::` separator. Lowercase dotted names keep their module meaning. With no explicit file, this lookup requires a matching parsed declaration. A call site or a file named after the method cannot establish which class defines it. Use `--include` or `--excerpt` to choose a file yourself.

To [read a single `unittest` method](../benchmarks/command-previews.md#reading-a-unittest-method), paste its dotted ID from `23 -k` into `52 -xr`. For example, `52 -xr test_efficiency.EfficiencyTests.test_short_root_help_preserves_discovery` reads the method and its decorators. To paste the whole failure row from `23 -k` or `53`, use `52 -xr -`. For example, `FAIL: test_parse (test_csv.ParserTests.test_parse) [header] (row=2)` selects `test_parse`. If the row was cut short, use the dotted ID. Discovery can leave the `tests` directory out of a name. If both locations match, specify the path with `52 -xr tests/test_csv.py::ParserTests::test_parse`.

To read several tests together, pass their IDs in one call. For example, `52 -xr test_csv.ParserTests.test_parse tests/test_csv.py::ParserTests::test_empty` prints the path once and shows both methods in source order. Quote each report separately when it contains spaces. With `52 -xr -`, send one ID or failure report per line on stdin. Leave out counts and log paths. Repeated cases of the same test share one definition. If an ID is missing or ambiguous, or if the complete selection exceeds `-n` or `-c`, the lookup returns status 1 and no source.

To [read one pytest test](../benchmarks/command-previews.md#reading-a-pytest-node) from the Git index, use `52 -xr tests/test_cli.py::test_get_existing_value`. You can also paste a failure such as `52 -xr 'FAILED tests/test_api.py::TestAPI::test_save[json] - AssertionError'`. Include the full path relative to the current directory. A missing or ambiguous definition gives no excerpt.

Pass one [compact failure line](../benchmarks/command-previews.md#reading-a-compact-failure-line) on stdin with `52 -xr -`. For example, `tests/test_api.py::test_save src/store.py:42 assert False` selects `test_save`. The path after the test ID tells you where it failed. Lines starting with `setup` or `teardown` select the affected test, even when the error points to a fixture in another file. If you already have the test ID, passing just that costs fewer tokens.

For [an error message](../benchmarks/command-previews.md#finding-an-error-message), put the exact text in one pair of backticks. Use single quotes around the task in the shell.

```sh
52 -xr 'Fix `Starting path not found`'
```

With no stronger path hint, this searches indexed implementation files for a case-sensitive substring. Use 6–160 printable characters with at least two words separated by a space. One matching line gets up to six lines on either side. A tight `-c` budget can reduce that to the matching line.

If several lines match, `-x` lists locations on stderr and exits 1. Whole strings in single or double quotes come first. With no match, it exits 1 without a filename guess. For an edited file, use `g -F -C6 'Starting path not found' src` to search the working tree.

The identifier and message searches check sizes first. They skip indexes with more than 16,384 eligible paths or 128 MiB of eligible source. Each file can be up to 400,000 bytes for identifiers or 4 MiB for messages. Both searches read up to 4 MiB per batch and stop if matching files exceed 16 MiB. Repeated copies count toward both limits. [Twelve lookups in CPython](../benchmarks/command-previews.md#finding-definitions-in-cpython)

If the identifier search finds [several definitions with that name](../benchmarks/command-previews.md#several-definitions-with-one-name), `52 -xr` exits 1 with empty stdout. It lists indexed paths and line ranges on stderr. The list stops at `-n` locations (default 10) or 2,048 characters. A final `+ more` marks omissions. For example, after `52 -xr _escape` in CPython, `114 -Gb :Lib/plistlib.py:165-175` reads just the version in `plistlib`. Use `52 -x --excerpt Lib/plistlib.py 165-175` to include the file and range labels.

In C and C++, macros inside a function can confuse the parser. For an indexed excerpt, cops can use a clean function declaration with both braces present even when the body has parse errors. Direct source reads still flag an incomplete parse with `?`. [Comparison on C functions](../benchmarks/command-previews.md#finding-a-c-function)

For other requests or ambiguous names, `--related` can suggest up to three files from clusters of task words in indexes with up to 256 eligible paths and 4 MiB. Both searches skip partial clones, common test and vendor folders and files over 400,000 bytes. Short requests can yield only paths. In a long guide, quoting an exact command in backticks can locate an example. Check the selection before sending a prompt. Use `--include` or `--excerpt` to require a file.

When the task names a definition in a large module, the selector can include the imported functions it uses, local constructors and related methods. It can also show just the relevant package exports, compatibility settings and lines near guide headings. Partial selections carry a label. Use `--include` for a file that must be present in full or `--excerpt` for exact ranges.

`52 --prompt --excerpt src/io.c 10-20,45,-5 -` includes indexed lines 10 through 20, line 45 and the last five lines. This works for any regular indexed UTF-8 text file up to 400,000 bytes. The numbers refer to the **index**. The command merges adjacent and overlapping spans, fails if a requested line does not exist and labels the selected lines. Repeat the flag to add ranges or definitions.

With the optional parsers installed, use [named excerpts](../benchmarks/command-previews.md#named-excerpts-from-known-files) such as `52 -x --excerpt src/io.cpp Writer::close`. Both `Writer.close` and `Writer::close` match a qualified suffix. A short name such as `close` selects every matching definition in the file, including overloads. Use identifiers with their original case. The reader requires a parsed definition for each name. You can still use line numbers without a parser.

To prepare a task before starting an agent, run `52 --prompt -` with the task on stdin. This prints the full task, batching guidance and matching indexed source locally, even when the text exceeds the usual preview limit. The defaults are `-n10 -c18000`. Avoid combining it with `--save` or `--json`. Review the prompt for sensitive content before sharing. If no files match, it still prints the task and guidance.

`52 --prompt --compact -` checks Git status, prefers qualified module matches and can include Python outlines and short documentation excerpts marked as partial. `--include PATH` prioritizes a regular indexed file using its exact path relative to the current directory. Repeat the flag to request several files. With a source budget, every requested file must fit in full as UTF-8 text. Without one it only lists paths. The [checked task helper](checked-tasks.md) also supports a local preview and can run caller-supplied checks after a separate agent edits a clean checkout.

Use `52 --prompt --excerpt src/io.py Writer.close -n1 -` for a known Python definition. This enables compact mode. Repeat `--excerpt PATH TERM` for more definitions or files. Names are case-sensitive. An unqualified name selects every matching declaration. When no declaration matches, the command includes complete functions that contain the word, including in comments and strings. It keeps decorators, labels source ranges and emits overlapping definitions once. Each selected module must be an indexed UTF-8 `.py` file up to 400,000 bytes that the current interpreter can parse. A missing term, a conflicting `--include` for the same path or insufficient budget fails the whole prompt. Imports and module constants can be outside the selected ranges.

To select a Python assignment, use `52 -x --excerpt src/pkg/__init__.py __all__=`. The trailing `=` requires a direct module-level assignment to one name, including an annotated assignment with a value. This selects every such assignment in file order. It skips local variables, conditional assignments, later mutations and mentions in comments. A missing assignment fails the request.

Use `51 -u` to check new files alongside tracked changes. It includes nonignored files, line counts, byte sizes and Git whitespace diagnostics. Patches and symbol summaries cover tracked changes only. Use `-g` to narrow the paths. The check refuses nonregular new files, changes during inspection, more than 256 new files, more than 32 MiB, or excessive potential diagnostic output. It cannot be combined with `--range` or `--staged`.

Use `114 -p3 FILE:10-900` for the first and last three lines of each merged range. There is no added context. The text marks each skipped interval and `614` records it in `omitted`. Pass the gap to `114 -C0` to retrieve it. `--save` includes the full requested lines in the saved JSON. A range beyond EOF still returns a partial result and exit 2 when lines are available. Preview endpoints refer to the requested range.

For wide logs, `114 -p1 -W160 FILE:1-500` shows just the first and last rows and clips each after 160 characters. An ellipsis marks a shortened line. Use `114 -bW160 FILE:1-4` for four rows without labels. Width limits apply only to text. `614` keeps complete selected lines and `--save` also includes the skipped rows.

In a Git checkout, `51 -l3` prints the branch, short commit ID, working tree changes, whitespace checks and recent commits. `51 -p` includes patch hunks. For a name in an unfamiliar project, `29 NAME` finds the definitions and nearby uses across source files.

`8 -o git review` finds the review command and its flags. `8 -q 10 28 29 51 113 115 116 125` shows eight argument lists in one call. Drop `-q` to include optional flags, or ask for one full signature with `8 29`. [Command and reply counts](../benchmarks/command-previews.md#looking-up-several-commands)

`8 -f whole words` finds the flag for whole-word searches. Start with a command ID to narrow the search, as in `8 -f 29 refs` or `8 -f 510 ranges`. An exact long name without the dashes takes priority within that command. `508 -f` returns these entries as JSON.

Use `8 -f 29 -e -C` to look up several short flags at once. Include each dash and keep the case. For example, `-C` shows context and `-c` counts matches. The results follow the command’s help order. A bare `-n` looks up that flag. Use `-n 2` or `--limit=2` to limit the results.

Run these examples from the cops checkout. For `113`, install the [optional Markdown parser](#optional-parsers-and-rebuilds). Use a JSON file named `results.json` with a `workflows` array for the last three JSON examples.

```sh
28 -l -m diff src/cops_core.py
29 -s diff_scopes,read_diff src/cops_core.py src/cops_review.py
10 -wC2 read_diff src/cops_core.py
10 -lc read_diff src/cops_core.py src/cops_review.py
114 src/cops_core.py:1,7-10 src/cops_review.py:1-4 -C1
113 docs/reference.md 'Concise local QA'
115 results.json workflows
116 results.json -p workflows task tokens.output -n3
117 results.json -p workflows
125 cops.py src/cops_source.py
126 -lH cops.py src/cops_source.py
```

### Source navigation

- `112 -n10 File.lean` lists the first ten declarations that start in column one. It recognizes `theorem`, `lemma`, `def`, `abbrev`, `structure`, `inductive`, `class`, `instance`, `axiom`, `opaque` and `example`, including lines like `@[simp] private lemma ...`. It skips nested block comments. This is a line scan. Point it at Lean files to avoid matches such as Python's `class` and `def`. Use `612` for JSON with paths and line numbers.
- `4 -f FILE -f OTHER build failed` finds paragraphs containing both words, even across lines. A blank line ends the paragraph. Use `-l` for ranges you can pass to `114`, `-n N` for page size, `-s N` to skip matches and `-c N` for excerpt length. `--save FILE` keeps all matching paragraphs. Without `-f` it searches the Markdown notes in `$XDG_CONFIG_HOME/cops/context` (default `~/.config/cops/context`) or `--dir DIR`. Select one note with `-t NAME` and add the active Codex memory file with `-m`.
- `10 PATTERN PATH...` shows the first 20 matching lines. Consecutive results with identical text in the same file can share a row. For example, `2-4,7:retry` means lines 2, 3, 4 and 7 all read `retry`. Paging and counts still use individual hits. `510` and `--save` keep each match separately.
- `10 -wC2 WORD PATH...` searches whole words and merges neighboring windows within a file. `@@22,24±2` spans lines 20–26 with hits on 22 and 24. At a file boundary you might see `@@1-5:2,3` instead. Three or more consecutive hits can appear as a range. `510` returns blocks with line ranges, match locations and source lines. `-n` caps matching lines across files, preserving trailing context. Common explicit-file literal searches run in-process. Regexes, traversal and Unicode word or case rules use ripgrep.
- `10 -S PATTERN PATH...` returns the smallest enclosing declaration for each matching source line. Use `10 -Sl retry src` to find names and ranges first. For example, `12-28:15,21 Client.fetch` means that `Client.fetch` contains hits on lines 15 and 21. Its body appears once with `-S`. File-level matches show the matched line as `<module>`. Directory searches use the languages supported by `28`. Counts, limits and offsets apply to matching lines before grouping. Use `510 -S` for structured blocks and `--save FILE` with `-c` for all pages.
- `10 -SC1 retry src` shows each name and range, then one line on either side of each hit. Windows merge inside each declaration and stop at its edges. A file-level hit stands alone. Use `-SC0` for only the matching lines with their enclosing names. In `510 -SC1`, each block keeps its declaration range and hit numbers. Its `windows` list contains the selected source. [Five search examples](../benchmarks/command-previews.md#search-inside-definitions)
- `10 -f PATTERN DIR` lists paths whose contents match. Use `10 -fc` for a count and a page, `10 -fn0` for the count alone or `510 -fc` for JSON. Counting, `-s` and `-n` operate on the matching paths. `--save FILE` keeps the full list on a counted search. Use `21` to search filenames.
- `10 -L PATTERN FILE` merges consecutive matching lines. A result like `FILE:2-8,12` works directly as `114 -b FILE:2-8,12`. Counts and pages use matching lines before merging. `510 -L` returns inclusive `[first, last]` pairs in `locations[].ranges`. Use `-l` for individual line numbers.
- `10 -tn5 ERROR build.log` returns the last five matching lines in their original order. Add `-c` for the total and a continuation, or `-s5` to skip the last five and read the preceding page. `-t` also works with context, column previews, locations, enclosing declarations and searches for matching paths. Order follows the input paths and line numbers. Use `-p` to cap hits per file before selecting the page.
- `10 -p1 PATTERN DIR` shows one example per file in path order. `-p N` caps matching lines in each input before `-n`, `-c`, `-s` and `--save`. Use `10 -lp1` for the first location in each file or `10 -Slp1` for its enclosing declaration. Additional hits inside trailing context are shown as neighbors.
- `10 -W24 PATTERN FILE` shows the first hit on each matching line as `LINE:COLUMN:TEXT`. The column counts bytes starting at 1. `-W N` keeps up to N characters before the hit and N starting at it. An ellipsis marks each cut. Use `510 -W24` for JSON, `-p1` for one sample per file and `--save FILE` for complete matching lines. Use `-C`, `-S`, `-l` and `-f` separately.
- `10 -n0 PATTERN DIR` counts matching lines across files. `21 -n0 PATTERN DIR` counts matching paths. Both omit sample rows, preserve the no-match exit status and can write all matches with `--save FILE`.

### Line ranges

- `119 FILE...` reads the first and last three lines of each file, once per line. Short files are fine. `-n N` and `-t N` change the two counts independently. A gap shows how many lines were omitted. `-W N` changes the 160-character text limit per line. The `…` marker means there is more text. `619` and `--save` preserve the full selected lines, their total and the gap count. Plain and gzip files can be mixed. With no file, `119` reads piped text through EOF. A pipeline normally reports the last command’s status. Use `53` when the producer’s exit code matters.
- `114 -bW160 FILE:1-3,-5` applies the same text limit to specific ranges. `-W` also works with Git reads, context and `-p` previews. It leaves labels, JSON and saved lines intact. Omit `-W` for unabridged lines or enclosing declarations.

- `11 -t20 FILE` reads the last 20 physical lines. Use `11 -nt20 FILE` to include absolute line numbers or `511 -t20 FILE` for the first line number and a JSON array. Plain text without line numbers can skip the prefix of a large log. Numbered output, JSON and saves also count earlier lines.
- `114 -b FILE:1-3,-5` reads the first three and last five lines, merging any overlap. `-5` selects up to five lines at the end. Use `-C0` for labels or `614 -C0` for JSON. The usual two lines of context also apply to suffixes when you omit `-b` and `-C`. Git examples include `114 -Gb HEAD:FILE:-3 :FILE:-3 FILE:-3`. Enclosing declaration queries (`-s` and `-l`) require explicit line numbers.
- `10 -lc WORD PATH...` counts matching lines and groups a page of locations by path. `21 -cn20 '' DIR` counts files and returns the first 20 paths. For either search, `-s N` skips N results in path order and implies `-c`. Every page follows path order. If results remain, it ends with `+ -s N`, or `"next":N` in JSON. With counting enabled, `--save FILE` keeps the entire result. An empty page returns 1.
- `114 FILE:12,16-20 OTHER:42` reads all requested windows with two lines of context. Overlap is merged within each file. Copy individual locations from `10 -l`, quoting each filename as needed. Use `-C0` for exact ranges and `614` for structured blocks. `11 FILE` and `30 REV:PATH` accept zero, one or two line numbers for the full input, one line or an inclusive range.
- `114 -u main.py:60-120 tests.py:1-80` stops each range at the end of its file. If `main.py` has 90 lines, you get `@@60-90`. Every starting line must exist, even in overlapping ranges. Use `-C0` when the last line must exist too. Both modes omit surrounding context.
- If one file fails to open, `114` keeps labeled ranges from the other files and exits 2. `614` marks the result as `partial` and includes the error in `diagnostic`. Bare text (`114 -b`) stays empty on error so lines can't be mistaken for another file's contents.
- `114 -G HEAD:FILE:42 :FILE:43 FILE:43` reads the committed, staged and working copies together. Each location has its own line number or range list. With `-G`, the revision and index paths follow Git’s `REV:PATH` syntax. Use paths from the repository root for these and ordinary local paths for working files. `114 -Gl` shows the enclosing declarations, `114 -Gs` reads their bodies and `614 -G` returns JSON. Git inputs use `git cat-file` with NUL-delimited requests and responses. Without `-G`, colons in filenames remain literal.
- `29 -Gr0 Client.read HEAD:FILE :FILE FILE` compares a definition across committed, staged and working files when the line numbers differ. Drop `-r0` to include lexical references in the requested versions. `28 -Gl REV:FILE` lists declarations by range. `27 -G NAME HEAD:FILE FILE` reads Python bodies. When a Git definition exceeds the preview, the `114 -Gb` command at the end keeps the revision or index selector. For files with bare carriage returns, follow the `527` hint to recover the definition by name. Use explicit files with `-G`. Git inputs have the same 4 MiB per-file source limit as `28` and `29`.
- `114 -b FILE:4,9-11 OTHER:3` prints just the requested lines. It groups files in order of first appearance, then prints each selected line once in source order. Use `114 -Gb HEAD:FILE:3,7 FILE:3,7` to compare exact lines without headers. Bare text requires a complete read. JSON and saved blocks retain paths and line numbers.
- When you have a line number from a test or search, `114 -s FILE:42,50-51` reads the smallest named declaration enclosing each request, including decorators in Python. Multiple hits in the same declaration return one copy. `114 -l` gives just the ranges and names. Both use the languages and 4 MiB per-file limit of `28`. At module level or across declarations, you get the exact requested range labeled `<module>` (a null name in `614`). If several declarations occupy the same lines the last one in parser order wins. A `?` after the range marks a partial parse.

### Declarations and references

Use `27 Client FILE` to read a Python class. For a long class, the preview can end on a complete line and list the ranges of the remaining methods and nested classes. This requires a complete index and enough space for the list. Read one method with `27 Client.send FILE`. The final recovery command and `527 Client FILE` still give you the entire class.

For a C++ method in a header, try [`29 -r0 format_int.size include/fmt/format.h`](../benchmarks/command-previews.md#method-ranges-in-header-files). In `.h` files, the optional parsers look for a C++ class, namespace, template or out-of-class method. They also use C++ when it parses the original bytes cleanly and C fails. Otherwise the file stays in C. The language of `.c` and `.cpp` files still follows the extension.

For a header that declares functions defined elsewhere, try `28 -pm read,write api.h`. The `-p` or `--prototypes` flag adds function prototypes to C and C++ outlines. A function returning a pointer qualifies. A variable holding a function pointer does not. Use `528 -p api.h` to distinguish rows with `kind` set to `prototype`. The option uses the [optional parsers](#optional-parsers-and-rebuilds) and leaves the definition index and `29` searches unchanged.

A `?` after the range marks an uncertain parse. For example, an annotation macro after an `extern` declaration can confuse the parser. On a retry, COPS can hide trailing reserved annotations while parsing and still show the original words. Macro-generated names can be missing. Check the source with `11` before using an uncertain signature.

Use `Box.get` for a method of `Box<T>`. Multiple specializations can share that name. Check the signatures with `29 -sr0 Box.get PATH` before choosing one. If C++ parsing fails, cops can retry with spaces or keywords in place of some declaration macros. It reads the original bytes for signatures and bodies. It never runs a preprocessor, so a macro that generates a method can still hide it.

- Append `=` to read a Python assignment at module level. [`29 -r0 __all__=,get src`](../benchmarks/command-previews.md#python-exports-and-functions) asks for the export list and the function without importing the package. Use one simple name per assignment, such as `LIMIT = 5` or `LIMIT: int = 5`. This returns the source of direct assignments. It skips unpacking, chained targets, conditional blocks, class attributes, local variables and later mutations such as `__all__ += names`. A bare name or prefix still selects ordinary definitions.
- For [Click’s command decorators](https://github.com/pallets/click/blob/fd183b2ced1cb5857784fe7fb22f4982f671f098/src/click/core.py), try `29 -ir0 Group.command,Group.group src/click/core.py`. The [`-i` flag](../benchmarks/command-previews.md#python-implementations-without-overloads) (`--no-overloads`) skips Python declarations with a decorator line such as `@overload` or `@t.overload` before counting, paging or comparing definitions. It checks the spelling in the source and does not resolve imports. Omit `-i` to see the overloads.
- `29 -e 'raise|return' read,write src/io.py` matches a Python regular expression against each physical line of the named definitions. Text keeps the original line numbers. A header with no rows means the definition was found with no hits. Use `-le PATTERN` for line numbers only or `-C2 -e PATTERN` to merge nearby matches with context inside the declaration. `529` reports `matches`, `lines` or `blocks` respectively. Explicit reference flags, counts, signatures and diffs cannot be combined with this search.
- `29 -d NAME OLD NEW` compares a single definition. For a staged edit use `29 -Gd Client.read HEAD:src/io.py :src/io.py`. Text shows file coordinates and up to six changed hunks. `-n` changes the hunk limit, `529` returns structured changes and `--save` keeps every hunk. An unchanged definition succeeds. Missing definitions return 1. Ambiguous or incomplete matches and definitions over 4,096 lines return 2.

- `28 -t FILE` or `28 --tree FILE` lists names without ranges or signatures. Each two spaces mark one level of nesting. When a filter or page leaves out the enclosing class, you still see its name in `Class.method`. Use `-t` on its own or with `-m`, `-s`, `-n` and path options. JSON and saved output keep the qualified names and ranges from `-l`. [Token counts](../benchmarks/command-previews.md#listing-test-names)
- `28 [PATH ...]` lists signatures and ranges. Below `class Client`, `.read(self)` means `Client.read(self)`. If a filter or page skips the class header, the full name appears. Use `28 -l` for qualified names and coordinates only. `528` always keeps the full name. `-m TEXT` filters qualified names, ignoring case. `28 -lm read,write FILE` matches either term. Repeating `-m` has the same effect. Empty terms are errors. Each declaration appears once, in source order. Use `-s N` for the next page of 60 declarations or change the page size with `-n`. See <https://github.com/1337isnot1337/cops/blob/main/benchmarks/command-previews.md#finding-related-names>.
- `28 -x read FILE` expands each declaration named `read` on the current page. Qualify it as `Client.read` to narrow the match. Repeat `-x` or separate names with commas, as in `28 -x Client.read,parse FILE`. Each declaration appears once in source order, even if several names match it. Other declarations keep their signatures, or just names and ranges with `-lx`. Names are case-sensitive. Unmatched names leave the outline intact. `528` adds a `source` field to expanded rows. `--save` also expands matching rows outside the page. [Fourteen fixture reads](../benchmarks/command-previews.md#one-body-in-an-outline)
- `28 -x @fixture FILE` expands Python fixtures and leaves the test signatures in place. `@fixture` matches `@fixture`, `@pytest.fixture` and calls such as `@pytest.fixture(scope="module")`. Use `@pytest.fixture` to require that spelling, or `-x @fixture,test_read` to include a specific test. This checks names in the source without resolving imports or running decorators. See the replay on 12 modules at <https://github.com/1337isnot1337/cops/blob/main/benchmarks/performance_pair/NAVIGATION.md>.
- `29 NAME[,NAME...] [PATH ...]` accepts a short name or a qualified suffix such as `Client.read` or `Client::read`. It shows up to six bodies and eight reference lines outside matching bodies. Use `-n N` for more bodies, `-r0` to skip references or `-a` for all reference lines. `29 -l` groups reference locations by scope and omits source text. A range such as `4-6,9` means lines 4, 5, 6 and 9. `29 -s` prints signatures and reference lines. An indented line number continues the preceding caller in the same file. `529` includes paths and enclosing names. References match the final identifier lexically, so comments, strings and unrelated uses can appear. Use `27` for a known Python file when only the definition matters.
- `29 -sC2 Client.read src` shows signatures and two lines on either side of each reference. Drop `-s` for full definitions. Overlapping or adjacent windows merge. In `@@42,43±2 run`, both hits are in `run` and the window covers lines 40–45. A window stops before an undisplayed reference or a matching definition. The `-r` limit counts hits. In `529 -C2`, `references` gives locations and scopes, and `reference_windows` holds the source once. With `-e`, context applies only to matches inside definitions.
- Quote a final `*` to match a name prefix. For example, [`29 -r0 'get,test_get_*' src/dotenv/cli.py tests/test_cli.py`](../benchmarks/command-previews.md#reading-a-handler-and-its-tests) reads the handler and five tests in one call. `'Client.read*'` matches `Client.read` and `Client.read_next`. The star stays within the last component. Overlapping selectors show a definition once. References use the same prefix on the final identifier. Use an exact name with `-d`.
- If the first six definitions all match `read`, `29 -r0 read,write` says `omitted: write` when a later definition matches `write`. It says `missing: write` if none do. Try `-p1` to see one of each. In `529`, `omitted_names` lists matches left out of the preview. The saved file includes all matches.
- [`29 -r0 -p1 'test_get_*,test_set_*' tests`](../benchmarks/command-previews.md#one-example-per-prefix) reads the first test for each prefix. `-p N` (`--per-name N`) takes the first N matches per name across all files in source order. Each definition counts toward every name it matches. The overall limit (`-n`, default six) applies last. `-c` and `--save` still cover every match.
- `[above]` in `10 -S` or `29` means the same source lines are already visible inside an enclosing definition. The nested name and range remain visible. The JSON output keeps full bodies.
- `28` and `29` read current files without importing the inspected program. Directory searches use ripgrep ignore rules. To limit a mixed project to Python files, try `29 -r0 Client.read src -g '*.py'`. Use `--hidden` to include hidden files. Explicit files are read directly. Python uses its AST. Local Tree-sitter parsers cover C, C++, Go, Rust, Java, JavaScript, TypeScript, TSX, C#, Ruby and Bash. Ranges cover physical lines, which may include another declaration on the same line. Syntax trees are best effort for macros and incomplete code. A `?` after a range marks an incomplete parse. There is a 4 MiB limit per source file.
- `--save FILE` on `28` or `29` keeps all matches before paging or limits. `-r0` still disables reference collection. Missing names return 1. Unreadable, oversized or invalid Python input returns 2 with partial results when available. The terminal groups identical errors and shows up to four distinct messages. JSON and saved results keep each file’s error.

To size a change, `28 -c -m TERM DIR` counts matching declarations. `29 -c NAME DIR` counts definitions and lexical reference lines outside the selected bodies, including matches in comments or strings. Add `-r0` to skip references. Counts cover all results before paging, and `--save FILE` retains the full rows. Use `528 -c` or `529 -c` for named JSON totals.

### Source index

The local `27`, `28`, `29`, `10 -S`, `51 -S` and `114 -s` or `-l` readers can reuse declaration coordinates. Every hit checks the current file or Git blob contents with SHA-256. The index keeps qualified names, line numbers and locations of header fragments. It stores no file paths, function bodies or parameter defaults.

If a whole document is too large for one entry, the index can keep complete matches for one `27` name, one `28 -m` filter, one `29 -r0` name or up to 64 exact line ranges for a scope query. For large Python files, a compact entry can also cover all names and line ranges for up to 4,096 declarations, so changing the query can reuse the same parse. It stores distances between declarations and can recover names from the verified source. Requests that need uncached signatures still use the parser.

The index uses up to 256 files of 8 KiB each under `$XDG_RUNTIME_DIR`, in a directory named for the index format and Python implementation, such as `cops-spans-v6-cpython-314`. If the runtime directory is missing, shared or unsafe, the reader parses directly.

Set `COPS_SOURCE_CACHE=0` to disable reads and writes. Removing the index only makes the next lookup cold.

For large Python modules, COPS can parse one section at a time and release function bodies as it goes. If a section fails to parse or raises a warning, COPS retries the original module to report its exact line numbers. Repeated reads support UTF-8 files with a byte-order mark or CRLF line endings. Encoding declarations still go through Python.

### Reviews and structured data

- `51 -q -l2 -g src` prints `clean` and two commit subjects if the selected path is clean. Other paths can still have changes. Dirty reviews, errors and `--full` keep their usual detail. JSON and saved results retain scope and branch data.
- `51 [DIR]` checks staged and unstaged changes separately, reports untracked paths and leaves the index alone. `-l N` appends abbreviated commit IDs and subjects. `-p` adds hunks with two context lines. `-U N` selects the context size. `--staged` limits the review to the index. For a large staged change, `51 --staged -p -n3` previews three patches while checking whitespace and counting changes across the entire selection. `--range BASE..HEAD` compares endpoints and `--range BASE...HEAD` starts at the merge base. With a range, `-l N` lists commits reachable from HEAD but outside BASE. Conflicts and whitespace failures return 1. `551 -p` includes the original Git patches and `--save FILE` retains all rows and diagnostics.
- `51 -s` checks staged and unstaged changes and prints short status when both pass. The two columns show index and worktree changes. `??` marks untracked paths. Use `51 -su` to list individual new files and check their whitespace too. For example, `53 pytest -q && 51 -su` reviews the worktree after a successful test run. An empty scope prints `clean`. Use `-g PATH` to narrow the scope or `-n N` to change the 20-row limit. A conflict or whitespace error still gives the regular review and exit 1. JSON and saved results keep the full review fields. [Compare the command and reply sizes](../benchmarks/command-previews.md#short-git-status).
- `51 -L` adds exact line ranges without patch text. `-4,6-8 +4-7` means old lines 4 and 6–8 were removed and new lines 4–7 were added. The old and new sides are HEAD and index for staged edits, index and working file for unstaged edits, or the two sides of `--range`. Use `551 -L` for inclusive `lines.old` and `lines.new` pairs. Binary files and unresolved patch boundaries have `lines: null`. Use `-p` or `-U` separately.
- `51 -S` groups these ranges by the smallest enclosing declaration on each side of the diff. For example, `-18 +20 Client.read` means a deletion at line 18 and an addition at line 20 within `Client.read`. Renamed declarations get separate entries. `<module>` means outside a declaration. `?` marks a partial parse. `<unresolved>` keeps the ranges when a source exceeds 4 MiB, parsing fails or the working copy no longer matches Git’s content. Other file types keep the plain ranges. `551 -S` adds `symbols` with `name`, `old`, `new` and any `incomplete` or `unresolved` flags. Use `--staged`, `--range` and `-g` as with `-L`.
- `51 -g src -g tests -p -l2` limits status, changes, checks, patch and history to the selected Git pathspecs. Paths are relative to the worktree root, even from a subdirectory. Quote globs. The `paths` heading and `pathspecs` JSON field identify the scope of a clean or passing result. The same filter works with `50` and `153`.
- `12 42` lists paths in a PR, `12 @main` lists those changed by a remote commit and `13 HEAD` lists the local Git tree. Add a literal substring to filter names. Add `-n20` for the total and first page, `-n0` for only the total, or `-s20 -n20` for the next page. `-s` alone uses a page of 40. A final `+ -s N` gives the next offset. `--save FILE` keeps all matching paths. On a GitHub file limit warning, counts cover only the paths GitHub returned.
- `12` and `93` request PR filenames through [GitHub CLI GraphQL pagination](https://cli.github.com/manual/gh_api). `12 42 -n0` without a filter or save requests the PR’s `changedFiles` count directly. Matching, saving and paging still load all available names. On a host without GraphQL access, add `--use-rest` to use the PR files endpoint. Failed requests stop without automatically retrying. Commit reads always use REST.
- `37 HEAD HEAD~1 HEAD:README.md` resolves several objects in order. Use `42 -f` or `51 -f` for full commit IDs. In a full review, `@` in the history stands for the reviewed commit already printed in the heading.

### Markdown and JSON

- `116 -b FILE id status` omits the column header. Counts and markers for omitted rows stay visible. JSON and saved results still include the column names.
- `113 FILE` lists Markdown sections with inclusive line ranges. Add one or more headings to read them with nested content in source order. Use `113 -l FILE HEADING...` to [list matching headings and ranges](../benchmarks/command-previews.md#finding-markdown-headings). If you ask for a parent and its subsection, you get both ranges. Use `113 -t FILE` for [indented titles](../benchmarks/command-previews.md#listing-markdown-titles) without ranges. Each level below the first adds two spaces, even when a filter hides the parent. JSON and saved output keep the ranges and omit section text with both flags. Exact case-insensitive title matches win over substrings. Fenced examples and quoted headings stay out of the outline.
- `113 -G HEAD:README.md 'Set up'` reads a committed section. Use `113 -Gt :README.md` for the titles in the Git index or `113 -Gl HEAD:README.md 'Set up'` for ranges. Git reads accept blobs up to 4 MiB. With MD4C, utf8proc and Jansson installed, the native reader handles ordinary headings beginning with `#` and single-line titles underlined with `=` or `-`. Multiline titles use the [Python Markdown parser](#optional-parsers-and-rebuilds) on the same Git snapshot. Without `-G`, a colon in a filename stays literal.
- `115 FILE [FIELD]` inspects JSON keys, types and lengths without printing scalar values. Arrays include a description of one item. `116 FILE COLUMN...` projects tab-separated fields. Use dot paths, `-p FIELD` for nested arrays and repeated `-w KEY=VALUE` for exact scalar matches. `?` denotes a missing column. `616` preserves JSON types and omits missing fields. Both readers detect `.jsonl` and `.ndjson` or accept `--jsonl`. `-n N` changes the default of 12 and `-t` selects from the end, keeping the original order. `--save FILE` on `116` keeps the selected rows with complete cells.
- `116 -ctn5 -wstate=failed FILE id message` gives the exact number of matching rows and the last five examples. `117 FILE` counts rows. `117 FILE state` ranks groups by frequency, breaking ties in first-seen order. `617` distinguishes missing fields, nulls, numbers, strings, arrays and objects. Use the same `-p` and `-w` as for `116`. `117 --save FILE` saves every group.

- `118 FILE tokens elapsed` shows count, sum, minimum and maximum per numeric column. Add `-g arm` to group records by arm, or use `118 -sg arm FILE tokens` for just the sums. `-w` filters rows before aggregation. A missing or nonnumeric value in a selected column fails the entire read. Integer sums are exact. Repeat `-f OTHER` to pool more files before grouping. Each input is counted once per argument. The default page includes the 12 most frequent groups. `618` retains the statistics even with `-s` and `--save` keeps all groups.
- `3` and `115` through `118` accept gzip files ending in `.gz`. `.jsonl.gz` and `.ndjson.gz` select JSON Lines automatically. Use `--jsonl` on a differently named log with `115` through `118`. Limits and error offsets refer to decompressed bytes. A tail read scans compressed data once. A head preview can finish before detecting damage later in the stream.

### File metadata

- `7 -f DIR` prints free, used and total bytes, in that order, without walking the directory. `121 -la DIR 5` includes hidden names and prints modification time in nanoseconds, size, octal mode, type and name.
- `125 FILE...` counts physical lines per file, including an unterminated last line. `625` pairs each operand with its count.
- `126 PATH...` prints modification time in nanoseconds, bytes, octal mode, type and the supplied path. Add `-l` for physical lines or `-H` for SHA-256. `-lH` computes both in one pass over each regular file and inserts them before the path. Add `-L` to follow symbolic links. `626` returns named JSON fields in input order.

Text beyond the 6,000-character preview gets a recovery path and a `tail -c+N` byte offset. Substitute the quoted path for `FILE` to read only the unseen suffix, even when the preview contains multibyte characters. Use `--save` for full selected fields when individual values were abbreviated.

For large JSON line reads (`511` and `530`), the native reader holds the result until it has checked the selected bytes and any Git exit status. A private temporary file limits process memory. On a memory-backed temporary filesystem its contents also consume RAM.

When liblz4 is available the reader compresses repetitive blocks. It only loads this library on a large read.

## Quiet Git progress in an agent shell

Set `GIT_PROGRESS_DELAY=10` in the agent’s shell environment to delay Git’s optional checkout meter. The agent can use ordinary Git commands.

In an 819-transcript holdout, 78 tool replies contained 50,858 tokens of progress from worktree checkouts that finished within ten seconds. A real 13-second checkout still reported progress and completion. Git kept its HEAD, tracking, hook and error messages in the controlled tests.

For immediate progress on a particular invocation, set `GIT_PROGRESS_DELAY=0` for that command. [Counts, exposure limits and reproduction](../benchmarks/git_progress/README.md)

## Native source reads for agents

`cops-read FILE [FIRST [LAST]]` writes source bytes. Lines are one-based and inclusive. A single bound reads through EOF. Read several files or ranges in order with `r src/main.py 40 80 tests/test_main.py 1 20`. The reader concatenates the results and stops on the first error.

Read disjoint ranges from one file with `r src/main.py 10-25 70-90`. Give the ranges in ascending order. With history enabled, eligible text ranges from the same operand share a snapshot. Consecutive references share one history lookup. [Command costs and timings](../benchmarks/source-ranges.md).

Build it with `make build/cops-read` or download the [Linux x86-64 executable for glibc 2.34 or later](https://github.com/1337isnot1337/cops/releases/download/v0.17.0/cops-read-linux-x86_64). Use `--` before a numeric filename that could be read as a bound, or qualify it with `./`.

To give an agent the one-token command `r` and a private history for one session, run this from the cops checkout in Bash. Replace `your-agent` with the normal agent launch command.

```sh
(
  state=$(mktemp -d) || exit 1
  trap 'rm -rf -- "$state"' EXIT
  make -s install-reader BINDIR="$state/bin" || exit 1
  PATH="$state/bin:$PATH" COPS_READ_SESSION="$state" your-agent
)
```

### Reading earlier results

With `COPS_READ_SESSION` set, a repeated span can appear as `@3` or `@3:42-76`. Run `r @3:42-76` to recover exactly those original bytes, even after the file changes. If an earlier tool result was truncated, request just the original lines you need with the same range syntax. Passing several handles reads them in order.

The session directory must belong to the current user and have mode `0700` or `2700`. The latter occurs when a private directory inherits setgid from its parent. If the directory grants group or other access, the reader returns the source in full and leaves history alone.

The reader compares the actual lines and can recognize unchanged blocks moved by an edit. Even a single line of at least 48 bytes can qualify if it occurs only once in both versions and contains enough words to justify a reference. References save tokens while the earlier output is still in context. Fetching every handle separately can cost more than reading the file again. Files over 1 MiB and binary inputs pass through as raw bytes. If a source line itself looks like a reference, the reader reports literal output on stderr. In a batch it identifies raw byte ranges as `[start,end)`.

A session keeps up to 8 MiB of private history. Give each agent its own directory. For a byte-exact stream into another program, use `cat`, `sed`, or `env -u COPS_READ_SESSION r FILE`. The shell setup above removes the history when the agent exits. [Agent comparisons, replay and recovery costs](../benchmarks/SOURCE_READS.md)

### Ripgrep and diagnostic output

On Linux or macOS, run `make install-context BINDIR=/path/to/agent/bin` in the source checkout to install `g`. The standalone formatter needs Make and a C17 compiler. For searches, put `rg` on PATH. Choose a directory where the name `g` is free.

`g parse src` can show a shared path once. The header `@@3:src/reader.c` means the next three rows each started with `src/reader.c:`. If you want the smallest unnumbered display, also try `rg --heading`. It used slightly fewer tokens in [two search replays](../benchmarks/CONTEXT_OUTPUT.md#plain-searches-and-context-ranges).

`g -C2 parse src` keeps the surrounding lines. In a header like `@@5 src/reader.c`, the space means five rows follow. A colon at the start of a row marks a hit. Other rows give context. An empty row separates windows. A single dash means a blank source line. A dash before `:`, `-` or `@` escapes that character in the source. [Example and comparison](../benchmarks/CONTEXT_OUTPUT.md#surrounding-lines-without-line-numbers)

A long unnumbered window can continue without a new hit. A bare `@@20` carries the filename from the immediately preceding named context block for another 20 rows. The next block prints its path again. A separator outside a block ends this shorthand.

`g -n parse src` keeps the line numbers. In this example the third hit is on line 20. A leading colon advances one line.

```text
@@4	src/reader.c:
7:static int parse(void);
19:    parse();
:    parse();
427:    return parse();
```

Adjacent hits with identical text can share one row. For example, `7,19,42:    return parse();` shows the same line at all three locations. The count in the header includes each hit. In `@@11-14:=`, one literal row supplies the text for all four lines.

Numbered hits can also share a code prefix. Here `*4` applies the text between the tab and the final `*` to the next four hits. Line 20 reads `    self.assertEqual(d, 0)`.

```text
@@4	tests/test_api.py:
*4	    self.assertEqual(*
8:a, 0)
11:b, 0)
19:c, 0)
:d, 0)
```

In a single file, the tab after `@@4` can be followed immediately by a newline. There is no filename to restore.

Use `g -n -C3 parse src` for surrounding lines. With equal context on both sides, the header lists the hits and the width. For example, `@@13±3` covers lines 10–16. In `@@12-14,16±2`, lines 12 through 14 and line 16 matched. The output includes lines 10–18. A following `@@31,32` uses the same file and width for hits at 31 and 32. The `--` separator between windows stays visible.

For unequal margins, `@@10-16:12,15` gives the full range and the two hits. In `@@10-16:*`, every line matched. A trailing tab with an empty filename means a search without a path. Otherwise, an omitted filename carries over from the previous numbered window. The formatter repeats the name at least every 64 source lines.

To filter ordinary rows first, put `g --pack` at the end of the pipeline. This version of `g --unpack` restores stdout bytes from both current and older formats. Use the same build for packing and unpacking. Older decoders may reject new headers, shared code prefixes and diagnostic references.

Ordinary `rg --heading` also cuts repeated paths. [Compared commands, recovery and timings](../benchmarks/CONTEXT_OUTPUT.md) · [515 held-out searches and individual regressions](../benchmarks/CONTEXT_OUTPUT_REPLAY.md)

Use `g -l parse src` for matching filenames and `g -c parse src` for matching line counts. The [result flag can follow the pattern](../benchmarks/CONTEXT_OUTPUT.md#putting-the-flag-after-the-pattern), as in `g parse -l src` or `g -e parse -c src`. Use `g -e -l src` to search for the literal text `-l`. These forms, `g --count-matches`, `g --files-without-match` and `g --files` [share a directory across adjacent rows](../benchmarks/CONTEXT_OUTPUT.md#filename-and-count-searches). For example, `@@3<TAB>src/tests/` followed by `reader.c:7` in a count means the first of three files is `src/tests/reader.c` with seven matching lines.

Three or more simple names with the same extension can share a pattern when enough text repeats, including names in the current directory. Under `@@6<TAB>tests/test_*.py`, the row `reader:7` means seven matching lines in `tests/test_reader.py`. The star marks where to put the name. No glob is evaluated.

For complete filename lists, `g --paths` reads NUL-separated names internally. On 93 held-out listings it cost the same 2,454 invocation tokens as `rg --files` and removed 7,534 tokens from the recorded tool replies. One reply grew by one token.

To filter filenames, use [`21 'command|group' docs`](../benchmarks/rg_file_lists/README.md#filtering-filenames). It matches the full path and shows up to 30 results. If the last line is `+ -s 30`, continue with `21 -s30 'command|group' docs`. Repeat the same pattern and directories in the same order. Add `--json` for complete paths on each page. Piping `g --paths docs` into `grep` can drop the directory that a group of files shares.

Use grouped output for the final display. For a pipeline that consumes paths, keep `rg -l -0` or `rg --files -0`. Run `g --unpack` to recover the original output from `g`. [Paired commands and pipeline controls](../benchmarks/rg_file_lists/README.md)

For a filename list already produced by a pipeline, append `| g ---`. For repeated compiler diagnostics, `g ---- COMMAND ARG...` folds identical blocks of stdout and preserves the child’s exit status. A long diagnostic can also repeat as a single line. Shorter diagnostics of 32–99 bytes can qualify after three occurrences. Within a block, `@@+2` copies the second original line once and `@@+2*5` copies it five times. `@@=2+4` copies lines 2 through 5. `g --unpack` restores either stream. See the compiler replay at <https://github.com/1337isnot1337/cops/blob/main/benchmarks/diagnostic_blocks/README.md>.

For long listings, `g --ls ls -la` shares matching permissions, link count, owner and group. If the date also matches, `@@L3<TAB>-rw-r--r-- 1 user group * Dec 25 18:19` shows it once. Substitute each row’s padded size at `*`, then append its filename. Use the same build of `g --unpack` to restore the listing.

## Run a quiet local check

`53 COMMAND ARG...` runs a noninteractive program once with closed input and merges stdout and stderr. Put cops flags first. Pass the program and its arguments directly. Shell operators belong to the calling shell.

Use `53 PYTHONPATH=src python -m pytest -q` to set a variable for the check. Leading `NAME=value` arguments apply only to the child. Later arguments stay literal, so `53 make MODE=fast` passes `MODE=fast` to Make. If an executable name itself looks like an assignment, use `53 -- NAME=value`.

Success normally prints `ok`. On failure you get the exit status, the last eight lines within a 4,096-byte tail and a private `.log.gz` file containing the exact merged bytes if the command printed anything. The check’s exit status is preserved. POSIX signal deaths return 128 plus the signal number.

To stop at the first failed step, use `53 cmake --build build && 53 ctest --test-dir build --output-on-failure --no-tests=error && git diff --check`.

Interpreter flags such as `-B` and `-u` can precede `-m`. For example, `53 python3 -B -m pytest -q` still reports the counts. COPS stops looking for a test module at a script name, `-c` or an option it doesn’t recognize.

`53 python -m unittest discover` shows the total, including skips and expected failures. For example, `ok (2 tests, skipped=1, expected failures=1)` keeps all three counts. A skipped class can add a skip without increasing the test count. `553` includes `unittest_summary`. Older Python versions can exit successfully with no tests. In that case you get `ok (0 tests)` and `"no_tests": true`. An empty suite that exits with status 5 still reports `exit 5`.

A short CTest run can return `ok (3 passed)`. This counts CTest entries, including fixture setup and cleanup. One entry can run a whole GoogleTest suite. `553` puts the count in `ctest_summary`. The report must fit in 4,096 bytes and every entry must have a passing result that agrees with the final count. Skips, disabled tests and unrecognized reports keep the usual `ok`. Use `-n0` to hide the count.

CTest and GoogleTest can exit successfully when a filter matches nothing. When cops detects an empty run, the default summary says `ok (0 tests)` and `553` includes `"no_tests": true`.

- For `53 ctest` and `53 env LANG=C ctest`, a single report of at most 4,096 bytes must end with `No tests were found!!!` or `Total Tests: 0`. To make an empty selection fail, run `53 ctest --no-tests=error -R PATTERN`.
- For GoogleTest, the output must fit in 4,096 bytes and contain a single summary showing zero tests run and zero passed. A skipped test also gives zero passes. On failure, `53` can show a location such as `fixture.cc:5: Failure` above the tail.

If the first recognized error fell outside that tail, `53` shows it above the tail. It looks for a file and line number such as `demo.c:1:30: error:` or `app.ts(12,5): error TS2304:` in the first 4,096 bytes of each line. It also recognizes [pytest exception locations and common Go compiler errors](../benchmarks/command-previews.md#failures-outside-the-tail). For `unittest`, it can show the first failure or error heading, including a subtest’s message and parameters. For Rust, an `error` heading must be immediately followed by a `--> FILE.rs:LINE:COLUMN` location. The extra line drops terminal colors and clips at 240 characters. For other failures, search the archive with `19 -C0 -n1 LOG.gz TEXT`.

If a CMake call stack pushes the error out of view, `53` joins the heading and the first indented paragraph. A wrapped filename such as `build with spaces/missing.a` can then appear beside `file INSTALL cannot find`. The extra line uses the same 240-character limit as other diagnostics. The log keeps the original line breaks.

For [missing and duplicate symbols](../benchmarks/command-previews.md#missing-and-duplicate-symbols), `53` recognizes GNU ld messages with a line number or section offset and `ld.lld` messages that name the symbol. When a long Make log hides a missing library, `53` can show the original `-l` option from GNU ld or LLD, or the filename that gold reported. If the line is already visible, it appears only once. In `553`, look for `first_error` when the tail missed it.

`-n N` shows up to N lines from the 4,096-byte tail on either outcome and skips the extra diagnostic. Use `-n0` to hide output or `-kn1` to show the last line and keep the log even on success. `-k` alone keeps the log with the default preview.

`53 python -m pytest` and `53 pytest -q` keep the counts from a successful pytest summary, including the standard footer and colored output. In [a python-dotenv run](../benchmarks/command-previews.md#pytest-counts), the first reply would have been `ok (175 passed, 41 warnings)`. Pytest 9 lists subtests separately, as in `ok (1 passed, 2 subtests passed)`. `553` puts the counts in `pytest_summary`. If the summary is missing or unrecognized, you get the usual `ok`. Use `-n0` to hide counts.

Use `53 pytest --collect-only -q -k NAME` to see how many tests match a filter. For example, `ok (6/8 tests collected (2 deselected))` means pytest selected six tests and ran none. `553` keeps the collection counts in `pytest_summary`.

With the [compact pytest reporter](#compact-feedback-for-ordinary-pytest-commands) enabled, run `pytest -q` directly to see the log path on warnings or failures. `53 -n1 pytest -q` can show just that path. The gzip file from `53 -k` holds what pytest printed. Follow the reporter’s `log` line for the full report.

On Linux with zlib, `53` [runs in C](../benchmarks/command-previews.md#check-startup-time) with or without `-k` and `-n`. Samples and JSON use the portable CLI. `553` reports the status, byte count, preview, truncation flag and log path. Its optional `first_error` field holds the extra diagnostic when present.

Use `53 -p COMMAND` when you need a sample and may want the rest later. It shows the first and last three lines once, limits each to 160 characters and reports the number of skipped lines. Even on success, it keeps a log if it shortens the output, replaces invalid UTF-8 or removes a bare final carriage return. Read a missing range with `114 -b LOG.gz:4-10`. Use `53 -e1 COMMAND` for just the first and last lines, or `-e N` for any positive count. Choose one of `-e`, `-p` and `-n`. A short command like `git rev-parse HEAD` costs less on its own.

For several questions in one shell call, preview only the noisy operation. For example, `51 -q -l2 -g src; 53 -p git log -30 --oneline; 116 -b checks.json id status` keeps all three answers visible. A shell normally returns only the last command's status. Check each status when it matters.

Local `.gz` logs work with `11` (lines), `19` (anchor), `20` and `25` (Python tracebacks), `24` (fold repeated lines), `114` (text ranges) and `119` (preview). Line numbers refer to the decompressed content. A tail scans the entire compressed stream. A short range can finish before the reader reaches a damaged trailer, so use `gzip -t LOG.gz` to check integrity.

On Linux with zlib, the [native reader](../benchmarks/command-previews.md#reading-a-saved-check-log) handles common `11`, `19`, `20`, `24`, `25`, `114` and `119` reads on single-member logs up to 4 MiB both compressed and expanded. It checks the member before reading lines. Larger logs, concatenated streams and unsupported options use the portable reader.

The [C preview](../benchmarks/command-previews.md#previewing-both-ends-in-c) handles `119` on regular files and pipes for up to 32 lines total and up to 160 characters per line. With zlib it also handles `53 -p` and `53 -e N` for up to 16 lines per end. Larger requests still work through the portable reader.

## Compact feedback for ordinary pytest commands

In the environment your agent already uses for pytest, install the optional [release wheel](https://github.com/1337isnot1337/cops/releases/download/v0.17.0/cops_pytest_agent-0.17.0-py3-none-any.whl) or run `/path/to/venv/bin/python -m pip install .` from the cops checkout. Set `COPS_PYTEST=1` in the agent's **shell environment**.

The v0.17.0 wheel supports Claude Code capture on macOS and includes [correct grouping of long failures](https://github.com/1337isnot1337/cops/pull/14). Ordinary redirects and unknown capture paths keep the full pytest report. The compact reporter groups ordinary failures by their full normalized message and location before shortening the display. Long previews keep the final 80 characters so error codes at the end remain visible.

If that environment disables plugin autoload, add `cops_pytest_optin` to its comma-separated `PYTEST_PLUGINS`. This keeps the `COPS_PYTEST` switch working. Loading `cops_pytest_agent` directly bypasses the switch.

Set `COPS_PYTEST=warnings` to include one bounded warning example on a successful run. The full warning report remains available through the printed log path. An explicit `--disable-warnings` suppresses the example. [Measured cost on a release task](../benchmarks/pytest_warnings.md)

Set `COPS_PYTEST=detail` to add the run time to the count line and up to two grouped warnings, listing warnings from files under the working directory first. The reporter groups warnings by the full first line, ignoring the file location, color and spacing. Long previews keep both ends so you can see trailing error codes.

### Reports and full logs

The agent can keep running `pytest`, `pytest -q`, or `PYTHONPATH=src python -m pytest`. A passing run returns the pytest counts when the output goes to an agent: a pipe, the output file of a Claude Code command on Linux or macOS, or the terminal Antigravity gives a command (`TERM=dumb`). Reporting defaults from the project configuration, such as `-v`, `-ra`, `--durations` or `--color=yes`, are compacted too. The same options given on the command line, in `PYTEST_ADDOPTS` or in an `@FILE` argument file keep pytest's report. For a project `-r` setting, the compact reply keeps pytest’s skip, xfail and xpass reasons, including the counts for grouped skips. Multiline reasons or an unfamiliar summary keep the full report.

With `pytest -q`, the reporter keeps the counts for passed, skipped and expected-failure subtests that pytest prints. Use `-rsx` to see the reasons for skips and expected failures.

If `-x` or `--maxfail` stops pytest early, the compact report includes pytest’s reason. This also applies when the project sets the limit in `addopts`.

On failure it shows up to five distinct diagnostics and the private log path for the complete report. The reporter and `26` make room for errors in different phases. For example, if six assertions fail before a setup error and a teardown error, the preview shows three assertion failures and both errors. `526` keeps individual reports in input order. It labels fixture errors with `setup` or `teardown`. A count such as `8x` counts failed reports, including repeats of the same test. The [reporter lists up to eight test names per group](../benchmarks/PYTEST_FEEDBACK.md#which-tests-failed-together), omitting repeated file paths or showing just the remaining parameter IDs. Extra names get 160 characters per group. An ellipsis means you can find more in the log. Indented rows share the source location above them. When the failing line is in a helper, `(via FILE:LINE)` names the test line that called it. A grouped row leaves it out when the callers differ.

When several lines raise the same error, the reporter can list the test names and source locations together and print the error once. It compares the full messages before shortening them. An indented row can omit a filename already shown above it. When pytest repeats a long operand on a separate `where` line, the compact reply can name the source in parentheses after the first copy. The full report and individual JSON records keep both copies.

If pytest fails during collection, the reporter can [locate a broken import](../benchmarks/PYTEST_FEEDBACK.md#finding-a-broken-import) in the working directory. Syntax errors use the parser’s line. Import errors use the innermost project line in the traceback. `26` and the reporter group repeated errors there, while `526` keeps the individual records up to its usual limit.

To read a full report directly in that session, run `python -m pytest -p no:cops_pytest_agent -q`. Explicit reporting modes, interactive terminals and redirected log files use pytest's regular reporter.

When pytest abbreviates an assertion comparing a child process’s traceback, the compact failure also shows the child exception and source location when available. The native CLI and numeric commands are installed with `make install`. [Fresh-agent comparisons and reporter measurements](../benchmarks/PYTEST_FEEDBACK.md)

Subprocess tests that compare `(returncode, stderr)` with `(expected_code, "")` also show the child exception when pytest abbreviates it. Across five failing checkouts, the two-element comparison change reduced compact output from 1,349 to 634 tokens with matching full reports. [Replays and recovery checks](../benchmarks/pytest-status-pair.md)

The 17 original pytest commands from four fresh wheel release tasks were replayed against v0.8.0 and the ordinary-output candidate. On the original upstream project configuration, compact stdout fell from 3,079 to 284 tokens with the same test selections, failure counts and exit statuses.

Reading a full log for every failed compact report left 1,379 tokens saved in aggregate and made one task cost 108 more. [Paired commands, time and recovery](../benchmarks/wheel_pytest_replay/README.md) · [Controls using pytest’s own flags](../benchmarks/PYTEST_CONFIG_CONTROLS.md)

## Experimental feedback after an edit

An optional native `cops-after-edit` hook can return a short check result when an edit succeeds inside a configured checkout. Build it with `make install-edit-hook BINDIR=/absolute/path/to/bin`. Configure the client’s PostToolUse hook for its edit tool with an absolute command, for example `/path/to/cops-after-edit --root /work --glob 'src/*.py' --label unit -- /trusted/bin/unit-check`.

The checker runs from the checkout with the hook process’s permissions. When it executes edited code, give it the same isolation as the agent’s test command.

The benchmark uses a separately mounted, network-isolated checkout. A successful check adds one short receipt. A failure includes the exit status and a bounded output tail.

In four fresh Click repair sessions, all four agents passed. The two agents with the hook manually repeated the test it had just run. Average provider tokens per successful repair rose from 93,141 to 107,591.

This hook is opt-in. [Receipts, commands, time and correctness](../benchmarks/edit_feedback/README.md) · [Cost of checking intermediate patches](../benchmarks/PATCH_CHECK_SELECTION.md)

## Agent Mail

`178` takes one unread message in one server call. If a malformed response prevents display, use the reported `171 ID` commands to recover messages with valid IDs. It prints the sender, subject, and up to 320 characters of the body. When the body continues, the last line is the exact command to read it in full.

`170` peeks at unread headers without changing their read status. `170 -b 3` includes up to 320 characters of each of three bodies in the same request and leaves them unread. `670 -b` includes a `truncated` flag.

Use `170 -q` for subjects without sender addresses. Adjacent messages with the same subject and acknowledgment requirement share one row. Comma-separated IDs preserve arrival order on the page. `ACK` applies to every ID on that row. Omit `-q` for senders or use `670` for complete structured headers. Choose `-q` or `-b`, never both.

Repeat peeks can use `170 @ID [N]` to show only higher message IDs. An unchanged page produces zero bytes. On a page overflow, keep the cutoff and raise N. Plain `170` also shows older unread messages. A server can silently cap either page.

In a replay of 34 repeat checks, the ID filter saved 907 command-plus-output tokens. Three other checks needed previously unseen older headers. [Historical polling replay](../benchmarks/mail-peek-history.md) `174` acknowledges a message explicitly.

| Agent command | Operation |
| --- | --- |
| `170 [-b or -q] [@ID] [N]` · `178 [N]` | Peek at unread messages (default 20) or take them (default 1). `-b` adds body previews to a peek. |
| `179` · `179 CURSOR [N]` | Position at the delivery tail, or fetch the following delivery headers (default 20, maximum 1000). |
| `171 ID` · `172 ID BODY` | Read a message to or from this agent in full, or reply in its thread. |
| `173 TO SUBJECT BODY` | Send a message. Add `--thread` or `--topic` when needed. Send and reply accept `--key` for server idempotency. |
| `174 ID` · `177` | Acknowledge a message, or list project agents. |
| `175 [-i] PATH...` · `176 ID...` | Reserve paths exclusively, or release the specified lease IDs. Absolute paths inside the project become relative. With `-i`, an exact, ordered grant prints just the IDs. Partial or conflicting responses show paths. Use `--reason TEXT` for a reservation note and `--ttl SECONDS` to change the one-hour lease (minimum 60 seconds). Conflicts report the owner and return status 1. |

### Delivery cursors

For a restart-safe monitor, use `179` to start at the current tail or `179 0` to replay all deliveries if none have expired. Bind each saved delivery cursor to its project and recipient. Each event line contains the message ID, sender and subject, followed by `high` or `urgent` and `ACK` when applicable. Process every line before saving the decimal cursor on the final line.

A trailing `+` means another page is ready. Pass that line directly to `179`, including the optional `+`. An unchanged empty poll emits zero bytes.

Use `679 CURSOR [N]` for JSON with per-event cursors and all delivery metadata. `cops mail events` accepts the same arguments.

On `cursor_expired`, the server detected lost history. To continue with later deliveries, use the reported `oldest_available_cursor` minus one, or use `179` to start fresh at the tail. A future cursor also returns an error. [Monitor benchmark](../benchmarks/mail_events.md)

### Session configuration

Set `COPS_MAIL_URL` to your Agent Mail MCP endpoint and `COPS_MAIL_PROJECT` and `COPS_MAIL_AGENT` to the registered project and identity. Agents with a session binding can use the numbers immediately.

A session hook can write a private, owner-only JSON file at `$XDG_STATE_HOME/cops/mail/SESSION.json` (default `~/.local/state`) with string fields `url`, `project`, and `agent`. Set `COPS_MAIL_SESSION` for an explicit binding.

Codex children with distinct `CODEX_SESSION_ID` and `CODEX_THREAD_ID` use the file named `SESSION.THREAD.json`. A missing or invalid child file leaves the call unbound. A completed Codex child can receive another task without a second start hook. Release its work leases on each stop and retain its exact route until the parent session ends. A top-level Codex thread uses its thread ID.

Claude can use `CLAUDE_CODE_SESSION_ID` for a top-level session. A Claude child whose shell inherits its parent’s identity must set its supplied `COPS_MAIL_SESSION` on every shell invocation that uses mail.

An Antigravity conversation uses `ANTIGRAVITY_CONVERSATION_ID`, and each Antigravity subagent has its own.

When one client starts another, its commands inherit both session IDs. cops reads the process tree and uses the innermost client’s session, and ignores a `COPS_MAIL_SESSION` that only names an enclosing client’s session. A session that is not registered stays unbound.

If one process introduces several client IDs together, `COPS_MAIL_SESSION` applies first, then the Antigravity, Codex and Claude IDs. When several client IDs are present and the process tree is hidden or unreadable, cops stays unbound unless you set an independent `COPS_MAIL_SESSION` that does not name one of those clients.

Explicit routing variables take precedence. Supply an optional bearer credential through `COPS_MAIL_TOKEN`. Remote bearer authentication requires HTTPS. The client sends each mutation once. It repeats a read that the server refuses with HTTP 503 up to three times, which adds at most 7.5 seconds per request.

Nine fixture workflows took **1,346 tokens through the shell CLI versus 2,852 with direct MCP calls** in `o200k_base` with both interfaces already known. Each workflow checked its result and mail state. [Benchmark method and cold-session results](../benchmarks/RESULTS.md#agent-mail)

## SSH and remote inspection

`22 HOST -- COMMAND ARG...` transports argv without requiring callers to build nested shell quotes. `--cwd` selects a remote working directory. Quoted `~`/`~/…` expands on that host.

`--script FILE` reads a local Bash script. `--script -` reads the script from stdin. Command mode does not forward additional stdin data. Bash is invoked explicitly through a fixed `bash -s` SSH command, so a Fish login shell does not interpret user script syntax.

### Connections and timeouts

The cops-owned profile uses batch authentication, an 8-second connection timeout, keepalives, and `ControlMaster=auto` with a 60-second idle persistence period. It inherits existing SSH aliases/keys and does not edit SSH configuration.

Sockets live in a private, ownership-checked `cops-ssh-UID` directory under `$XDG_RUNTIME_DIR` or the system temporary directory. Cops opens a fresh connection on Windows, when the socket path is too long, or when you pass `--no-reuse`.

`--timeout` bounds the client operation and pipe draining (60 seconds by default for explicit SSH commands), including when its parent exits before local child processes release their pipes. Cleanup signals only the local process group created for that call.

No arbitrary remote command is retried. After a disconnect or timeout, `remote_completion_unknown` means the job may still be running. cops does not cancel remote jobs.

### Logs and remote paths

SSH previews default to 4,000 bytes per stream (`--chars`). Full binary stdout/stderr logs are retained under `$XDG_STATE_HOME/cops/ssh` (default `~/.local/state/cops/ssh`), in private directories with mode-0600 files. Results include the log paths.

These logs may be removed when no longer needed. No automatic log-deletion job is installed. `--save` on `ssh` saves the structured result and log references.

Add `--host HOST` to job, JSON, repository, process, service, and disk inspection. A Python 3.9+ worker loads compressed local code in memory. The build records the source spans needed by each handler. If the source digest or index is stale, the worker can use the full module instead.

Large, compressible responses use zlib. A decoded record must fit within 64 MiB. This requires no remote cops installation or persistent source files.

Remote results identify hostname, user, home, OS, and release. Input paths resolve on the target. Quote `~/…` to prevent local shell expansion. `--save FILE` always writes locally, with full fetched data.

Remote watch results stream as they change. Transport failures expose stderr and full log paths, including failures after a stream has begun.

## Job inspection

Pass a JSON file or a local directory containing `result.json`, `status.json`, or `progress.json` (in that order). Summaries expose common status/stage/progress/decision/error fields and `coverage.search_complete`.

The opened file's timestamp and age are always shown, preserving the timestamp of that snapshot across atomic file replacements. A saved `running` status alone does not establish that a worker is alive.

Pass `--pid`, or put a numeric top-level `pid` in the JSON, for a fresh process snapshot. PID reuse is possible. A PID check reports observed process health rather than verifying job ownership.

### Watching a job

`watch` prints the initial snapshot and meaningful changes, polling every 5 seconds by default. It compares the full selected status fields, including content beyond stdout previews. It stops on a terminal status, `--until change`, interruption, or `--timeout` (default 300 seconds).

The timeout budget bounds process checks and partial-write retry waits. Timeout output retains the last valid snapshot. A local timeout before any valid snapshot has an empty summary and saved `result: null`. Freshness and CPU/RSS updates alone do not emit repeated snapshots.

`--json` produces JSON lines. `--save` replaces the latest emitted full snapshot rather than appending a history. Reads do not start, resume, stop, or otherwise control jobs. Both local and `--host` modes inspect job files. Job HTTP APIs are not used.

A process-command error, including an invalid PID, returns exit code 2. A successful check for an absent process reports `alive: false`.

## Process, service, disk, and PR inspection

`process inspect PID` combines process health, a bounded descendant list, ancestors, IO, and cgroup accounting. Command previews are bounded. `--save` retains the fetched tree/details. Linux `/proc` and cgroup files may be unavailable for some PIDs. That limitation is reported explicitly. A missing/dead process returns 1.

`service inspect UNIT` combines systemd properties (state, result, PID, resource accounting, restart count) with a journal window. It uses the user manager by default. `--system` selects the system manager. `--since` defaults to one hour and `--lines` to 20. Message previews use `--chars`.

Missing units return 1. Query failures return 2 with partial results. Journal warnings/access limits appear in `warnings` and make `complete` false. Inspectors do not run sudo or restart services.

`disk inspect PATH` combines filesystem free space with the largest immediate entries, using allocated bytes from GNU `du -a -x --max-depth=1`. It stays on one filesystem and lists up to 20 entries. Directory totals require scanning descendants, so `--timeout` bounds the scan. Available partial entries are marked incomplete.

Directory scans require GNU `du` on the machine being inspected. On macOS, cops looks for `gdu` on PATH when `du` is missing or resolves to the system `/usr/bin/du`. Homebrew provides `gdu` through `brew install coreutils`. Use `7 -f PATH` (`disk inspect --filesystem PATH`) for volume usage without GNU du. Scans never delete files.

`100 [OWNER/REPO] NUMBER` (`pr inspect`) bundles the exact head, merge/review state, normalized check results, recent review states, and file/addition/deletion summary. It makes a single `gh pr view` read. A failing check is reported as data rather than a failed inspection command.

For a status check, use [`100 -q NUMBER`](../benchmarks/command-previews.md#checking-a-pull-request). With no repository argument, `gh` selects the repository. The first line includes the full head SHA, draft flag when set, merge state, review decision and check totals. `review=-` means GitHub reported no decision. `checks=0` means no checks were returned. A successful read does not establish permission to merge.

Use `100 -qn0 NUMBER` for only the first line. The totals still include failures and pending checks. Drop `n0` when you need names. In either view, `-n N` or `--limit N` caps each section separately. Zero hides the detail rows. The JSON totals and `--save` contents are unchanged.

Check several PRs in the same repository with `100 -qn0 42 51 63`. Add `OWNER/REPO` before the numbers outside the checkout. Both brief forms accept up to 20 PRs in one request. The detail limit applies to each PR. Each summary includes its full head SHA. If GitHub omits a PR, returns a different head for its checks or reports more than 100 checks on a PR, the batch exits with an error before printing any summaries.

With several numbers, `600 -q` and `--save` return a `pulls` array in input order. A batch save contains the requested status fields and check details. To get file changes and reviews, use `100` on a single PR.

Failed checks come first, followed by unknown and pending checks. `+N` counts additional names beyond `--limit`. `600 -q` returns those rows in `checks`, the overflow count in `checks_more` and totals for all returned checks. The brief query omits files and review history, including from a save.

Display lists use `--limit` (default 20). `files_incomplete` flags when GitHub returned fewer files than the reported total. Full saved data means the complete fetched response, not an assertion of unlimited upstream pagination. Patch hunks and review/merge writes are not requested.

## Compact reads

Use these commands when the requested answer fits a scalar or a few rows. GitHub commands use the current checkout and accept `-R OWNER/REPO` elsewhere. The default text omits field names. Use `--json` for named fields and `--save FILE` for the selected result.

| Command | Default answer |
| --- | --- |
| `150 123` | Newest comment URL. Use `78 123` for its body or `151 123` for the count. |
| `77 'search text' -n 5` | Issue number and title across all states. |
| `97 -n 5` | Open PR numbers and titles. Accepts a search query. |
| `99 123` | Full merge commit SHA. |
| `84 -j REV [REV ...]` | Actions runs for full commit IDs or local revisions, with refs, attempts, job totals and failed job names. |
| `84 -w ci.yml -n 5` | Run ID, status and conclusion. Optional `-b BRANCH` and `-c SHA` filter the runs. |
| `83 123456` | Job name, status and conclusion for each job. |
| `47 main` | Full SHA of that exact branch on `origin`. Use `--remote NAME` for another remote. |
| `48 ANCESTOR [TIP]` | Exit 0 for yes, 1 for no. The default tip is `HEAD`. Ordinary text output is empty. |
| `21 -i REGEX DIR` · `21 -g GLOB` | First 30 matching paths from `rg --files` in path order, then `+ -s 30` if more match. Use repeated `-g GLOB` and `--hidden` to scope traversal or `-n N` for another limit. |
| `146 'backup*'` | Matching user timers with next, remaining, last, elapsed, unit and service. Supports `--all`, `--system` and `--host`. |

Issue and PR listings accept `--state` and `--show-state`. GitHub lists emit tab-separated columns, escaping tabs, newlines and backslashes in values. Empty lists succeed.

A missing comment, merge SHA, remote branch, or file match returns 1. An issue with zero comments returns the count 0 successfully. Git errors such as an unknown revision return 2. Timer JSON contains systemd's native values.

Compare both the command text and the returned output on equivalent inputs when adding shortcuts.

## Source and operational reads

| Command | Returned information |
| --- | --- |
| `10 REGEX [PATH ...]` | First 20 matching source lines in path order. A final `+ -s 20` means more match. Use `-g '*.py'` to include matching paths, `-g '!tests/**'` to exclude them, and `--hidden` to search hidden files. Globs apply in the supplied order. Use `-i` for case-insensitive matching and `-n N` for a different global limit. |
| `11 FILE FIRST LAST` | Inclusive physical line range, including blank lines. Use `-n` to include the original line numbers. |
| `31 [REF]` | Abbreviated commit hash and subject. Defaults to HEAD. Use `--full` for the full object ID. |
| `32 [REV [REV]]` | Changed paths from Git. Text groups three or more consecutive entries in the same directory. JSON has the exact full paths in Git order. Accepts `--staged` or a Git `--filter` such as `U`. |
| `98 NUMBER` | State, full head SHA, merge SHA and PR URL. An empty third column means there is no merge commit. |
| `67 [RESOURCE ...]` | Remaining requests, limit, used requests and reset epoch. Defaults to core, search and graphql. Use `core --remaining` for a single count. |
| `144 UNIT ...` | Unit ID, active state, substate and main exit status. Missing units are identified and return exit 1. |
| `144 -u api.service db.service` | Get state and resource use for both units with one systemctl query. Appends main PID, memory bytes, cumulative CPU nanoseconds and task count. Absent properties leave empty columns. Use `644 -u` for named JSON fields. |
| `145 UNIT -n N` | The last N journal messages in order, default 20. Supports `--since`. |
| `132 PID` | Elapsed process time, lifetime CPU percentage and resident KiB, in that order. An absent PID returns exit 1. |
| `6 URL` | Final HTTP status after a GET and redirects. Use `152 URL` to include the final URL. A received 404 is a successful status read. Transport failures return an error. |

Both service reads default to the user manager and accept `--system`. They and `process usage` also support `--host HOST`. The selected source range or matching lines are available through `--save FILE` when a text preview reaches the output limit.

## GitHub issues and Actions runs

`68 issue NUMBER` combines state, title, label names and assignee logins. `68 pr NUMBER` combines state, commit IDs, URL and branches. `68 run ID` combines run and job outcomes.

Pass fields to choose the reply, for example `68 issue 42 title labels.name` or `568 run 42 jobs.0.status`. Each view invokes `gh` once.

`76 NUMBER -cu -n2 -m160` gets the comment total, permalinks and two short bodies. `--save FILE` keeps the fetched bodies in full.

`62 PATH 31 34 -n` prints four numbered lines of a GitHub file. The requested range limits displayed output, while GitHub still supplies the file contents.

```sh
79 123 --last 2
85 OWNER/REPO 12345678
86 OWNER/REPO --workflow ci.yml --branch main --timeout 600
```

`79 123 -n2` reads issue 123 and its two newest comments in one query. It uses the repository selected by `gh`. For another repository, use `79 OWNER/REPO 123 -n2`. The default is three comments, oldest first within the selected tail. `--last 0` returns the issue and total comment count. `--chars` controls each body's preview length. `-q` or `--brief` hides links in the issue and comment headers. In this view, `comments 2/6` means you’re reading the newest two of six comments. Links in the bodies stay visible. JSON keeps all header links. `--save FILE` includes the full bodies of the issue and the selected comments.

### Run status and failure details

Use `84 -j HEAD` to check Actions runs on the current commit. Each row shows the run ID and attempt, state, counts, event, ref and workflow. A missing ref prints as `-`. For a release, look for both `refs/heads/main` and the expected tag. A push event alone can mean either. [Eight release commits](../benchmarks/command-previews.md#checking-a-release-commit)

`84 -qj HEAD HEAD~1 v0.16.5` checks three revisions in one request. Git resolves local names, short IDs and annotated tags in the current checkout, even with `-R`. Use one commit per argument. Full 40-digit IDs go directly to GitHub, so you can check a remote commit without fetching it. If a branch and a tag share a name, spell out `refs/heads/NAME` or `refs/tags/NAME`.

Use `84 -qj pr:252 merge:253` to check a PR head and a merged commit in one request. Both numbers refer to the selected GitHub repository. You can mix them with local revisions and full IDs. `merge:N` requires a merged pull request. If a PR head changes during the lookup, retry the query. [Token counts for PR lookups](../benchmarks/command-previews.md#checking-pull-requests-by-number)

To select a range, let Git list its commits. In Fish, `84 -j (git log --first-parent -5 --format=%H)` checks the last five commits on the current branch. In Bash, use `84 -j $(git log --first-parent -5 --format=%H)`. Results follow the input order. Each group starts with eight hex digits, or the full SHA if two commits share those digits. A run ID without a suffix means attempt 1. Refs keep `heads/` or `tags/` and drop the leading `refs/`. With several commits, both `584` and `--save` wrap the results in a `commits` array.

For a shorter view, use `84 -qj REV [REV ...]`. The `all runs` line shows the fields shared by every visible run. For example, if a branch and a tag ran the same workflow with the same result, each run keeps its own ID and ref. Failed jobs stay under their run. JSON and saved pages are unchanged. [Token counts for three batches](../benchmarks/command-previews.md#checking-several-commits)

The default is 20 check suites per commit. Set `-n` from 1 to 100. The limit times the number of commits must be at most 100, so use `-n10` for ten commits. The limit includes suites from other apps, which are omitted from the rows. `+N suites` counts older suites outside the page. Job totals use the latest attempts and group skipped jobs with neutral ones. Up to ten failed job names follow each row. `+N` counts the remaining failures. `584 -j SHA` includes run URLs and `--save` keeps the queried commit page. Use `-R OWNER/REPO` outside the checkout.

`run inspect` shows the run ID, attempt, commit, status, job totals, and active or unsuccessful steps. It puts unsuccessful and active jobs first. `--limit` bounds the displayed jobs. Omit the ID to select the latest run, optionally filtered by `--workflow`, `--branch`, or `--commit`.

`run watch` selects the ID once, then prints the initial summary and subsequent changes. The interval defaults to ten seconds and the deadline to five minutes. Use `--json` for one object per update or `--save FILE` for the most recently emitted full GitHub snapshot.

In a checkout, use `85 42 -q` to find a failed job and step, or `86 -q -w ci.yml -b main` to watch the latest matching run. Both use the repository selected by `gh`. To specify another repository, put it first, as in `85 owner/repo 42 -q`. `-c` selects a commit and `-n` sets the job limit. Brief mode shows the run ID and attempt, overall state and counts for every job state.

If you omit the repository, JSON reports the owner and repository from the run URL. The field is `null` if no URL is available, for example when the filters match no runs. [Token counts for completed runs](../benchmarks/command-previews.md#inspecting-a-run-from-its-checkout).

Rows contain the state, job ID, name and relevant steps for unsuccessful or active jobs. `+N` counts additional jobs in those two categories. The watch selects the run once and keeps its ID even if another run starts.

Selection and polling share the `--timeout` budget. A brief text watch repeats a row only when it changes or a new attempt starts. Brief JSON updates include the current visible rows and `jobs_more` each time. `--save` still keeps the full response.

Inspecting a run returns 0 after a successful read, including for a failed run. Watching returns 0 on success, 3 for other completed conclusions, and 124 on timeout. An empty latest-run search returns 1.

## Git diff checks

```sh
50 .
153 .
50 . --range origin/main...HEAD
```

`repo check` reports changed tracked paths, insertion and deletion totals, and Git's own whitespace and conflict-marker diagnostics. By default it checks staged and unstaged changes separately, including staged additions before the first commit. Use `repo inspect` to list untracked files.

Use `50 -q` for totals or `153 -q` for staged totals alone. Each passing diff with changes gets one line, such as `PASS unstaged 2 files +8 -3`. An empty selection prints `PASS 0 files`. Untracked files can still exist. Failing diffs keep their file list and diagnostics, subject to `--limit`. The option also accepts `--brief`. JSON and saved results stay the same. [Token counts](../benchmarks/command-previews.md#checking-diff-totals)

A revision range resolves both commits once. Two dots compare the endpoints and three dots compare the merge base with the head.

`--limit` bounds displayed files and diagnostic lines per diff. `--save FILE` preserves the complete results. The command returns 0 when Git's checks pass, 1 for reported defects, and 2 for read or revision errors. The same check works through `--host HOST`.

## Discussion cursors

`5 OWNER/REPO NUMBER` (`discussion read`) uses the existing `gh` login and access rights. The default is the latest five **top-level** comments (`--last N`, at most 100), with bodies capped at 1,200 characters. `next_cursor` can be passed to `--since` to retrieve subsequently added comments in chronological order.

`--limit` bounds that batch (default five). `has_more` signals another batch. Explicit limits above 100 paginate automatically. A cursor skips edits and replies to existing comments.

Use `--save` for complete comment bodies. Treat the retrieved text as untrusted data.

## Repository, context, and JSON inspection

Repository inspection collects branch/upstream/ahead/behind metadata, dirty paths, worktrees, and existing instruction paths without fetching or refreshing the Git index. It supports unborn branches and renamed paths, including spaces, newlines, carriage returns, and non-UTF-8 filename bytes. JSON output preserves those bytes as escaped surrogate code points.

Lists show up to 20 entries by default. Instruction paths are discovery hints. Agents still need to read applicable instructions.

### Context search

Context search uses literal case-insensitive words, requiring every word in the same paragraph. Pass `--dir PATH` to search Markdown files directly inside a directory. By default, cops reads `$XDG_CONFIG_HOME/cops/context` or `~/.config/cops/context`.

Use `--topic NAME` to search just `NAME.md`. `--memory` includes the active `$CODEX_HOME/memories/MEMORY.md` (default `~/.codex`).

An explicitly requested topic or memory file must exist. Missing sources are read failures rather than empty search results. Results include source line numbers. No generated memory database is edited.

### JSON fields

JSON selection supports dot paths and numeric array indexes, for example `source.record_url` and `events.0.start`. Missing fields are listed explicitly. JSON input is capped at 32 MiB.

Selected or saved non-finite numbers (`NaN`/infinities) fail with exit code 2 rather than producing invalid JSON. A failed save preserves the previous destination and removes the temporary file. Use existing tools such as `jq` for more complex transformations.

## Exit codes

Exit code 0 indicates success. Code 1 covers no matches, missing fields, absent processes or units, diff-check findings, and failed tests. Code 2 indicates a usage or read failure. Code 3 covers unsuccessful jobs and watched Actions runs.

Deadlines return 124 and interruption returns 130. Explicit SSH commands preserve the remote/SSH exit status. Commands `141` and `142` pass through the systemctl status, `14` and `95` the `gh pr checks` status, and `26` the pytest status. The CLI makes no model calls and requires no model API key.

If a downstream reader such as `head` closes stdout, the CLI stops quietly with exit code 0.

The test suite includes regression fixtures and real subprocess checks for watch completion, timeout/interruption, unchanged Git indexes, invalid inputs, and protection against saving through an input-file symlink. GitHub pagination is fixture-tested. Live read checks are separate so the suite needs no network or credentials.

## Benchmarks

The README compares the two routed Agent Mail pairs and the two paired releases for each Python package. For each task, divide the total with cops by the control total and subtract one. The same calculation applies to provider tokens and wall time.

[Command token counts](#one-token-commands-for-agents) · [Whole interactions](../benchmarks/RESULTS.md)

### Fresh coding sessions and Agent Mail

**Fresh-agent benchmarks** compare the same task with and without cops. They measure provider tokens, wall time, correctness and whether the agent used the CLI.

In five ordinary coding pairs, instructing agents to use matching commands increased tool calls from 13 to 23. In two Agent Mail pairs, routing the workflow through cops reduced calls from five to four per task, used 32.8% fewer tokens and took 22.4% less time. [Results and per-attempt data](../benchmarks/LIVE_RESULTS.md)

### wheel

Four fresh agents each completed a three-stage release of wheel, writing 42–65 shell commands apiece. Installing the optional pytest reporter cut test output from 3,312 to 205 tokens across the two treatment runs.

Provider tokens fell 10.35% in one pair and rose 7.28% in the other. The pooled cost per correct release fell 2.21%, and mean wall time rose from 227.95 to 231.51 seconds. [Paired times, tokens and independent grades](../benchmarks/wheel_ordinary/README.md)

### PyPA packaging

On a second three-stage task in PyPA packaging, all four agents passed the 33 final hidden checks. COPS reduced recorded shell output by 29.5%, but used 655,575 provider tokens per correct release versus 609,726.5 with stock pytest (+7.52%). Mean elapsed time rose from 227.27 to 241.47 seconds.

One COPS agent reran two passing test selections with plugin autoload disabled. The other COPS agent kept compact reporting and finished with fewer tokens than its paired control. [Run data and independent checks](../benchmarks/packaging_ordinary/README.md) · [Tokens and elapsed time for all four pairs](../benchmarks/packaging_ordinary/pairs.svg)

### TOMLKit

Four fresh TOMLKit sessions tested the optional shell-result guide. All four agents passed milestone one. COPS reduced visible tool text by 7.8% and used 5.6% more provider tokens at that checkpoint. All four reached the token cap before finishing the three-stage task. [Provider receipts, timings and blind grades](../benchmarks/tomlkit-frame.md)
