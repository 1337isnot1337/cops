# Short reads in cops

Run a known number directly. For a topic lookup, `8 fs mode` lists `123 file # fs mode` first. Use `123 /dev/null` for the answer. `8 -o disk free` looks up the command with flags. `8 -f 10 tail` explains one flag. `8 -f 29 -e -C` explains two short flags. `8 -f whole words` finds a flag by its description. Add 500 for JSON. For example, `502 job.json` watches a job to completion as JSON. [Install the links](README.md#agent-setup).

In Codex Code Mode, `9` returns a recipe for full shell results with named metadata. `9 p` uses positional metadata on common receipts. Both preserve exit codes and live session IDs. [Named recipe](benchmarks/code_mode_wrappers/frames.md) · [Positional costs and break-even](benchmarks/code_mode_wrappers/positional.md).

The first column gives the complete agent invocation. Run a command with `--help` for its options.

## Common workflows

Use `8 -q 10 28 29 51 113 115 116 125` for the arguments to eight common commands. Drop `-q` to include optional flags. Replace a number with that number plus 500 for structured output, for example `529`. Prefer a narrower path or field when the target is known.

| Goal | Command |
| --- | --- |
| Read a function and see where its name occurs | `29 NAME` or `29 Class.method DIR` |
| Read a Python export list and a function | `29 -r0 __all__=,get src` |
| Check signatures and reference lines | `29 -sa NAME DIR` |
| See two lines around each use with the signature | `29 -sC2 NAME DIR` |
| See only ranges and reference locations | `29 -l NAME DIR` |
| Count definitions and matching lines outside their bodies | `29 -c NAME DIR` |
| Count declarations whose name contains a term | `28 -c -m TERM DIR` |
| Get all reference lines in one lookup | `29 -a NAME[,NAME...] DIR` |
| Read several Python bodies in a known file | `27 NAME,NAME FILE` |
| Compare a function in HEAD, the index and the working tree | `29 -Gr0 NAME HEAD:FILE :FILE FILE` |
| Read just the changes to one definition | `29 -Gd NAME HEAD:FILE FILE` or `29 -d NAME OLD NEW` |
| List declarations in a Git revision | `28 -Gl REV:FILE` |
| Find pytest fixtures without knowing their names | `28 -x @fixture FILE` shows their bodies alongside test signatures |
| Read selected bodies in an outline | `28 -x NAME[,NAME...] FILE` or `28 -lx NAME[,NAME...] FILE` for names and ranges around them |
| Map declarations and their line ranges | `28 FILE` or `28 -m TERM DIR` |
| Find files containing text | `10 -f PATTERN DIR` or `10 -fc` for the total and first page |
| Read the last five matching log lines | `10 -itn5 ERROR FILE` or `10 -ictn5 ERROR FILE` for the total too |
| Read the last five lines of a file | `11 -t5 FILE` or `11 -nt5 FILE` with original line numbers |
| Read both ends of files, merging overlaps | `114 -b FILE:1-3,-5 OTHER:1,-1` or `114 -C0 FILE:1-3,-5` for line numbers |
| Clip long lines in a range, keeping complete JSON | `114 -bW160 FILE:1-3,-5` |
| Preview a log or finite stream | `119 LOG.gz` or `COMMAND \| 119` |
| Merge consecutive matching line numbers | `10 -L PATTERN FILE`. Use `114 -b FILE:2-7,19` to read the lines. |
| Sample the first hit in each file | `10 -p1 PATTERN DIR` or `10 -lp1` for locations |
| Preview a hit on a long line | `10 -W24 PATTERN FILE` for its byte column and nearby text |
| Find the functions containing a pattern | `10 -Sl PATTERN DIR` for names and ranges, `10 -SC1` for nearby lines, `10 -S` for bodies |
| See neighboring lines once per match group | `10 -wC3 WORD PATH...` |
| Find a paragraph containing several words | `4 -f FILE -f OTHER build failed` |
| Get matching paragraph ranges for `114` | `4 -l -f FILE build failed` |
| Count lines for each literal and see the first example of each | `54 retry,timeout,ERROR LOG.gz`. Add `-t` for the last examples, `-n0` for counts alone or `-W24` to show nearby text. |
| Search inside named functions | `29 -e PATTERN read,write FILE`. Use `-le` for line numbers or add `-C1` for neighbors. |
| Combine local reads | `55 28 -l FILE :: 11 FILE 1 6`. Put `-p` before the first ID to attach results to a task on stdin. |
| Compare token usage on the same task | `56 before.jsonl :: after.jsonl`. Include all attempts on each side. Use `-m40` to require 40% fewer total tokens. [Log formats](docs/reference.md#compare-token-usage) |
| Count matching lines or paths without a preview | `10 -n0 PATTERN DIR` or `21 -n0 PATTERN DIR` |
| Count matching lines and get locations | `10 -lc WORD DIR` |
| Read several locations, merging overlap | `114 FILE:3,7-12 OTHER:26` |
| Read up to a line limit in each file | `114 -u FILE:1-80 OTHER:20-50` stops at EOF. Each starting line must exist. |
| Preview just the edges of each range | `114 -p3 FILE:10-900` shows the first and last three lines. `... 13-897` identifies the gap. |
| Compare a commit, index and working file in one read | `114 -G HEAD:FILE:42 :FILE:43 FILE:43` |
| Count matching filenames and show the first page | `21 -cn20 PATTERN DIR` |
| Count paths in a PR or a local tree | `12 42 -n0` or `13 HEAD -n0` |
| Check runs by commit, PR head or merge | `84 -j HEAD` or `84 -qj pr:252 merge:253` |
| Inspect failed and active jobs with their step names | `85 42 -q` in the checkout, or `85 owner/repo 42 -q` |
| Watch the latest run on a branch | `86 -b main -q` |
| Get changed line ranges without patch text | `51 -L` or `551 -L` for JSON |
| Check tracked and new files in one call | `51 -u` includes sizes, added lines and whitespace checks for nonignored new files. |
| Find source, tests and docs named in a task | `52 package.module` or `52 - < task.txt` searches the Git index. |
| Preview the compact prompt size without showing the code | `52 -sr - < task.txt` |
| Run a quiet check, keeping a gzip log on failure | `53 python3 -m unittest`. Place `-k` before the program to keep a success log too. |
| Preview a command and read the first skipped line | `53 -p COMMAND` then `114 -b LOG.gz:4` using the saved path |
| Find a failure in a compressed log | `19 LOG.gz ERROR` for a literal or `25 LOG.gz` for the last Python traceback |
| Get related indexed code in the current conversation | `52 -xr package.module` or `52 -xe src/io.py Writer.close` |
| Find which functions changed, including renamed or deleted ones | `51 -S` or `551 -S` for JSON |
| Review only the paths you worked on | `51 -p -l2 -g PATH -g OTHER` |
| Review a checkout with the latest three commits | `51 -l3` |
| Check a path and keep history short when clean | `51 -q -l2 -g src` |
| Review only staged changes with patch hunks | `51 -p --staged` |
| List Markdown titles by level | `113 -t FILE` |
| Find Markdown headings and their ranges | `113 -l FILE HEADING` |
| Read a Markdown section from a commit or the Git index | `113 -G REV:FILE HEADING` or `113 -G :FILE HEADING` |
| Retrieve one or more Markdown sections | `113 FILE 'Heading' 'Other heading'` |
| Discover JSON fields, then select a few | `115 FILE items` and `116 FILE -p items id status` |
| Read five recent failures from a JSONL log | `116 -ctn5 -wstatus=failed FILE id error.message` |
| Skip the column header on a repeated lookup | `116 -b FILE id status` |
| Rank records by status | `117 FILE status` |
| Check disk space without a directory walk | `7 -f DIR` |
| See issue status, title, labels and assignees | `68 issue 42` |
| Check subjects without sender addresses, grouping adjacent matches | `170 -q` keeps all IDs and ACK flags. |
| Preview three unread messages and keep them unread | `170 -b 3` |
| Get a count for each file in order | `125 FILE...` |

Text previews over 6,000 characters give the first unread byte. Use the printed recovery command with the full text path to avoid repeating the preview. A per-command limit still applies. Use `--save FILE` to keep a structured result or `--save-gz FILE` for the same JSON compressed with gzip. Check the exit status for missing data. `COPS_TEXT_GZIP=1` compresses long text recovery files separately.

## Agent Mail

`170 [-b or -q] [@ID] [N]` peek (`-b` includes the first 320 characters of each body, `@ID` filters the recent page to higher IDs), `171 ID` read, `172 ID BODY` reply, `173 TO SUBJECT BODY` send, `174 ID` ack, `175 PATH...` reserve, `176 ID...` release, `177` agents, `178 [N]` take unread. `179` positions at the delivery tail. `179 CURSOR [N]` pages deliveries, ending in `NEXT` or `NEXT+` when more follow. Pass either final line back to `179`. Quote multiword operands. Use a returned `171 ID` to recover a truncated body. Add 500 for JSON. [Configuration and examples](docs/reference.md#agent-mail). With `175 -i`, an exact ordered grant prints only the IDs. Partial or conflicting responses retain their paths.

## Start with the smallest answer

Use `c id repo` for Git operations and their IDs. Use `--help` when you need the arguments and descriptions. These shorter reads accept `--json` and `--save FILE`. GitHub reads also accept `-R OWNER/REPO`.

| Command | Answer |
| --- | --- |
| `8 WORD ...` · `8 ID [ID ...]` | Matching IDs and operands, or full signatures in the requested order. Add `-o` for flags on keyword results and `-n N` for more than eight. |
| `10 PATTERN [PATH ...]` | Equal hits in a file can share one row. `2-4,7:retry` preserves all four locations. `510` keeps separate matches. |
| `10 -C N PATTERN [PATH ...]` | Merge overlapping or adjacent windows. `@@22,25±2` covers lines 20–27 with hits on 22 and 25. `-w` matches whole words, `-F` uses a literal, `-n N` caps hits globally. |
| `10 -f PATTERN [PATH ...]` | Show only paths with matching contents. Use `-fc` to count and page by file, `-fn0` for just the total. |
| `10 -p N PATTERN [PATH ...]` | Take the first N matching lines in each input before counting, paging and saving. Use `10 -cp1` to see how many files match, plus one example from each of the first 20. |
| `10 -W N PATTERN [PATH ...]` | Show the first hit per line as `LINE:COLUMN:TEXT`. Count bytes from 1 for the column. Keep N characters before the hit and N from it, with `…` at cut edges. `--save FILE` keeps full lines. |
| `10 -S PATTERN [PATH ...]` | Enclosing source declarations with matching line numbers. `-Sl` keeps just ranges and names. `-SC0` shows matching lines, `-SC1` adds one neighbor on each side within the declaration. `-n`, `-c` and `-s` apply to hits before grouping. |
| `10 -lc PATTERN [PATH ...]` | Total matching lines and the first page as `FILE:LINES`. Use `-l` alone for locations or `-c` alone for the count and source text. `-s N` skips N matching lines and implies `-c`. A page ending in `+ -s N` has more matches. Repeat the search with that offset. Use `-n0` for just the count. |
| `11 FILE [FIRST [LAST]]` | Whole file, one line or an inclusive range. `-n` adds original line numbers. |
| `21 -c PATTERN [DIR ...]` | Total matching paths and an ordered page. `-s N` skips N paths. A final `+ -s N` gives the next offset, with or without `-c`. Use `-n0` for the count only. With `-c`, `-s` or `-n0`, `--save FILE` retains all matching paths. |
| `28 -pm read,write api.h` | Include C and C++ function prototypes in the outline. Add `-l` for ranges or `-t` for nested names. |
| `28 -t [PATH ...]` | Names only. Nested declarations appear under the enclosing class or function. |
| `28 [PATH ...]` | Class and function signatures with ranges. `-l` omits signatures. Use `-m read,write` for names containing either term. The final `+ -s N` gives the next offset. |
| `29 -e PATTERN NAME[,NAME...] FILE` | Match a Python regex inside each definition. Each header gives its range and name, even without hits. `-le PATTERN` lists just the numbers. `-C N` adds context within the definition. |
| `29 NAME[,NAME...] [PATH ...]` | Up to six matching definitions and eight lexical references outside their bodies. `-s` gives signatures and references. `-l` gives locations only. `-p1` takes the first definition per name or prefix. `-n N` sets the overall limit. `-r0` skips references, `-r N` changes their limit, `-a` requests all references. Narrow by path, `-g GLOB` or a qualified name. |
| `24 FILE [RANGE ...]` | Consecutive identical log lines with source coordinates. Combine ranges; `+N` gives the first unread selected line. |
| `27 NAME[,NAME...] FILE...` | Python definitions with exact line ranges and decorators. A bare name finds all matches; use `Class.method` to select one. Text previews long bodies. `527` returns full source. For already-known ranges, `sed` or `11` avoids parsing. |
| `25 LOG` | Innermost recorded location, exception headline and first displayed source line. Use `20 LOG` for the headline and location alone. |
| `12 1192 [TEXT]` | Paths changed by a PR, optionally containing a literal substring. Add `-n20` for the total and first 20 matches. `12 1192 -n0` requests only the count. Use `--use-rest` if GraphQL is unavailable. |
| `12 @main [TEXT]` | Paths changed by a remote commit, tag or branch tip. Use `@` before the ref, including a SHA. |
| `13 [REV] [TEXT]` | File paths in a local Git tree. `13 HEAD .lean -s10 -n5` shows matches 11–15. On both `12` and `13`, `-n0` gives just the count and `--save FILE` retains all matches. |
| `14 1192 [BUCKET]` | Check names and states. Select `fail`, `pending`, `cancel`, `pass` or `skipping`. A numeric prefix gives the number of consecutive identical checks. The command preserves the native check exit status. |
| `15 RUN [STATE]` | Step numbers, names, statuses and conclusions. For example, `15 RUN failure`. A bracketed status and conclusion apply to the following two-column steps in that job. |
| `16 [TEXT] [-n N]` | Workflow IDs, names and states. A case-insensitive name search includes every page, then returns the first N matches (default 50). Disabled workflows are included. |
| `17 NUMBER [TEXT]` | The issue or PR body. With a literal substring, prints matching physical lines and their original line numbers. Returns 1 for no matching lines. |
| `18 NAME [DIR]` | Locate files by exact basename, including literal glob characters. Defaults to the current worktree root, or the current directory outside Git. Returns up to ten sorted paths relative to your working directory. Use `-n N` for more. A final `+ -n N` means some were left out. |
| `19 FILE:LINE` · `19 FILE TEXT` | Show a numbered source window around a line or a literal substring. Defaults to two context lines and three hits. Use `-C N` and `-n N` to change them. A final `+ -n N` means more lines match. Overlapping windows are merged. |
| `20 LOG` | Print the innermost file, line, function and exception headline of the last ordinary Python traceback in a saved log. The location can be passed to `19` for source context. |
| `26 [PYTEST_ARG ...]` | Run pytest once using the active Python 3 environment. Shows the final count on success and up to five distinct diagnostics on failure. Each row gives an example test, source location and message. Counts such as `8x` include matching failures. Indented rows share the preceding location. The final `log PATH` points to the complete pytest stdout and stderr, readable with `cat PATH`. Explicit reports such as `--collect-only`, `--markers` and `--durations=5` also keep their full log on success. Exit status matches pytest. Use `526` or `cops --json pytest` for structured results with individual failure rows. Options after `pytest` or the ID go directly to pytest. For an abbreviated subprocess stderr comparison, including `(returncode, stderr)` against a status and an empty string or bytes, the report includes the child exception and source location when available. For the full report use direct pytest, adding `-p no:cops_pytest_agent` if the environment enables automatic compression. |

In a compact path list, a line such as `src/Report….py` is a template. Insert each following indented value at the ellipsis. For example, `Daily` means `src/ReportDaily.py`, and `""` means `src/Report.py`. JSON and saved results contain the full selected paths in source order. The original long commands still provide their established text layouts.

### Recovering from a failed read

- `where` includes indexed and non-ignored untracked files inside Git. Outside Git it searches regular files and symlinks beneath the chosen directory, skipping `.git`. A missing file in `lines`, `at` or `tb` can report up to three same-name candidates from the nearby Git index. Pick the intended path explicitly.
- `at` marks a hit with `:` and context with `-`. A line request beyond EOF reports the actual line count and returns 1. A literal with no hits also returns 1. If both search limits are explicit, a native command such as `rg -nFC1 -m2 PATTERN FILE` can be shorter.
- `match -F` searches literal text across paths. When `match` or `files` encounters an error after finding useful rows, it emits the rows, writes the diagnostic to stderr and exits 2. JSON and saved results include `partial: true` and the diagnostic. A clean empty search exits 1.
- `tb` returns 1 when there is no traceback. An incomplete, unrecognized or grouped final traceback returns 2. It reads ordinary, unprefixed traceback text and reports the exception's first line.

In an agent environment with the optional source reader, `r FILE [FIRST [LAST]] ...` returns selected source and `r @ID ...` retrieves earlier bytes. [Setup and range syntax](docs/reference.md#native-source-reads-for-agents)

## Git

Run these from the checkout. Paths in results containing control characters are quoted in text. Use `--json` for the original path strings.

| Command | Answer |
| --- | --- |
| `33` | Absolute worktree root. |
| `34` | Current local branch. A detached HEAD produces empty stdout and succeeds. |
| `37 [REV ...]` | Full object IDs in argument order, including duplicates. Defaults to HEAD. Pass individual references or blob names. |
| `35` | Upstream of the current branch, such as `origin/main`. A missing upstream returns 2. |
| `36` | Fetch URL configured for origin. |
| `41 LEFT RIGHT` | Two tab-separated commit counts, unique to LEFT and unique to RIGHT. |
| `42 [N] [--ref REV] [-f]` | Abbreviated commit IDs and subjects. Use `-f` for full hashes. Defaults to the latest five on HEAD. |
| `43` | Untracked, non-ignored paths below the current directory. |
| `39 [REV]` | Tracked paths in the specified tree below the current directory. Defaults to HEAD. |
| `40 [REV]` | Paths changed by one commit, using Git's `show --name-only` merge behavior. Defaults to HEAD. |
| `44` | Local branch names and full object IDs. |
| `45` | Count of index entries below the current directory. Unmerged paths can have multiple stages. |
| `38 [REV or RANGE]` | Number of reachable commits. For example, `38 main..topic` counts commits unique to topic relative to main. |
| `30 REV:PATH [FIRST [LAST]]` | Whole Git blob, one line or an inclusive range. `-n` adds line numbers. `-r` streams the original bytes and delimiters, including long ranges and unterminated lines. Git reads time out after 30 seconds (exit 124). Discard any raw bytes already received on failure. [Measured costs](benchmarks/git_blob_raw.md). |
| `46` | All registered worktree paths, including linked worktrees. |
| `50 [DIR] [-g PATH]` | Diff statistics and whitespace checks. `-g` accepts a Git pathspec relative to the root. Repeat to select more paths. `153` applies the same check to staged changes. |
| `50 -q` or `153 -q` | Totals for passing diffs. Failing diffs keep the file list and diagnostics. |
| `51 [DIR]` | Branch and abbreviated commit, changed paths, staged and unstaged counts, untracked paths and whitespace checks. `-l N` adds recent commits, `-p` adds hunks, `-U0` shows zero context, `-L` gives old and new line ranges only. `-g PATH` limits the entire review, including history. `-f` prints full IDs and uses `@` for the reviewed commit in history. `--range BASE...HEAD` reviews a branch diff. Exit 1 flags conflicts or failed checks. |
| `51 -s` | Short status after staged and unstaged whitespace checks. Failures keep the regular review. |
| `52 WORD ...` | Rank source and documentation paths from the Git index below the current directory. Use `-` to read a task on stdin. `-n N` limits candidates (default 16, maximum 100). `-c N` includes complete UTF-8 files that fit in a shared character budget (maximum 100,000). `552` returns JSON. |
| `52 -x WORD ...` | Return compact Git index excerpts with a working tree status line. Omits the task and workflow instructions. Add `-r` for related code. Use `-xi PATH` for a whole file or `-xe PATH TERM` for a selection. Both accept an empty task. Plain text only, defaults to `-n10 -c18000` without preview truncation. Exit 1 means no paths matched. |
| `52 --prompt -` | Print a complete local task prompt with indexed source, bypassing preview truncation. Defaults to `-n10 -c18000`. Review before sharing. Use plain text only. |
| `52 --prompt --compact -` | Check Git status, outline Python tests and large modules, and shorten long documents. Repeat `--include PATH` to keep specific indexed files whole. See [checked tasks](docs/checked-tasks.md) for caller-run tests and Git checks. |
| `52 -pe src/io.py Writer.close -` | Attach a complete indexed Python definition with its line range. Repeat for more names. Use `-n1` to restrict the prompt to that one file. |
| `52 --prompt --excerpt src/io.c 3-9,48-55 -` | Attach exact line ranges from any indexed UTF-8 text file. Ranges are inclusive and overlapping lines appear once. |
| `52 --prompt --related -` | Follow local Python imports and consider tests, metadata and guides. Without named modules, search small indexed trees for matching code. Review before sharing. |

`53 COMMAND ARG...` runs a check with no stdin. It returns the child status. `-e N` previews N lines at each end and keeps a log if it shortens the output. `-n N` shows up to N final lines within 4,096 bytes. `553` includes the log path when retained. See [quiet checks](docs/reference.md#run-a-quiet-local-check).

`54 TERM,TERM FILE...` counts matching lines per literal. It shows one example each, in file order, merging duplicates. Use `-n N` for more, `-t` for the end, `-i` to ignore case, `-l` for locations, `-L` for ranges or `-b` for counts in argument order without labels. [Search files, directories and stdin](docs/reference.md#find-examples-of-several-terms).

`55 ID ARGS :: ID ARGS` runs [local reads in order](docs/portable.md#run-several-reads-together). `555` reports each status and both text streams as JSON.

## Source and filesystem

For newline-separated filenames use `| g ---`. For repeated diagnostic lines use `g ---- CMD`. Both accept stdin or run a child with its exit status. `g --unpack` restores the stream. [Filename costs](benchmarks/rg_file_lists/matching.md) · [Compiler costs](benchmarks/diagnostic_blocks/README.md).

`make install-filters` installs `Paths`, `Blocks`, `Decode` and `List` in `BINDIR` (default `~/.local/bin`). [Install and invocation costs](benchmarks/context_commands/README.md).

Use `List -la DIR` for a final external `ls` display. Before a consumer, keep the original `ls`. For `ls -la DIR | head -20`, pack after selection with `ls -la DIR | g --ls head -20`. `Decode` restores every output byte. [Measured costs](benchmarks/ls_prefix/README.md).

The three source searches use ripgrep’s file and ignore rules and return the first 20 matching lines in path order. Add `-n N` to change that limit. If more match, the last line is `+ -s N` with the offset for the next page. Each search matches declarations starting in column one.

| Command | Answer |
| --- | --- |
| `110 [PATH ...]` | Markdown headings starting with one to six hashes and a space. |
| `111 [PATH ...]` | Python `def`, `async def` and `class` declarations. |
| `112 [PATH ...]` | Lean declarations starting in column one, including attributes and modifiers. Skips nested block comments. |
| `113 [-l\|-t] [-G] FILE [HEADING ...]` | Markdown ranges, or sections including subsections. Use `-l` for headings and ranges or `-t` for indented titles. Exact titles take precedence over substring matches. |
| `114 FILE:LINES ...` | Merge windows around comma-separated lines and inclusive ranges. `-C N` sets context per side (default 2). `-C0` keeps labels with no context. `-b` prints just the lines in file order. `-G` also accepts `REV:FILE:LINES` and `:FILE:LINES` for Git and index reads. `-s` gives enclosing declarations once each, `-l` their names and ranges. Both use the source formats of `28`. |
| `115 FILE [FIELD]` | Type, lengths, keys and one array sample, with no scalar values. `-t` samples the last item. |
| `116 FILE COLUMN...` | Tab-separated fields from JSON arrays or JSON Lines. `-p FIELD` selects a nested array. `-w KEY=VALUE` repeats for multiple conditions. `-t` selects the last page. `-c` adds the total. `?` means absent and `null` is a JSON null. |
| `117 FILE [FIELD]` | Count matching records. With a field, show the top 12 groups by frequency. `-n N` changes that limit. `-w KEY=VALUE` filters and `-p FIELD` selects an array. `--save FILE` retains all groups. |
| `118 FILE FIELD...` | Numeric count, sum, min and max. Repeat `-f OTHER` to include other files. `-g KEY` groups rows and `-s` prints sums only. `-w` and `-p` work as in `117`. JSON and JSON Lines readers support `.gz`. |
| `119 [FILE ...]` | Preview three lines at each end of files, gzip logs or stdin. `-n N` selects the head, `-t N` the tail and `-W N` the text width (default 160). JSON keeps complete selected lines. |
| `7 -f [PATH]` | Free, used and total bytes without running `du`. |
| `120 [DIR]` | Number of files that `rg --files` would list, including correct counts for names containing newlines. |
| `121 [DIR] [N]` | Names of the newest non-hidden entries, in GNU `ls -t` order. Defaults to five. `-a` includes hidden names. `-l` adds modification time in ns, size, mode and type. |
| `122 FILE` | SHA-256 digest of the contents. Follows symlinks. |
| `123 FILE` | Permission bits in octal, including setuid, setgid and sticky bits. Reads the link itself for a symlink. |
| `124 FILE` | Size in bytes from stat. For a symlink this is the length of the link target string. |
| `125 FILE...` | Counts physical lines in input order, including an unterminated final line. `625` pairs paths with counts. |

## Services and processes

Service reads default to the systemd user manager. Add `--system` for the system manager. All commands here accept `--host HOST` for an SSH read.

| Command | Answer |
| --- | --- |
| `140 UNIT` | MainPID as an integer, including 0 when systemd reports it. |
| `141 UNIT` | Active state, with the exit status returned by `systemctl is-active` for a reported state. |
| `142 UNIT` | Enablement state and the corresponding `systemctl is-enabled` exit status. |
| `143 UNIT PROPERTY ...` | Requested systemd properties as native `Name=value` rows. |
| `144 UNIT...` | ID, active state, substate and main exit status. Missing units return exit 1. |
| `144 -u UNIT...` | Append main PID, current memory in bytes, cumulative CPU time in ns and task count. One systemctl query for all units. `644 -u` includes property names. |
| `145 UNIT [-n N]` | Last N journal messages (default 20). Add `--since TIME` to restrict the time range. |
| `146 [GLOB...]` | Compact timer schedules. Add `--all` for inactive timers. |
| `147 UNIT` | Service properties and recent journal entries. |
| `130 PID` | Current working directory from Linux procfs. |
| `131 PID` | Executable path from Linux procfs. |

## GitHub

Reads use the repository selected by `gh` in the current checkout. Add `-R OWNER/REPO` to target a different repository. Table cells escape tabs, line breaks and backslashes. Body commands return the original Markdown.

| Command | Answer |
| --- | --- |
| `68 issue NUMBER [FIELD ...]` | State, title, labels and assignees. Specify fields to replace the defaults, e.g. `68 issue 42 title labels.name`. |
| `68 pr NUMBER [FIELD ...]` | State, head and merge IDs, URL and branches. |
| `68 run ID [FIELD ...]` | Run status, conclusion and job outcomes. `568` returns JSON. Dotted fields can index lists, e.g. `jobs.0.status`. |
| `70 NUMBER` | Full issue body. |
| `71 NUMBER` | Issue title. |
| `72 NUMBER` | Open or closed state. |
| `75 NUMBER` | Creation, update and close timestamps. The last column is empty on an open issue. |
| `73 NUMBER` | Label names, one per line. |
| `74 NUMBER` | Assignee logins, one per line. |
| `76 NUMBER [-n N]` | Last N comments in chronological order, with creation time, author and full body. Defaults to three, with a maximum of 100. |
| `76 NUMBER -cu -n2 -m160` | Total, permalinks and two recent comment previews of up to 160 characters. `--save FILE` keeps the complete fetched comments. |
| `79 [OWNER/REPO] NUMBER [-n N] [-m N] [-q]` | Read the issue and recent comments. `79 123 -n2 -m160 -q` shows two comments and up to 160 characters per body. It skips the header links. |
| `90 NUMBER` | Full pull request body. |
| `93 NUMBER` | Changed PR paths across every page. Requests only names by default. Use `--use-rest` if GraphQL is unavailable. |
| `94 NUMBER` | Reviewer, state and submission time per review returned by `gh pr view`. |
| `92 NUMBER` | Base and head branch names. |
| `91 NUMBER` | Full head commit ID. |
| `95 NUMBER` | All returned check names, grouped under their bucket and state. Preserves the exit status on a valid `gh pr checks` result. |
| `100 -q [OWNER/REPO] NUMBER ...` | Full PR head SHA, merge and review state, check totals and names of failed, unknown or pending checks. Use `-qn0` for the summary line alone. Omit `-q` for a full inspection of one PR. |
| `96 BRANCH [-n N]` | PR number, state and title for that head branch across all states. Defaults to 30 results. |
| `80 ID` | Run status and conclusion. The conclusion is empty while pending. |
| `81 ID` | Each job name once, followed by step number, name, status and conclusion. Jobs waiting for steps are included. |
| `82 WORKFLOW [-b BRANCH]` | ID of the latest matching run. Accepts a name, filename or workflow ID. |
| `63` | Default branch name. |
| `64` | Canonical repository owner/name. |
| `65 ID` | Full body of one issue or PR conversation comment, addressed by numeric comment ID. |
| `61 [PATH] [--ref REV]` | Entry types and names in a remote directory. Defaults to the repository root on the default branch. |
| `62 PATH [FIRST [LAST]] [--ref REV]` | Whole GitHub file, one line or an inclusive range. `-n` numbers lines. JSON includes the SHA. `--save FILE` keeps the complete fetched file. |
| `60 REV` | Changed paths across the pages returned for a remote commit. |
| `66 [-n N]` | Workflow IDs and names grouped by state. Includes disabled workflows. Defaults to 50. |

All commands accept `--json` and `--save FILE`. JSON contains the complete selected result with named fields. Long ordinary text uses the existing 6,000-character preview and links to the full rendering. Empty collections succeed. A source search with no hits, a repository with no default branch, or a workflow with no matching run returns 1. Native Git errors and inaccessible GitHub resources normally return 2.

GitHub caps a Contents API directory listing at 1,000 entries and a commit or PR file listing at 3,000 paths. At those thresholds, cops flags possible incompleteness in text and JSON. [Contents API](https://docs.github.com/en/rest/repos/contents#get-repository-content) · [Commit API](https://docs.github.com/en/rest/commits/commits#get-a-commit) · [PR files API](https://docs.github.com/en/rest/pulls/pulls#list-pull-requests-files)
