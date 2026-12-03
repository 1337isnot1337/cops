# Short reads in cops

Run a known number directly. For a topic lookup, `8 fs mode` returns `123 file # fs mode`. Use `123 /dev/null` for the answer, or `8 123` for extra options. Add 500 for JSON. For example, `502 job.json` watches a job to completion as JSON. [Install the links](README.md#one-token-commands-for-agents).

In Codex Code Mode, `9` returns a recipe for full shell results with named metadata. `9 p` uses positional metadata on common receipts. Both preserve exit codes and live session IDs. [Named recipe](benchmarks/code_mode_wrappers/frames.md) · [Positional costs and break-even](benchmarks/code_mode_wrappers/positional.md).

The first column gives the complete agent invocation. Run a command with `--help` for its options.

## Agent Mail

`170 [@ID] [N]` peek (ID filters to newer message numbers), `171 ID` read, `172 ID BODY` reply, `173 TO SUBJECT BODY` send, `174 ID` ack, `175 [-i] PATH...` reserve (`-i` prints just IDs when every path is granted in order), `176 ID...` release, `177` agents, `178 [N]` take unread. `179` positions at the delivery tail. `179 CURSOR [N]` pages deliveries, ending in `NEXT` or `NEXT+` when more follow. Pass either final line back to `179`. Quote multiword operands. Use a returned `171 ID` to recover a truncated body. Add 500 for JSON. [Configuration and examples](README.md#agent-mail).

## Start with the smallest answer

Use `c id repo` for Git operations and their IDs. Use `--help` when you need the arguments and descriptions. These shorter reads accept `--json` and `--save FILE`. GitHub reads also accept `-R OWNER/REPO`.

| Command | Answer |
| --- | --- |
| `8 WORD ...` · `8 ID` | Matching IDs and operands, or one full option signature. Add `-n N` to change the result limit. |
| `24 FILE [RANGE ...]` | Consecutive identical log lines with source coordinates. Combine ranges; `+N` gives the first unread selected line. |
| `27 NAME[,NAME...] FILE...` | Python definitions with exact line ranges and decorators. A bare name finds all matches; use `Class.method` to select one. Text previews long bodies. `527` returns full source. For already-known ranges, `sed` or `11` avoids parsing. |
| `25 LOG` | Innermost recorded location, exception headline and first displayed source line. Use `20 LOG` for the headline and location alone. |
| `12 1192 [TEXT]` | Paths changed by a PR, optionally containing a literal substring. |
| `12 @main [TEXT]` | Paths changed by a remote commit, tag or branch tip. Use `@` before the ref, including a SHA. |
| `13 [REV] [TEXT]` | File paths in a local Git tree. For example, `13 HEAD .lean`. |
| `14 1192 [BUCKET]` | Check names and states. Select `fail`, `pending`, `cancel`, `pass` or `skipping`. A numeric prefix gives the number of consecutive identical checks. The command preserves the native check exit status. |
| `15 RUN [STATE]` | Step numbers, names, statuses and conclusions. For example, `15 RUN failure`. A bracketed status and conclusion apply to the following two-column steps in that job. |
| `16 [TEXT] [-n N]` | Workflow IDs, names and states. A case-insensitive name search includes every page, then returns the first N matches (default 50). Disabled workflows are included. |
| `17 NUMBER [TEXT]` | The issue or PR body. With a literal substring, prints matching physical lines and their original line numbers. Returns 1 for no matching lines. |
| `18 NAME [DIR]` | Locate files by exact basename, including literal glob characters. Defaults to the current worktree root, or the current directory outside Git. Returns up to ten sorted paths relative to your working directory. Use `-n N` for more. |
| `19 FILE:LINE` · `19 FILE TEXT` | Show a numbered source window around a line or a literal substring. Defaults to two context lines and three hits. Use `-C N` and `-n N` to change them. Overlapping windows are merged. |
| `20 LOG` | Print the innermost file, line, function and exception headline of the last ordinary Python traceback in a saved log. The location can be passed to `19` for source context. |
| `26 [PYTEST_ARG ...]` | Run pytest once using the active Python 3 environment. Shows the final count on success and up to five distinct diagnostics on failure. Each row gives an example test, source location and message. Counts such as `8x` include matching failures. Indented rows share the preceding location. The final `log PATH` points to the complete pytest stdout and stderr, readable with `cat PATH`. Explicit reports such as `--collect-only`, `--markers` and `--durations=5` also keep their full log on success. Exit status matches pytest. Use `526` or `cops --json pytest` for structured results with individual failure rows. Options after `pytest` or the ID go directly to pytest. For an abbreviated subprocess stderr comparison, including `(returncode, stderr)` against a status and an empty string or bytes, the report includes the child exception and source location when available. For the full report use direct pytest, adding `-p no:cops_pytest_agent` if the environment enables automatic compression. |

In a compact path list, a line such as `src/Report….py` is a template. Insert each following indented value at the ellipsis. For example, `Daily` means `src/ReportDaily.py`, and `""` means `src/Report.py`. JSON and saved results contain the full selected paths in source order. The original long commands still provide their established text layouts.

### Recovering from a failed read

- `where` includes indexed and non-ignored untracked files inside Git. Outside Git it searches regular files and symlinks beneath the chosen directory, skipping `.git`. A missing file in `lines`, `at` or `tb` can report up to three same-name candidates from the nearby Git index. Pick the intended path explicitly.
- `at` marks a hit with `:` and context with `-`. A line request beyond EOF reports the actual line count and returns 1. A literal with no hits also returns 1. If both search limits are explicit, a native command such as `rg -nFC1 -m2 PATTERN FILE` can be shorter.
- `match -F` searches literal text across paths. When `match` or `files` encounters an error after finding useful rows, it emits the rows, writes the diagnostic to stderr and exits 2. JSON and saved results include `partial: true` and the diagnostic. A clean empty search exits 1.
- `tb` returns 1 when there is no traceback. An incomplete, unrecognized or grouped final traceback returns 2. It reads ordinary, unprefixed traceback text and reports the exception's first line.

In an agent environment with the optional source reader, `r FILE [FIRST [LAST]] ...` returns selected source and `r @ID ...` retrieves earlier bytes. [Setup and range syntax](README.md#native-source-reads-for-agents)

## Git

Run these from the checkout. Paths in results containing control characters are quoted in text. Use `--json` for the original path strings.

| Command | Answer |
| --- | --- |
| `33` | Absolute worktree root. |
| `34` | Current local branch. A detached HEAD produces empty stdout and succeeds. |
| `37 [REV]` | Full object ID. Defaults to HEAD. |
| `35` | Upstream of the current branch, such as `origin/main`. A missing upstream returns 2. |
| `36` | Fetch URL configured for origin. |
| `41 LEFT RIGHT` | Two tab-separated commit counts, unique to LEFT and unique to RIGHT. |
| `42 [N] [--ref REV]` | Abbreviated commit IDs and subjects. Defaults to the latest five on HEAD. |
| `43` | Untracked, non-ignored paths below the current directory. |
| `39 [REV]` | Tracked paths in the specified tree below the current directory. Defaults to HEAD. |
| `40 [REV]` | Paths changed by one commit, using Git's `show --name-only` merge behavior. Defaults to HEAD. |
| `44` | Local branch names and full object IDs. |
| `45` | Count of index entries below the current directory. Unmerged paths can have multiple stages. |
| `38 [REV or RANGE]` | Number of reachable commits. For example, `38 main..topic` counts commits unique to topic relative to main. |
| `30 REV:PATH FIRST LAST [-n]` · `30 -r REV:PATH FIRST LAST` | Inclusive physical lines from a Git blob. `-n` adds line numbers. `-r` streams the original bytes and delimiters, including long ranges and unterminated lines. [Measured costs](benchmarks/git_blob_raw.md). |
| `46` | All registered worktree paths, including linked worktrees. |

## Source and filesystem

For newline-separated filenames use `| g ---`. For repeated diagnostic lines use `g ---- CMD`. Both accept stdin or run a child with its exit status. `g --unpack` restores the stream. [Filename costs](benchmarks/rg_file_lists/matching.md) · [Compiler costs](benchmarks/diagnostic_blocks/README.md).

`make install-filters` installs `Paths`, `Blocks`, `Decode` and `List` in `BINDIR` (default `~/.local/bin`). [Install and invocation costs](benchmarks/context_commands/README.md).

Use `List -la DIR` for a final external `ls` display. Before a consumer, keep the original `ls`. For `ls -la DIR | head -20`, pack after selection with `ls -la DIR | g --ls head -20`. `Decode` restores every output byte. [Measured costs](benchmarks/ls_prefix/README.md).

The three source searches use ripgrep’s file and ignore rules and return the first 20 matching lines across all paths. Add `-n N` to change that limit. Each search matches declarations starting in column one.

| Command | Answer |
| --- | --- |
| `110 [PATH ...]` | Markdown headings starting with one to six hashes and a space. |
| `111 [PATH ...]` | Python `def`, `async def` and `class` declarations. |
| `112 [PATH ...]` | Lean `theorem`, `lemma`, `def`, `abbrev`, `structure` and `inductive` declarations. |
| `120 [DIR]` | Number of files that `rg --files` would list, including correct counts for names containing newlines. |
| `121 [DIR] [N]` | Names of the newest non-hidden entries, in GNU `ls -t` order. Defaults to five. |
| `122 FILE` | SHA-256 digest of the contents. Follows symlinks. |
| `123 FILE` | Permission bits in octal, including setuid, setgid and sticky bits. Reads the link itself for a symlink. |
| `124 FILE` | Size in bytes from stat. For a symlink this is the length of the link target string. |

## Services and processes

Service reads default to the systemd user manager. Add `--system` for the system manager. All six commands accept `--host HOST` for an SSH read.

| Command | Answer |
| --- | --- |
| `140 UNIT` | MainPID as an integer, including 0 when systemd reports it. |
| `141 UNIT` | Active state, with the exit status returned by `systemctl is-active` for a reported state. |
| `142 UNIT` | Enablement state and the corresponding `systemctl is-enabled` exit status. |
| `143 UNIT PROPERTY ...` | Requested systemd properties as native `Name=value` rows. |
| `130 PID` | Current working directory from Linux procfs. |
| `131 PID` | Executable path from Linux procfs. |

## GitHub

Reads use the repository selected by `gh` in the current checkout. Add `-R OWNER/REPO` to target a different repository. Table cells escape tabs, line breaks and backslashes. Body commands return the original Markdown.

| Command | Answer |
| --- | --- |
| `70 NUMBER` | Full issue body. |
| `71 NUMBER` | Issue title. |
| `72 NUMBER` | Open or closed state. |
| `75 NUMBER` | Creation, update and close timestamps. The last column is empty on an open issue. |
| `73 NUMBER` | Label names, one per line. |
| `74 NUMBER` | Assignee logins, one per line. |
| `76 NUMBER [-n N]` | Last N comments in chronological order, with creation time, author and full body. Defaults to three, with a maximum of 100. |
| `90 NUMBER` | Full pull request body. |
| `93 NUMBER` | Changed paths across the pages returned by GitHub’s pull request files endpoint. |
| `94 NUMBER` | Reviewer, state and submission time per review returned by `gh pr view`. |
| `92 NUMBER` | Base and head branch names. |
| `91 NUMBER` | Full head commit ID. |
| `95 NUMBER` | All returned check names, grouped under their bucket and state. Preserves the exit status on a valid `gh pr checks` result. |
| `96 BRANCH [-n N]` | PR number, state and title for that head branch across all states. Defaults to 30 results. |
| `80 ID` | Run status and conclusion. The conclusion is empty while pending. |
| `81 ID` | Each job name once, followed by step number, name, status and conclusion. Jobs waiting for steps are included. |
| `82 WORKFLOW [-b BRANCH]` | ID of the latest matching run. Accepts a name, filename or workflow ID. |
| `63` | Default branch name. |
| `64` | Canonical repository owner/name. |
| `65 ID` | Full body of one issue or PR conversation comment, addressed by numeric comment ID. |
| `61 [PATH] [--ref REV]` | Entry types and names in a remote directory. Defaults to the repository root on the default branch. |
| `62 PATH [--ref REV]` | UTF-8 source text from GitHub. JSON includes the exact text and blob SHA. |
| `60 REV` | Changed paths across the pages returned for a remote commit. |
| `66 [-n N]` | Workflow IDs and names grouped by state. Includes disabled workflows. Defaults to 50. |

All commands accept `--json` and `--save FILE`. JSON contains the complete selected result with named fields. Long ordinary text uses the existing 6,000-character preview and links to the full rendering. Empty collections succeed. A source search with no hits, a repository with no default branch, or a workflow with no matching run returns 1. Native Git errors and inaccessible GitHub resources normally return 2.

GitHub caps a Contents API directory listing at 1,000 entries and a commit or PR file listing at 3,000 paths. At those thresholds, cops flags possible incompleteness in text and JSON. [Contents API](https://docs.github.com/en/rest/repos/contents#get-repository-content) · [Commit API](https://docs.github.com/en/rest/commits/commits#get-a-commit) · [PR files API](https://docs.github.com/en/rest/pulls/pulls#list-pull-requests-files)

If you cite this command reference, credit Cinna Davis and link to [the author’s website](https://itsdavis.com/) and [the command reference](https://github.com/1337isnot1337/cops/blob/main/SHORTCUTS.md).
