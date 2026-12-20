# What a shorter first read buys

These measurements count the command and its visible reply. They exclude model requests and tool wrappers. The C function comparison also counts a fixed sequence of follow-up reads. For costs through a finished edit, see the [paired coding runs](workloads.md#complete-workflow-comparison).

| Question | Commands compared | o200k_base | cl100k_base |
| --- | --- | ---: | ---: |
| What changed in one definition? | `29 -Gr0` → `29 -Gd` across four edits | 2,284 → 745 | 2,282 → 733 |
| What do the first 160 characters show? | `114 -b` → `114 -bW160` across 42 lines | 4,456 → 2,370 | 4,453 → 2,369 |
| How big is the selected prompt? | `52 --prompt --compact` → `52 --summary` | 2,684 → 38 | 2,668 → 38 |
| How many tokens did each group use? | `jq` → `118 -sg` on both verification ledgers | 53 → 33 | 52 → 32 |
| What’s at each end of the log? | `sed` with known line numbers → `119` | 429 → 404 | 431 → 406 |
| Is the results file valid JSON? | `python3 -m json.tool` with stdout redirected → `53` | 13 → 13 | 13 → 13 |

## Checking a release commit

**27% fewer tokens** across eight release commits, from v0.14.1 through v0.16.4. The question was whether all jobs passed on each run. The commits had 21 Actions runs and 180 jobs. All passed. These numbers exclude failure output.

| Commands | Calls | o200k_base | cl100k_base |
| --- | ---: | ---: | ---: |
| `84 -c SHA`, then `85 1337isnot1337/cops ID -q` for each run | 29 | 961 | 961 |
| `84 -j SHA` | 8 | 702 | 694 |

Both command sequences ran in the checkout against the same recorded GitHub check suites, with full commit hashes and numeric run IDs. The counts include each command and its text output. Run IDs, attempts, conclusions and successful job counts matched. The second view also identifies the event and ref when available, so you can tell a tag push from a branch push.

### Checking several commits

**43.3% fewer tokens** for two batches of five commits with `84 -qj`. Counting each command and reply, the Fish loop used 517 o200k tokens, `84 -j` used 419 and `84 -qj` used 293. The last form prints fields shared by every run once. The Fish loop and the batch both label each commit with eight hex digits. The batch drops `refs/` and the `.1` suffix on first attempts. It keeps the attempt number for reruns.

| Input | GitHub requests | o200k_base | cl100k_base |
| --- | ---: | ---: | ---: |
| Fish loop over Git output | 10 | 517 | 512 |
| Two batches from Git output | 2 | 419 | 419 |
| Same batches with `-qj` | 2 | 293 | 293 |
| Ten separate commands with full hashes | 10 | 640 | 634 |
| Two batches with full hashes | 2 | 610 | 609 |
| Full hashes with `-qj` | 2 | 484 | 483 |

The first group contains five main runs. The second contains 11 runs across five releases. All passed. We compared the saved check suites and JSON summaries for every commit. For the full-hash rows we substituted the 40-digit hashes directly into the commands. The separate commands in those rows have no extra headings.

A batch with two successful runs and eight queued runs shared only the workflow name. Switching from `84 -j $shas -n5` to `84 -qj $shas -n5` took that read from 296 to 275 o200k tokens. Both commands used the same Fish list of ten hashes. With one run, the extra flag adds a token and the reply stays the same.

```fish
for h in (git log --first-parent -5 --format=%H 53dfa166); echo (string sub -l8 $h); 84 -j $h; end
84 -j (git log --first-parent -5 --format=%H 53dfa166)
84 -qj (git log --first-parent -5 --format=%H 53dfa166)

for h in (git log --no-walk --format=%H v0.16.{1,2,3,4,5}); echo (string sub -l8 $h); 84 -j $h; end
84 -j (git log --no-walk --format=%H v0.16.{1,2,3,4,5})
84 -qj (git log --no-walk --format=%H v0.16.{1,2,3,4,5})
```

### Choosing commits by name

We replayed the same ten commits one at a time with `84 -j`. We used eight-digit IDs for the five main commits and tag names for the five releases. The replies matched the full-ID lookups byte for byte.

| Ten commands and replies | o200k_base | cl100k_base |
| --- | ---: | ---: |
| Full commit IDs | 640 | 634 |
| Short IDs and tag names | 464 | 459 |

For a consecutive run of commits, the `git log` examples above still cost less. The first batch took 97 o200k tokens with `git log` and 108 with five short IDs. The second took 196 with `git log` and 200 with five tag names written out. Brace expansion in Fish brought it to 185 with `84 -qj v0.16.{5,4,3,2,1}`.

### Checking pull requests by number

These three calls used **187 tokens** for the commands and replies in both o200k_base and cl100k_base. Spelling out all eight full commit IDs took **356 tokens** in each encoding. The replies matched byte for byte. We excluded the work of looking up the IDs.

```sh
84 -qj pr:252 merge:253 merge:254
84 -qj pr:253 pr:254 pr:255 merge:255
84 -qj pr:251
```

### Inspecting a run from its checkout

`85 50622435123 -q` cost 19 tokens including the reply. The same lookup with `85 1337isnot1337/cops 50622435123 -q` cost 28. Both returned the same line.

```text
50622435123.1	success	success=9
```

We saved the GitHub responses for runs `50621721283` (attempt 2), `50622084374` and `50622435123`. We replayed each completed run with both `85 RUN_ID -q` and `86 RUN_ID -q`. Across these six calls, omitting the repository cut the total from 168 to 114 tokens (**32.1%**) in both o200k_base and cl100k_base. The native and portable readers agreed on every reply and made one call to `gh` per lookup. A longer reply makes the same nine-token saving a smaller percentage.

### Reading a short issue preview

We replayed the four issues in this repository (10, 13, 16 and 211), including up to three recent comments apiece. Two had no comments. We counted each command and its reply, with and without `-q`. It drops the links in the headers and shortens the comment count. The preview text, authors and timestamps stay the same.

| Four calls | o200k_base | cl100k_base |
| --- | ---: | ---: |
| `79 NUMBER -m80` | 650 | 657 |
| `79 NUMBER -m80 -q` | 453 | 456 |
| `79 NUMBER` | 2,802 | 2,808 |
| `79 NUMBER -q` | 2,605 | 2,607 |

With an 80-character limit per body, `-q` saved about 30% in both encodings. At the default 1,000 characters, the same header changes saved about 7%.

## Listing Markdown titles

**26% fewer tokens** across the 76 Markdown files with headings at `c129e101`. We ran `113 FILE` and `113 -t FILE` on each one. Each pair returned the same titles and heading levels. The tree view omits ranges and uses two spaces for each level below the first.

Counting commands and replies for all 519 headings, totals fell from 5,601 to 4,124 tokens in o200k_base and from 5,600 to 4,123 in cl100k_base. Every file used fewer tokens in both encodings. One other tracked Markdown file had no headings.

## Finding Markdown headings

`113 -l FILE git` lists matching headings and their line ranges. In `SHORTCUTS.md`, it finds the heading “Git”. Piping the outline through `rg -i git` also finds “GitHub”. The exact heading wins in `113`.

We searched for `git`, `python`, `test` and `token` in the outlines of all 77 tracked Markdown files at `v0.16.12`. Of the 48 queries with matches, only the example above produced different output. These totals count commands and replies for the other 47 queries across 32 files. Both methods returned the same 70 lines.

| Command | o200k_base | cl100k_base |
| --- | ---: | ---: |
| `113 FILE \| rg -i TERM` | 1,391 | 1,378 |
| `113 -l FILE TERM` | 1,297 | 1,284 |

## Finding related names

`28 -lm read,write FILE` finds names containing either term, ignoring case. We compared this with two separate lookups, `28 -lm read FILE` and `28 -lm write FILE`. The combined view lists each declaration once in source order.

We tried six pairs across the 158 tracked Python files under `src` and `tests` at `a8b3c6ec`. We kept every file where both terms matched. The pairs were `read,write` (12 files), `get,set` (11), `load,save` (5), `parse,render` (3), `open,close` (1) and `start,stop` (1). Some files qualified for several pairs.

The 33 combined calls returned 156 declarations. Six matched both terms. Counting commands and replies, the total fell from 2,937 to 2,619 tokens in o200k_base and from 2,907 to 2,595 in cl100k_base.

## Listing test names

**33% fewer tokens** when choosing tests by name. `28 -t` prints each method under its class and leaves out line ranges. To jump directly to the source by line, use `28 -l`.

```text
$ 28 -tn4 tests/test_issue_run_diff.py
ShortcutTests
  setUp
  invoke
  test_issue_requests_tail_only_and_saves_untruncated_bodies
+ -s 4
```

We compared the first page of each of the 130 files listed by `git ls-files 'tests/test_*.py'` at `dd6628f8`. Both commands returned the same 1,760 declarations in the same order. Two files had more than 60 declarations. The counts include the commands, replies and next-page hints. The tree used fewer tokens on every file with both encodings.

| 130 calls | o200k_base | cl100k_base |
| --- | ---: | ---: |
| `28 -l FILE` | 26,810 | 26,495 |
| `28 -t FILE` | 17,893 | 17,455 |

## Reading a handler and its tests

On [python-dotenv 1.0.1](https://github.com/theskumar/python-dotenv/tree/d6c0b9638349a7dd605d60ee555ff60421c1a594), five tests begin with `test_get_`. An exact search for `test_get` misses all five. This command reads the handler and its tests, including decorators.

```sh
29 -r0 'get,test_get*' src/dotenv/cli.py tests/test_cli.py
```

We repeated the read for `list`, `set`, `unset` and `run`, covering all five commands and all 23 CLI tests. For `run`, we added `-n9` before `-r0` to include the handler and eight tests. Every method returned identical source bytes for each group.

| How the agent supplied the names | Shell calls | o200k_base | cl100k_base |
| --- | ---: | ---: | ---: |
| Discover names with `rg`, then list them in `29` | 10 | 3,058 | 3,034 |
| Supply the exact names from the start | 5 | 2,855 | 2,839 |
| Run `rg` inside the `29` command | 5 | 2,852 | 2,832 |
| Supply the test name prefix | 5 | 2,772 | 2,752 |

For the first route we ran `rg -o 'test_get\w*' tests/test_cli.py` and joined its output with commas. For the third we used `get,$(rg -o 'test_get\w*' tests/test_cli.py|paste -sd,)` in place of the quoted names. These are command and reply costs. [Issue #16](https://github.com/1337isnot1337/cops/issues/16) covers a full coding task, including edits and checks.

## One body in an outline

**5.2% fewer tokens** for the signatures in a file and the body of one named fixture. The combined read avoids repeating the path and the selected signature. For example, `28 -x wheelpath tests/cli/test_tags.py` shows the fixture with its decorator and keeps the ten test signatures around it.

| Reads across 14 fixtures | Calls | o200k_base | cl100k_base |
| --- | ---: | ---: | ---: |
| `28 FILE` and `27 NAME FILE` | 28 | 5,563 | 5,458 |
| `28 -x NAME FILE` | 14 | 5,276 | 5,183 |
| `28 -l FILE` and `27 NAME FILE` | 28 | 3,626 | 3,539 |
| `28 -lx NAME FILE` | 14 | 3,435 | 3,358 |

The replay used each top-level pytest fixture in six test files from [wheel 0.45.1](WHEEL_SOURCE_READS.md#reproduction) once, with its name known up front. Each body matched `27`. With the native index warm, the median time for all 14 signature reads fell from 37.4 to 18.7 ms across ten rounds in alternating order.

If you only need the first line of each top-level declaration, `111 FILE` and `27 NAME FILE` took 4,351 o200k_base tokens. That pair omits the ends of multiline signatures and the line ranges of other definitions.

### Two bodies in an outline

**2.9% fewer tokens** than the cheapest of three two-call sequences for each file. We used the first two top-level functions in every `tests/test_*.py` file that had at least two at commit `fd48146`. For example, `28 -x plan,record tests/test_agent_report.py` displays both helpers and the remaining signatures. The source for all 16 helpers matched the original lines.

| Reads across eight files | Calls | o200k_base | cl100k_base |
| --- | ---: | ---: | ---: |
| `28 FILE` and `27 A,B FILE` | 16 | 4,107 | 4,103 |
| `28 -x A FILE` and `27 B FILE` | 16 | 4,033 | 4,028 |
| `28 -x B FILE` and `27 A FILE` | 16 | 4,028 | 4,023 |
| Cheapest pair for each file | 16 | 4,009 | 4,004 |
| `28 -x A,B FILE` | 8 | 3,894 | 3,891 |

With the native index warm, median elapsed time across the eight files fell from 24.5 ms for the first row to 12.2 ms for the last. We alternated the order over eight rounds. With `-lx`, the combined reads took 3,634 o200k tokens and 11.2 ms. That form omits the signatures of the other declarations.

## One example per prefix

To see how python-dotenv tests each CLI command, ask for one example per prefix.

```sh
29 -r0 -p1 'test_list_*,test_get_*,test_unset_*,test_set_*,test_run_*' tests/test_cli.py
```

The first six matches cover only `list` and `get`. The first `run` example is match 15. Each route below returned the same five bodies, including decorators. The first route also returned ten other tests.

| How the agent requested the examples | Calls | o200k_base | cl100k_base |
| --- | ---: | ---: | ---: |
| Replace `-p1` with `-n15` | 1 | 1,147 | 1,144 |
| Run `29 -r0 -n1` separately for each prefix | 5 | 583 | 581 |
| Combine those five reads with `55` | 1 | 593 | 591 |
| Use `-p1` | 1 | 519 | 517 |
| Supply all five exact names up front | 1 | 514 | 512 |

We also checked 662 bodies across 140 files in python-dotenv 1.0.1, [Click 8.2.1](https://github.com/pallets/click/tree/fd183b2ced1cb5857784fe7fb22f4982f671f098) and [COPS](https://github.com/1337isnot1337/cops/tree/1324de7c8c500607256ce3e4e4e78077dc045e80). In each `tests/**/test_*.py`, take the first six distinct prefixes matching `^test_[a-zA-Z0-9]+_` on function names in source order. Keep files with at least two prefixes. Compare each first match against its Python AST line range, including decorators.

Use `-p1` when one group might crowd out another. Compared with setting `-n` just high enough to reach the last required example (omitting it when the default returns the same rows), `-p1` saved tokens on 47 files, tied on four and cost more on 89. Total o200k_base tokens fell from 181,211 to 155,677. This counts each full reply once. The terminal split 38 original replies and 26 sampled replies at the preview limit. These totals exclude the extra commands to read the rest.

## Python implementations without overloads

Click declares several ways to call `Group.command` before it defines the method. When you want to change how it works, `29 -ir0 Group.command src/click/core.py` skips the two overloads and returns the implementation. Leave out `-i` when you need the accepted types too.

We checked every overloaded function and method under [Click’s source directory](https://github.com/pallets/click/tree/fd183b2ced1cb5857784fe7fb22f4982f671f098/src). Both lookups returned all 696 lines of the 13 implementations. We checked the line numbers against Python’s AST and the text against the source. `-i` skipped 31 declarations.

| File under `src/click` | Names, one lookup each | o200k_base | cl100k_base |
| --- | --- | ---: | ---: |
| `_termui_impl.py` | Editor.edit | 446 → 387 | 441 → 383 |
| `core.py` | Context.lookup_default, Context.invoke, Command.main, Group.command, Group.group, Parameter.get_default, Option.get_default | 3,363 → 2,660 | 3,358 → 2,655 |
| `decorators.py` | command, group | 1,284 → 954 | 1,278 → 946 |
| `globals.py` | get_current_context | 289 → 235 | 287 → 233 |
| `termui.py` | progressbar, edit | 2,663 → 2,108 | 2,646 → 2,094 |
| **Total** | **13 lookups per option** | **8,045 → 6,344** | **8,010 → 6,311** |

To repeat this comparison, run `29 -r0 NAME FILE` and `29 -ir0 NAME FILE` from the root of that Click revision with each name and its full relative path. Count the command and stdout separately with tiktoken 0.14.0. Both `progressbar` replies exceeded the 6,000-character preview, so for those two count the saved text once in place of stdout. This excludes the footer and the command to recover the text. We measured these lookups separately from the live sessions.

## Python exports and functions

The [python-dotenv task](https://github.com/1337isnot1337/cops/issues/16) asked agents to export new helpers and add a CLI command. This read returns the existing `__all__` assignment, the file-opening helper, the `get` command and one example test on python-dotenv 1.0.1.

```sh
29 -r0 -p1 '__all__=,stream_file,get,test_get_*' src tests
```

| How the agent found the export list | Calls | o200k_base | cl100k_base |
| --- | ---: | ---: | ---: |
| Read the entire package initializer with `cat` | 2 | 594 | 594 |
| Locate `__all__` with `rg -n`, then use `114 -C0` | 3 | 385 | 383 |
| Already know lines 42–49 and use `114 -C0` | 2 | 362 | 360 |
| Include `__all__=` in the function query | 1 | 358 | 356 |

The first three rows omit `__all__=,` from the command above and read `src/dotenv/__init__.py` separately. We counted each command and reply. The search gives the start line, so the third call in the second row assumes we know where the list ends.

In the same three checkouts as the prefix replay, 141 Python files had a direct assignment to one name at module level. We checked the first assignment in each file against Python's AST. Where there was also a top-level function, we included the first one and its decorators. No reply hit the preview limit.

- In 52 files with both, `29 -r0 -p1 NAME=,FUNCTION FILE` cost 13,755 o200k_base tokens in total. Separate reads with `114 -C0 FILE:LINES` and `29 -r0 -n1 FUNCTION FILE` cost 14,321. Combining the reads saved tokens in all 52.
- In the other 89 files we read only the assignment. Asking by name cost 2,830 tokens against 2,812 with known lines. There were 74 ties and 15 increases.

## Package exports in the Git index

We replayed the [public task description](https://github.com/1337isnot1337/cops/issues/16) on a clean [python-dotenv 1.0.1 checkout](https://github.com/theskumar/python-dotenv/tree/d6c0b9638349a7dd605d60ee555ff60421c1a594). We passed the text under the task heading to `52 -xr -`. The reply went from 2,880 to 1,960 o200k_base tokens at the default 18,000-character budget. It kept the package initializer, CLI, test fixtures and setup configuration. It dropped the parser internals. These counts cover the context reply alone. We did not rerun the four agents or the hidden tests.

We also tested `52 -xr "Edit __all__ in $file"` in [CPython](https://github.com/python/cpython/tree/ebf955df7a89ed0c7968f79faec1de49f61ed7cb). The sample included all 29 paths returned by `git grep --cached -l '^__all__ *=' -- 'Lib/*/__init__.py'` after excluding paths containing `/test`. We used these cases to tune selection. A hit required the whole assignment in the requested file. Token counts include every reply, even misses.

| Source budget | Hits on [76aeace](https://github.com/1337isnot1337/cops/tree/76aeaceac19925745daceb877890ce050c0d8c5e) | Hits now | Prior tokens | Tokens now |
| --- | ---: | ---: | ---: | ---: |
| `-c1000` | 5 | 29 | 11,018 | 6,900 |
| Default | 17 | 29 | 97,561 | 25,567 |

For the assignments alone, `52 -x --excerpt "$file" __all__=` returned all 29 with 2,638 tokens total. We checked the selected lines and labels against the source ranges from Python's AST.

After tuning, we ran the same default-budget request on 23 other modules. We used the same search with `Lib/*.py`, excluded paths containing `/test` or ending in `/__init__.py`, and took every tenth file in Git order starting with the first. Hits rose from 8 to 23 and total reply tokens fell from 95,270 to 24,762. The explicit assignment query returned all 23 in 1,915 tokens.

## Reading up to the end of a file

One agent asked for lines 1–100 of a 49-line file alongside two other files. `114 -C0` printed all the available lines and returned status 2 because line 100 was missing. `114 -u` printed the same source with the heading `@@1-49` and returned 0. Both reject a missing starting line.

We replayed all 31 calls to `114` from the first 20 sessions of the [saved rule comparison](maintenance/profile.md#compare-two-saved-rules). They used the source from python-dotenv, Click, Packaging and wheel. The four fmt sessions made no calls to `114`.

| Project | Reads | End past the last line | Source and headings |
| --- | ---: | ---: | ---: |
| python-dotenv | 6 | 3 | 15,487 bytes |
| Click | 13 | 0 | 36,067 bytes |
| Packaging | 3 | 0 | 5,595 bytes |
| wheel | 9 | 4 | 31,664 bytes |

For each call we compared the two options on the same input. We matched 15 reads to a release or final checkout and reconstructed the other 16 from the recorded ranges. Two Click previews ended mid-range. We filled in the ends from the matching release source and checked the character counts against the previews.

The two options returned identical source and headings on all 31 replays, including the full text behind previews. The seven calls that had returned 2 now returned 0. We checked both the native command and the portable reader. The [three-line rule](../prompts/cops-rules.md) now uses `-u`, which also saves one token in both o200k_base and cl100k_base. We haven’t measured how the shorter rule changes whole sessions.

## Named excerpts from known files

Run `52 -x --excerpt FILE NAME` on an indexed source file. We tried each name below separately with the optional parsers installed and checked the returned text against Git at the reported line numbers. All 14 matched. The line ranges let you check which definitions the parser chose.

| File | First name and lines | Second name and lines |
| --- | --- | --- |
| [curl](https://github.com/curl/curl/blob/fdb8a789d2b446b77bd7cdd2eff95f6cbc814cf4/lib/url.c) · `lib/url.c` | `Curl_close` 224–344 | `Curl_open` 511–559 |
| [fmt](https://github.com/fmtlib/fmt/blob/40626af88bd7df9a5fb80be7b25ac85b122d6c21/include/fmt/base.h) · `include/fmt/base.h` | `parse_width` 1416–1423 | `parse_precision` 1425–1439 |
| [yaml-cpp](https://github.com/jbeder/yaml-cpp/tree/f7320141120f720aecc4c32be25586e7da9eb978/src) · `src/singledocparser.cpp`, `src/parser.cpp` | `SingleDocParser::HandleDocument` 30–48 | `Parser::Load` 22–25 |
| [ripgrep](https://github.com/BurntSushi/ripgrep/blob/4649aa9700619f94cf9c66876e9549d83420e16c/crates/core/main.rs) · `crates/core/main.rs` | `run` 77–101 | `search_parallel` 160–229 |
| [Gin](https://github.com/gin-gonic/gin/blob/75ccf94d605a05fe24817fc2f166f6f2959d5cea/gin.go) · `gin.go` | `Engine.Handler` 228–235 | `Engine.Delims` 244–247 |
| [Vue](https://github.com/vuejs/core/blob/6eb29d345aa73746207f80c89ee8b37ff7b949c9/packages/reactivity/src/ref.ts) · `packages/reactivity/src/ref.ts` | `triggerRef` 186–200 | `isRef` 44–46 |
| [Express](https://github.com/expressjs/express/tree/cd7d4397c398a3f3ecadeaf9ef6ac1377bd414c4/lib) · `lib/view.js`, `lib/express.js` | `tryStat` 197–205 | `createApplication` 36–56 |

When you supply only file selections, COPS can ask Git for those paths directly. On a synthetic clean index containing `config.py` and 100,000 other entries marked skip-worktree, `52 -x --excerpt config.py LIMIT=` took 98 ms versus 230 ms before the change. On the 5,220-entry CPython checkout above, `52 -x --excerpt Lib/collections/__init__.py __all__=` took 100 ms versus 106 ms. Replies matched byte for byte. We timed 11 fresh Python processes per version after two warmups, alternating which ran first, and report medians on one Linux laptop.

## When to ask for more

**Changes to a function.** The replay applies the reported hunks to the old lines and checks the new definition. File-wide `git diff -U0` and `51 -U0` also show other changes. They cost 2,552 and 2,512 o200k_base tokens across these four files. On a control with one isolated edit, `29 -Gd` cost 165 tokens and `51 -U0` cost 174. Use the file review to catch unrelated edits.

**Long lines.** The sample covers two long JSONL files, two files with overlapping ends, one interval and a narrow CSV control. Shell prefixes without clipping marks cost 2,363 o200k_base tokens. With the same ellipses they cost 2,396. On the narrow control, adding `-W160` cost two extra tokens and saved nothing. For values beyond the prefix, use a JSON field projection or an unabridged read.

On Linux, `114 -W12 -p1 long:1-4` took a median of 6.7 ms with native previews, down from 46.0 ms at `30d1976`. Median peak resident memory fell from 16,392 to 2,604 KiB. The replies were identical. We alternated builds for 16 runs each after warming both and recorded child usage with [resource_run.c](resource_run.c). The file contained 32 MiB of ASCII `x` followed by `\r\nsecond\nthird\nlast`, with no final newline.

**Prompt size.** The replay selects `task_context` from the indexed `src/cops_brief.py` at `6e15872`. It verifies that the summary reports the exact UTF-8 size of the prompt. The summary identifies what was selected. Read the source too when you need to assess the code.

**Checks.** Printing the formatted JSON cost 293 tokens in each encoding. Both quiet commands cost 13 on success. `53` returns a short failure preview and preserves the complete failure output in a gzip log.

## Several literals

Suppose a build prints 300 retries before its first timeout. The first 20 lines of a combined search can miss that timeout. `54 retry,timeout build.log` counts both and includes the first example of each. Use `-t` for the last examples or `-n0` for counts only.

We took the first four distinct top-level function names from every Python module under `src` in v0.14.2 that defined any. That gave [88 literals across 24 modules](results/keyword-samples.json). We checked case-sensitive substring matches, including longer names and comments. Both loops share one shell call per file. A row that answers multiple queries appears once in the output of `54`.

| Command and visible reply | o200k_base | cl100k_base |
| --- | ---: | ---: |
| `rg -n` with one alternation, count by reading every hit | 5,294 | 5,257 |
| Loop over `10 -cn1` | 2,145 | 2,132 |
| Loop over `rg -c` and `rg -nm1` | 1,933 | 1,919 |
| `54` with names and counts | 1,584 | 1,567 |
| `54 -b` with only the counts above the examples | 1,423 | 1,409 |

The two ripgrep calls printed fewer tokens than the labeled search. The loop took more tokens to write. For the single name `pytest_configure` with one occurrence, plain `rg -n` won, 21 vs 25 o200k_base tokens. Run `python3 benchmarks/keyword_samples.py` to repeat the comparison.

On [four JSON Lines timing logs](results/short-reads.json), we looked for the case labels of the first, middle and last record in each. `54 -W24` showed 24 characters on both sides of each first occurrence and kept the same counts. That cost 317 tokens against 1,740 for the full example lines in both encodings. If you need a field outside that window, use `116` to read the field or save the full matches.

On Linux, the 24 searches took 57 ms with native `54`, compared with 143 ms for the loop over `10 -cn1`. The commands used 53 and 136 ms of CPU time, respectively. Maximum resident memory was about 3.7 MiB for both.

| 300,000-line log | Loop over `10` | `54` | Loop over paired ripgrep calls |
| --- | ---: | ---: | ---: |
| Count four rare terms and show their first hits | 22.8 ms | 10.8 ms | 40.3 ms |
| Include `INFO`, present on nearly every row | 30.7 ms | 18.3 ms | 54.6 ms |

For a JSON Lines log with 16 MiB of text in its first record, a single `10 -cn1 -W24` was faster than `54 -W24` (4.8 vs 8.1 ms). With three literals near the start of the record, looping over `10` took 14.9 ms. One `54` took 6.8 ms and merged the overlapping excerpts. The portable Python `54` took 48.3 ms for the same three literals. Peak memory was 3.6 MiB for native and 13.8 MiB for Python. Both kept the full match counts without writing a copy of the long row.

[Timings and memory](results/keyword-resources.json) are medians of seven runs after one warmup, alternating order. The [script](keyword_resources.py) starts one Bash process per file and method and checks the output against a separate scan. For the module set it sums elapsed and CPU time across all files and takes the largest per-call peak RSS. The log is 17,096,598 bytes. Run `make` then `python3 benchmarks/keyword_resources.py` in a full checkout. These times include shell startup. They depend on the machine and filesystem cache.

### Counting three terms regardless of case

`54 -ibn0 INPUT,OUTPUT,TOKEN FILE` used **17.3% fewer tokens** than a loop over `grep -ic` across 158 searches. The flags ignore case, print counts in argument order and omit sample lines. Both versions of `54` produced the same output. The change here is speed. On this Linux laptop the median call took 1.81 ms in C, down from 92.94 ms with Python.

| Command for one of the two sets | Tokens across both sets |
| --- | ---: |
| `54 -ibn0 INPUT,OUTPUT,TOKEN FILE` | 4,536 |
| `for k in INPUT OUTPUT TOKEN;do grep -ic "$k" FILE;done` | 5,484 |
| `for k in INPUT OUTPUT TOKEN;do rg -ic --include-zero "$k" FILE;done` | 5,958 |

Use all 79 tracked JSON Lines files in [this benchmark directory](https://github.com/1337isnot1337/cops/tree/38e1db730803d82e3f8e68f497236048119952f0/benchmarks) and its subdirectories. From the repository root, substitute each relative path for `FILE`. Run each command again with `ERROR`, `FAILED` and `PASS`. The first set matched in 68 files and the second in five. All 474 counts agreed with an independent line scan. The loops report the exit status of the last search. `54` succeeds if any term matched.

The totals include the command and stdout, counted separately. o200k_base and cl100k_base gave the same totals. We timed one direct CLI call per file and term set for each build, rotating the order. All inputs were ASCII. Unicode case folding still uses Python.

### Reading sample locations

**5.6% fewer tokens** for 158 searches with `54 -bLn4` in place of `54 -bln4`. The capital `L` turns lines such as `log:3,4,5,9` into `log:3-5,9`. It saved tokens on 61 calls and tied on 97. Reading the lines afterward with `114 -b` brought the saving to **0.85%** across the two steps. Most of the tokens were in the source lines themselves.

| Commands and replies, o200k_base | Individual lines | Ranges |
| --- | ---: | ---: |
| 158 searches | 7,783 | 7,345 |
| 124 follow-up reads | 95,057 | 94,619 |
| Both steps | 102,840 | 101,964 |

Use the same 79 files as above. Run `54 -bln4 input,output,token FILE` and `54 -bLn4 input,output,token FILE`. Repeat with `message,usage,tool_use`. Each term gets up to four matching lines before duplicates are removed. For every nonempty answer, pass the location to `114 -b`. Both forms returned the exact lines selected by an independent scan. Count each command from `shlex.join` and its stdout separately. Stderr was empty. With cl100k_base the combined totals were 102,724 and 101,848.

## Finding a C function

For a current definition in a known directory, `29 -r0 NAME DIR` was cheapest. For an indexed read without a directory hint, `52 -xr NAME` found 533 of 553 complete functions on its first try with the optional parsers installed. The old version found 68. First replies cost 15.4% more with the new selector. Once we charged for looking up missing code, the total fell 40.2%.

| First command | Complete on first try | First command and reply | Commands through recovery | Tokens through recovery |
| --- | ---: | ---: | ---: | ---: |
| `52 -xr NAME` at fb56962 | 68 | 148,043 | 1,040 | 306,247 |
| `52 -xr NAME` with parsed ranges | 533 | 170,800 | 574 | 182,998 |
| `29 -r0 NAME native` | 551 | 169,385 | 555 | 170,381 |

The table uses o200k_base. The corresponding totals through recovery on cl100k_base were 304,849, 182,227 and 169,649. These are scripted reads on one repository, with a clean working tree. No model chose the retries. A real task might need only part of a function, and the agent may have to find the directory first.

To repeat the comparison, extract `git archive fb5696297f40f836afa9d0d1fa580abc48f4c32f src tests native` into an empty directory, initialize Git there and commit the extracted files. Use Universal Ctags 6.2.1 in Bash to get independent source ranges.

```sh
ctags --options=NONE --language-force=C --kinds-C=f --fields=+ne \
  --output-format=json -f - native/*.{c,inc}
```

Keep function names containing an underscore that have one function tag with an end line and appear as an identifier at least twice across those files, including comments. Run each first command once per name. Require both the path and the full text from the tag's first through last line in stdout. A range heading alone can hide clipping.

After a miss on `52`, charge for `29 -r0 NAME native`. For the two clipped direct reads (`repo_review` and `search_options`), also charge the printed `tail` command and its reply when needed. We verified that the preview and recovered bytes reproduced the saved text. Count shell text and stdout separately with `tiktoken` 0.14.0 `encode_ordinary`. Generated recovery paths can move the totals by a few tokens.

## Method ranges in header files

In [fmt 11.2.0](https://github.com/fmtlib/fmt/blob/40626af88bd7df9a5fb80be7b25ac85b122d6c21/include/fmt/format.h#L4054-L4056), `29 -r0 format_int.size include/fmt/format.h` used to return 29 lines ending at line 4082, marked uncertain. The method ends at 4056. With the C++ parser, the command and three-line reply cost 57 o200k_base tokens, down from 321. A full outline costs more because it finds more declarations. For `528 -l -n50000 include/fmt/format.h`, the JSON grew from 138 to 387 rows and the count rose from 4,008 to 10,155 tokens.

We compared `528 -l` against [Clang's source ranges](header_ranges.cpp) in 159 headers. Each match required the file, immediate class name, method name, first line and last line to agree. We counted each distinct range once. The last column excludes the new results marked `incomplete`.

| Headers | Clang | [Before](https://github.com/1337isnot1337/cops/tree/5b864938fd54d54eb11a24c958970b8ff12a8be5) | Now | Now without warnings |
| --- | ---: | ---: | ---: | ---: |
| fmt 11.2.0 | 489 | 61 | 485 | 481 |
| GoogleTest 1.18.0 | 189 | 28 | 172 | 172 |
| Abseil 20260817.0, strings | 136 | 9 | 128 | 128 |
| spdlog 1.17.0 | 100 | 0 | 97 | 94 |
| Protocol Buffers 36.1 | 4,965 | 111 | 4,361 | 4,325 |
| **Total** | **5,879** | **209** | **5,243** | **5,200** |

We used these libraries to develop the parser. Protocol Buffers contributes 84% of the ranges. Clang can see methods generated by macros that cops misses. This comparison measures how many Clang ranges appear in the outline. It does not check every other row in the outline or measure agent usage.

For a body check we selected the first method in source order with only one recorded range for its class and name in that header. We ran `529 -r0 Class.method FILE` once per eligible header. The old build returned exactly one matching body in 8 of 107 cases and the new build in 100. One old success now includes a second definition, a template overload of `InternalFeatureHelper.GetDescriptorPool`. It counts as a miss here.

The same outline check on 237 curl 8.14.1 C headers, 86 SDL 3.4.20 headers and 46 libxml2 2.15.4 headers gave identical rows before and after. On one Linux laptop, the curl scan took 141 ms, up from 115 ms. The fmt scan took 447 ms, down from 450 ms. These are median wall times over 11 alternating runs of each portable CLI after one warmup each with `COPS_SOURCE_CACHE=0`.

### Check the ranges

Use Clang 23.1.5 with its development headers, libclang and jq. From the fmt checkout, set `COPSDIR` to a COPS checkout built with the optional parsers. The two counts should be 489 and 485.

```sh
set -eu
export LC_ALL=C
tmp=$(mktemp -d)
trap 'rm -r "$tmp"' EXIT
c++ -std=c++17 -O2 "$COPSDIR/benchmarks/header_ranges.cpp" -lclang -o "$tmp/ranges"
resource=$(clang -print-resource-dir)
for f in include/fmt/*.h; do
    "$tmp/ranges" "$f" -resource-dir "$resource" -Iinclude
done > "$tmp/clang"
cut -f1-4 "$tmp/clang" | sort -u > "$tmp/expected"
"$COPSDIR/build/cops" 528 -l -n50000 include/fmt/*.h > "$tmp/rows"
jq -r '.symbols[] | [.path, (.name|split(".")|.[-2:]|join(".")), .start, .end] | @tsv' \
    "$tmp/rows" | sort -u > "$tmp/actual"
wc -l < "$tmp/expected"
comm -12 "$tmp/expected" "$tmp/actual" | wc -l
```

We compiled each header as C++17 and kept method definitions with simple ASCII names for both the class and the method. The probe extends a range to the template declaration when the method and template end on the same line in the same file. To compare with the instantiated method instead, use `cut -f1,2,5,6`. That rule gives 212 matches before and 5,190 now across the five libraries. Three of the previous matches no longer count because cops includes the template line.

For the other C++ rows, use the top-level `*.h` files in the installed `gtest`, `absl/strings`, `spdlog` and `google/protobuf` include directories. Pass the same paths to both tools. Replace `-Iinclude` with the compiler flags from `pkg-config --cflags spdlog` for spdlog and omit it for the others.

## Finding definitions in CPython

Two readers brought up [misleading filenames](https://x.com/petrusenko_max/status/2134034775258075604) and [large projects](https://x.com/mKLAPPEREN_/status/2134014477997932604). In CPython 3.14.0, `52 -xr PyObject_GetItem` returned the definition in `Objects/abstract.c`, lines 152–204.

We chose six Python and six C definitions and supplied only their names. At `9aed584` all 12 calls returned no context. The old 16 MiB limit applied to the whole search. The new selector read the eligible source in batches and returned all 12 definitions. All 477 lines matched the indexed bytes exactly. We measured retrieval on this sample. We didn't run an agent or measure the cost of an edit.

| Name | Indexed path | Lines |
| --- | --- | --- |
| `_check_ssl_socket` | `Lib/asyncio/base_events.py` | 202–204 |
| `domain_match` | `Lib/http/cookiejar.py` | 551–588 |
| `_url_collapse_path` | `Lib/http/server.py` | 961–1005 |
| `_make_iterencode` | `Lib/json/encoder.py` | 263–459 |
| `ensure_distinct_paths` | `Lib/pathlib/_os.py` | 213–230 |
| `_make_zipfile` | `Lib/shutil.py` | 1064–1119 |
| `PyObject_GetItem` | `Objects/abstract.c` | 152–204 |
| `PyDict_Contains` | `Objects/dictobject.c` | 4768–4778 |
| `PyFloat_FromDouble` | `Objects/floatobject.c` | 123–136 |
| `PyList_GetItemRef` | `Objects/listobject.c` | 399–413 |
| `PyTuple_New` | `Objects/tupleobject.c` | 74–90 |
| `_PyObject_New` | `Objects/object.c` | 550–559 |

To repeat the check, install the [C parser](../docs/reference.md#optional-parsers-and-rebuilds) and use a fresh clone of [CPython v3.14.0](https://github.com/python/cpython/tree/ebf955df7a89ed0c7968f79faec1de49f61ed7cb). We used `git clone --depth 1 --branch v3.14.0 --no-checkout https://github.com/python/cpython.git` and ran `git read-tree HEAD` inside that empty clone to populate only the index. Of 5,220 indexed paths, 1,951 files totaling 38,202,878 bytes passed the path and size filters. For each row, compare the text after the three header lines of `52 -xr NAME` with the indicated range from `git show :PATH`.

## Several definitions with one name

In a small test repository, two modules defined `normalize_record`. Adding 40 unrelated files made the keyword search pick one module even though the parser had found both definitions. The selector now stops on that conflict. `52 -xr` shows the possible locations on stderr and leaves stdout empty. Generated prompts omit the disputed source.

We picked 50 more functions in the CPython index above, 25 per language. For 48 of them, `52 -xr NAME` returned the same source before and after this fix. All 1,057 lines we checked matched the index. The other two names had several definitions. At [f3e6903](https://github.com/1337isnot1337/cops/commit/f3e6903c1acabc05e6082ed9c9efe527208ed6c3) both calls exited 1 with no explanation.

| Lookup | Locations reported | Follow-up read for the sampled definition |
| --- | ---: | --- |
| `52 -xr _escape` | 2 | `114 -Gb :Lib/plistlib.py:165-175` |
| `52 -xrn20 module_traverse` | 11 | `114 -Gb :Objects/moduleobject.c:1146-1162` |

Both follow-up reads matched the indexed bytes. We knew which file we wanted. The names alone don't identify it.

To repeat the selection, take C functions directly under `Objects` using Universal Ctags 6.2.1 (`--options=NONE --output-format=json --fields=+neK --kinds-C=f`) and top-level functions directly under `Lib` using Python 3.14's AST. Drop names repeated in this pool and the 12 names above. Keep ASCII identifiers of at least three characters containing an underscore, spanning 4–100 lines in files of at most 400,000 bytes. Count from the name line in C or the first decorator or definition line in Python. In each language, sort by the SHA-256 digest of the name without a newline and take the first 25. We searched the full index, which also contains other directories.

## Methods shared by several classes

In [Click 8.2.1](https://github.com/pallets/click/tree/fd183b2ced1cb5857784fe7fb22f4982f671f098), `52 -xr Command.get_help` returns [lines 1058–1065](https://github.com/pallets/click/blob/fd183b2ced1cb5857784fe7fb22f4982f671f098/src/click/core.py#L1058-L1065). A class name can still leave several choices. For `52 -xr Context.invoke`, the two overloads and the implementation occupy [lines 740–743, 745–746 and 748–794](https://github.com/pallets/click/blob/fd183b2ced1cb5857784fe7fb22f4982f671f098/src/click/core.py#L740-L794). COPS lists all three ranges and exits 1. To read the implementation, use `114 -Gb :src/click/core.py:748-794`.

We indexed the `src` and `tests` trees in the three checkouts from the prefix replay. For each top-level Python class with a capitalized name after any leading underscores, we collected its directly defined methods. We kept method names that occurred in at least two classes in that project. Each query passed the words “Fix” and a backtick-quoted `Class.method` to `52 -xr`.

| Project | Names with one definition | [Earlier build](https://github.com/1337isnot1337/cops/tree/9beb8aeec6257e653e48e6ba9c54776785afcd11) returned the file and body | With class matching |
| --- | ---: | ---: | ---: |
| Click | 220 | 49 | 220 |
| python-dotenv | 14 | 1 | 14 |
| COPS | 3 | 0 | 3 |

For every match in the last column, the file, line range and body agreed with Python's AST, including decorators. Three more Click names had multiple declarations. COPS reported every range and sent no source to standard output for those queries. This checks retrieval for shared method names. It does not measure how well an agent edits the code.

## Reading a unittest method

`52 -xr test_efficiency.EfficiencyTests.test_short_root_help_preserves_discovery` reads the method named in a filtered `23 -k` failure. We tried [130 dotted names](results/unittest-context.jsonl) in the [v0.16.3 checkout](https://github.com/1337isnot1337/cops/tree/236fc13c87cf09b1db5f6944e85545e2948604a0). The old command exited successfully on all 130 calls but returned no complete methods. The new command found all 130 and used **51.8% fewer o200k_base tokens** across those calls.

| Lookup | Complete methods | o200k_base | cl100k_base |
| --- | ---: | ---: | ---: |
| Dotted name, v0.16.3 | 0/130 | 79,982 | 79,561 |
| Dotted name, current | 130/130 | 38,528 | 37,692 |
| Explicit `tests/file.py::Class::method` | 130/130 | 39,004 | 38,172 |

The two working forms returned identical text. Using the dotted name saved 476 o200k_base tokens in the commands. Compared with v0.16.3, 123 of the 130 dotted lookups cost fewer tokens. These counts include the shell command and the reply, with no retries or model calls.

To repeat, start in a clean checkout at the revision above. In each file directly under `tests` matching `test_*.py`, take the first `test_*` method in a top-level class that directly inherits from `unittest.TestCase`. Use source order and include async methods. Pass `module.Class.method` to `52 -xr` with each version, then try the explicit path with the new version. Compare the body against the indexed lines from the first decorator or method declaration through Python’s AST end line. The [per-file results](results/unittest-context.jsonl) list o200k_base first and cl100k_base second.

### Reading two tests together

**3.4% fewer tokens** across 191 pairs of dotted test IDs. Passing both IDs to `52 -xr` shares the Git status and prints each path once. Every pair cost less in one call. The median time to read two methods was 283 ms separately and 142 ms together on the test laptop.

| Pairs | Two calls, o200k_base | One call, o200k_base |
| --- | ---: | ---: |
| 126 in the same file | 75,157 | 72,034 |
| 65 across files | 38,666 | 37,886 |
| Total | 113,823 | 109,920 |

At [e19d4f3](https://github.com/1337isnot1337/cops/tree/e19d4f30f1545757322bebbfa56c54068238b304), use the selection rule above. Pair the first two eligible methods in each file that has at least two. Then take the first method in each of the 130 files in Git order and pair consecutive files without overlap. Run `52 -xr ID1` and `52 -xr ID2`, then `52 -xr ID1 ID2`. We alternated which form ran first, reused the individual measurements when an ID recurred and summed the two individual times per pair. We used Python with `-IBS` to launch the CLI and counted the short shell commands and full replies separately. All returned methods matched the index through the AST end line, including decorators. The index stayed byte-for-byte unchanged. With cl100k_base, the totals were 111,436 and 107,540.

## Reading a pytest node

In [python-dotenv](https://github.com/theskumar/python-dotenv/blob/d6c0b9638349a7dd605d60ee555ff60421c1a594/tests/test_cli.py#L60-L65), `52 -xr tests/test_cli.py::test_get_existing_value` used to return the path. It now returns the six lines of the indexed test. It reads decorators too. Parameter IDs identify cases of the same function, so each case gets the same source.

We tried 12 nodes per project. The old command returned the full requested definition in 0 of 48 cases. The new command matched the explicit `52 -x --excerpt PATH Class.method` output byte for byte on all 48. For a module-level function, omit the class.

| Project | Previous `52 -xr` | Current `52 -xr` | Explicit excerpt |
| --- | ---: | ---: | ---: |
| [python-dotenv](https://github.com/theskumar/python-dotenv/tree/d6c0b9638349a7dd605d60ee555ff60421c1a594) | 1,693 | 3,834 | 3,846 |
| [Click](https://github.com/pallets/click/tree/fd183b2ced1cb5857784fe7fb22f4982f671f098) | 2,165 | 3,322 | 3,334 |
| [packaging](https://github.com/pypa/packaging/tree/d8e3b31b734926ebbcaff654279f6855a73e052f) | 3,770 | 2,765 | 2,768 |
| [wheel](https://github.com/pypa/wheel/tree/7855525de4093257e7bfb434877265e227356566) | 9,643 | 2,956 | 2,967 |
| Total | 17,271 | 12,877 | 12,915 |

Returning the actual tests cost more in the first two projects. The totals count the shell command, stdout and stderr separately with o200k_base. They exclude retries. To repeat, list tracked `tests/**/test_*.py` files including those directly under `tests`, in Git order. Walk top-level `test_*` functions and methods in `Test*` classes in source order, including async tests. Drop duplicate path and qualified name pairs. For each project take the zero-based positions `floor(i * count / 12)` for `i = 0 … 11`. Compare the complete body, starting with its first decorator, against the Git index. The previous version was [354d9c9](https://github.com/1337isnot1337/cops/commit/354d9c917770883590dd0b5715b1ffc68e7ded11).

### Reading a compact failure line

We fed [eight compact failure lines](pytest_output/diagnostics.json) from [three failing pytest runs](pytest_output/README.md#what-survives-a-failure) to `52 -xr` one at a time. They cover six test functions in Click, Packaging and wheel. Three lines refer to the same Packaging function.

| Input to `52 -xr` | Complete tests returned | Command tokens | Reply tokens |
| :--- | ---: | ---: | ---: |
| Whole line, [before this change](https://github.com/1337isnot1337/cops/tree/12c9e27140a5ce0bb23a95e817d4bfb67b144d76) | 0/8 | 528 | 4,700 |
| Whole line, current | 8/8 | 528 | 1,685 |
| Test ID without parameters, current | 8/8 | 107 | 1,685 |

For the same eight lines, the commands and replies used **57.7% fewer tokens**. Each reply matched the one for the test ID byte for byte. If you have the ID handy, it saves another 421 tokens across the eight calls.

To repeat, use clean checkouts at the revisions in the table above. Pass each JSON string as one argument, keeping leading spaces. Count `shlex.join(['52', '-xr', line])` and stdout separately with o200k_base. Check the full function from its first decorator through its last line against the Git index. The counts exclude the earlier pytest call and any conversation history.

## Finding an error message

For each of 172 messages we ran ``52 -xr 'Fix `MESSAGE`'`` from the repository root. For example, [python-dotenv raises `Starting path not found`](https://github.com/theskumar/python-dotenv/blob/d6c0b9638349a7dd605d60ee555ff60421c1a594/src/dotenv/main.py#L262) on line 262. The command returns lines 256–268.

At [38de3d3](https://github.com/1337isnot1337/cops/commit/38de3d36e21c68e9ea86b8c2d65e4d1d4b32e594), 165 calls exited successfully. Only nine showed the message in its original file with the optional parsers installed. With literal matching, 100 requests had one matching line in eligible source. All 1,299 returned lines agreed with the index. The other 72 calls exited 1 with candidate locations on stderr. The target line appeared among the first ten locations in all 72 cases.

| Project and files sampled | Calls | One match | Several matches |
| --- | ---: | ---: | ---: |
| [python-dotenv 1.0.1](https://github.com/theskumar/python-dotenv/tree/d6c0b9638349a7dd605d60ee555ff60421c1a594) · `src/**/*.py` | 1 | 1 | 0 |
| [Click 8.2.1](https://github.com/pallets/click/tree/fd183b2ced1cb5857784fe7fb22f4982f671f098) · `src/**/*.py` | 2 | 2 | 0 |
| [fmt 11.2.0](https://github.com/fmtlib/fmt/tree/40626af88bd7df9a5fb80be7b25ac85b122d6c21) · `include/fmt/*.h` | 4 | 0 | 4 |
| [curl 8.14.1](https://github.com/curl/curl/tree/fdb8a789d2b446b77bd7cdd2eff95f6cbc814cf4) · `lib/*.c` | 33 | 16 | 17 |
| [CPython 3.14.0](https://github.com/python/cpython/tree/ebf955df7a89ed0c7968f79faec1de49f61ed7cb) · `Lib/*.py`, `Objects/*.c`, `Python/*.c` | 132 | 81 | 51 |

For each file we took the first single-line call matching the pattern below with two adjacent words in the string. We kept duplicate messages from different files. The strings start and end with an ASCII letter and contain 7–100 characters. The source of each message was known before the search.

```regex
(?:raise [A-Za-z_]*Error|failf|PyErr_SetString|report_error)\([^"']{0,40}(["'])([a-zA-Z][a-zA-Z _-]{5,98}[a-zA-Z])\1
```

We checked the full index with `git grep --cached -nF` and the [same file filters](../src/cops_relevance.py). We used these cases to tune the ranking. In path order, four target lines fell outside the ten results. Showing whole quoted strings first helps this sample by construction. A message assembled at runtime may never appear in the source.

The commands and both output streams took 95,691 o200k_base tokens before and 18,029 after. We counted each shell command with Python's `shlex.join` and encoded stdout and stderr separately. These counts cover one lookup per request. They exclude follow-up reads for ambiguous matches and any agent work.

We then tried 42 more requests from five other projects. We used the first qualifying message per file, cutting off format substitutions at the first `%`, `{` or `${` and trimming surrounding spaces. This time 15 old replies showed the target message in its original file. The new replies showed 31 unique matches (396 lines checked against source) and listed the target in all 11 ambiguous cases. The same token counts were 11,850 before and 4,716 after.

| Additional project | Calls | One match | Several matches |
| --- | ---: | ---: | ---: |
| [ripgrep 14.1.1](https://github.com/BurntSushi/ripgrep/tree/4649aa9700619f94cf9c66876e9549d83420e16c) | 13 | 7 | 6 |
| [Gin 1.10.0](https://github.com/gin-gonic/gin/tree/75ccf94d605a05fe24817fc2f166f6f2959d5cea) | 11 | 8 | 3 |
| [Express 5.1.0](https://github.com/expressjs/express/tree/cd7d4397c398a3f3ecadeaf9ef6ac1377bd414c4) | 5 | 5 | 0 |
| [Vue 3.5.13](https://github.com/vuejs/core/tree/6eb29d345aa73746207f80c89ee8b37ff7b949c9) | 11 | 9 | 2 |
| [yaml-cpp 0.8.0](https://github.com/jbeder/yaml-cpp/tree/f7320141120f720aecc4c32be25586e7da9eb978) | 2 | 2 | 0 |

For this second sample we searched tracked `.rs`, `.go`, `.js`, `.ts`, `.h`, `.cc` and `.cpp` files outside test, example, documentation, vendor, benchmark and hidden directories. We skipped `_test`, `.test` and `.spec` suffixes and used the pattern below. Each trimmed fragment had to contain at least six printable ASCII characters and match `\w.* .*\w`.

```regex
(?:panic!?|bail!|err!|format!|Errorf|errors\.New|warn|throw(?: new)? [a-zA-Z_:]+|new (?:Type|Range|Syntax)?Error|runtime_error|invalid_argument|assert!?|fprintf|printf)\s*\([^"']{0,30}(["'])([^\x00-\x1f'"\\\x60]{6,160})\1
```

## Search inside definitions

On [four scoped queries](results/scoped-queries.json), `29 -e` cost 344 o200k_base tokens. Looking up the definition ranges, finding all matching line numbers and reading the selected rows cost 596. A tailored awk command took 387. It assumes undecorated top-level Python functions and does not identify functions without hits. With headers the awk version took 440. On the shortest query a file search with `10` already gave the one desired line and cost 29 tokens against 37 for the scoped answer.

`29 -le` returned the line numbers for each declaration for 137 tokens. Adding a line of context on each side with `29 -C1 -e` raised the cost to 748. Pick the form that answers the question. Run `python3 benchmarks/scoped_queries.py` to verify the selections against Python's syntax tree. Both replay scripts accept `--check` without tiktoken.

When you know a term but need the function names, `10 -SC1` returns the names and nearby lines in one call. In [five searches](results/scoped-windows.json) on v0.14.2, it gave the same excerpts as discovering names with `10 -Sl` and passing them to `29 -C1 -e`. It cost 1,315 vs 1,537 o200k_base tokens including the discovery step. The search for `per_file` showed 15 lines around seven hits in a 253-line function. If names and function boundaries do not matter, ordinary `10 -C1` cost 1,243 tokens across the five searches. Run `python3 benchmarks/scoped_windows.py` to check all five.

## Checking diff totals

**76% fewer tokens** for `50 -q` when the question was how many tracked files and lines changed and whether the whitespace checks passed. The brief form omits filenames and empty sections on success. It keeps the regular report for a failing diff.

| Ten commands and replies | `50` | `50 -q` |
| --- | ---: | ---: |
| Staged changes | 565 | 130 |
| Unstaged changes | 565 | 140 |

We used the ten commits from `git log -10 --no-merges --format=%H 5b6198f0`. For each commit, we set HEAD to its parent and checked out the commit’s files. We ran both commands with the index set first to the commit and then to its parent. Each group covered 37 file changes, all in tracked files. Every check passed. The totals were identical in o200k_base and cl100k_base. With no changes, one call went from 28 tokens to 8.

## Short Git status

We replayed a final Git check on 64 worktrees from [24 maintenance sessions](maintenance/README.md#results), [24 saved-rule sessions](maintenance/profile.md#results) and the first 16 sessions of the [batching comparison](maintenance/profile.md#compare-two-saved-rules). The first two studies covered python-dotenv, Click, Packaging, wheel, fmt and yaml-cpp. The 16 additional sessions covered the four Python projects.

All 64 checks passed. `51 -s` printed the same 352 status rows as `git status --short`. We checked that the C and portable results matched and the index stayed unchanged. None of the checkouts had staged edits.

| Command plus reply across 64 checkouts | o200k_base | cl100k_base |
| --- | ---: | ---: |
| `git diff --check && git status --short` | 3,276 | 3,208 |
| `51` | 4,580 | 4,569 |
| `51 -s` | 2,892 | 2,824 |

We counted the command and its stdout separately on each checkout, including the final newline in stdout. The six tokens saved per call against the Git commands came entirely from the shorter command. Regular `51` includes the branch, commit and line counts. Both forms of `51` also check staged changes when present.

### Checking whitespace in new files

`51 -su` used **52.2% fewer tokens** than `51 -u` across [64 changes to COPS](results/short-untracked.jsonl). Both commands check whitespace in tracked and new files. The short form leaves out the branch, commit, sizes and line counts when the checks pass.

| Command plus reply | o200k_base | cl100k_base |
| --- | ---: | ---: |
| `51 -u` | 8,772 | 8,802 |
| `51 -su` | 4,191 | 4,174 |

We took the 64 most recent first-parent changes that added a file, starting at `c43538f`.

```sh
git log --no-patch -m --first-parent --diff-filter=A --max-count=64 --format=%H c43538f
```

For each commit, we checked out its files with the index and detached HEAD set to its first parent. That left all edits unstaged. Git listed 719 status rows, including 414 new files. Short output matched `git -c core.quotePath=false status --short --untracked-files=all` through the first 20 rows, with an omitted count on the four larger changes. The index bytes and modification time stayed the same. All checks passed, so these totals cover the success case.

The [per-commit counts](results/short-untracked.jsonl) add the shell text and stdout separately. Each pair lists o200k_base first, then cl100k_base. The short form cost fewer tokens in every replay with both encodings.

## Checking a pull request

**42.8% fewer tokens** on two open PRs with checks in progress. `100 -q` keeps the exact head, merge and review state, check totals and names of failed, unknown and pending checks. The longer form also shows file changes, review history and successful check names.

| Snapshot | `100 OWNER/REPO N` | `100 -q OWNER/REPO N` |
| --- | ---: | ---: |
| Two open PRs | 538 | 308 |
| Ten merged PRs | 2,967 | 511 |
| All twelve | 3,505 | 819 |

These are o200k_base totals for commands and replies. With cl100k_base the combined totals were 3,500 and 816. Most PRs in this sample had already merged, so the overall 76.6% saving overstates what we saw while checks were running.

We used the responses for PRs 175 through 186 in `1337isnot1337/cops`. The first ten each had nine successful checks. At capture, [185](https://github.com/1337isnot1337/cops/pull/185) had two successes and seven pending checks, and [186](https://github.com/1337isnot1337/cops/pull/186) had one success and eight pending. To compare live results without a race, save a full response once, replay the fields each form requests, and count the commands without `--save` and their stdout separately. All twelve agreed on head SHA, state, draft status, merge state, review decision and check totals. A later capture can have different results.

For a single status line, `100 -qn0 OWNER/REPO N` took **64.7% fewer tokens** than `100 -q OWNER/REPO N` on four open PRs with 31 pending checks. The total fell from 626 to 221. We replayed PRs 185, 186, 189 and 190 with the same counting method. The first line was identical each time. On eleven merged PRs with no pending or failed checks (175–184 and 188), the extra flag cost one token per call.

### Checking several pull requests

**6.2% fewer tokens** across six PR status reads, from 259 to 243 o200k tokens. We ran `100 -qn0 194 195 196 197` on four merged PRs and `100 -qn0 198 199` on two open PRs in this checkout. The two calls printed the same status lines as six separate calls, including the full head SHAs. The savings came from typing the command and flags twice instead of six times. In this run the calls took 1.7 seconds in total, down from 5.2 seconds. Network times and check results can change.

## Finding a Git shortcut

`8 git diff` used to return five suggestions, starting with a symbol search. Now it returns `51 [path] # repo review`. Use `51 -p` to include the patch. For a path list, `8 git diff --name-only` finds `32`. Both quoted and unquoted Git phrases work.

We tried all 24 Git phrases in [the lookup table](../src/cops_codes.py) against the old and new commands. Each query had a target in that table. These are development examples. The test measures the cost of one lookup per phrase, without retries.

| Queries | Before, o200k_base | After, o200k_base |
| --- | ---: | ---: |
| Seven that already had suggestions | 159 | 108 |
| Seventeen that returned nothing | 121 | 254 |

The intended command appeared first in 5 of 24 searches before and all 24 after. Answering the empty searches raised the total from 280 to 362 tokens. To reproduce, run `8` with each phrase beginning with `git `, quoting the entire phrase if it includes an option. Count the shell spelling and stdout separately. Without the quotes, the same 24 new lookups cost 334 tokens. All 30 [existing search probes](agent_discovery.py) kept the same output and status.

## Looking up several commands

**71.6% fewer tokens** for the eight IDs in [the shortcut guide](../SHORTCUTS.md) when you only need the arguments. The counts include the commands and replies. The full view also lists optional flags.

| Lookup | o200k_base | cl100k_base |
| --- | ---: | ---: |
| `8 10 28 29 51 113 115 116 125` | 342 | 331 |
| Eight keyword searches with `8 -n1` | 132 | 132 |
| `8 -q 10 28 29 51 113 115 116 125` | 97 | 97 |

The keyword searches used `match`, `outline`, `focus`, `repo review`, `text section`, `json shape`, `json rows` and `fs lines`. Each first result matched the corresponding line from `8 -q`. If a command has no optional flags, skip `-q`. For example, `8 125` took 13 tokens and `8 -q 125` took 15 for the same reply.

## Finding a shell shortcut

At [03154a3](https://github.com/1337isnot1337/cops/commit/03154a35e0895a86318c3b66da673a30f431b80d), `8 rg` returned seven suggestions, starting with Git divergence. None was the search command. Now it returns one line, `10 pattern [PATH ...] # match`.

| Queries | Expected ID first | Expected ID on first page | Command + reply tokens |
| --- | ---: | ---: | ---: |
| 12 selected shell queries | 4 → 12 | 4 → 12 | 443 → 170 |
| 30 [existing probes](agent_discovery.py) with 26 labelled queries | 16 → 24 | 17 → 26 | 493 → 557 |

For the first row, run `8` once per query. We looked for `rg` or `grep` (10), `cat` (11), `sed` (11 or 114), `jq` (3, 115, 116 or 118), `ls` (21 or 121), `du` or `df` (7), `wc` (125), `stat` (126), `ps` (132 or 133) and `list files` (21). These are related operations. For example, `121` lists recent entries and `125` counts lines.

For the second row, run `python3 benchmarks/agent_discovery.py --bin-dir DIR` with each installation's command directory and compare `summary.baseline`. Five previously empty searches now return suggestions, which adds tokens. Both rows sum the command and stdout separately, including final newlines. The two tokenizers above gave identical counts. We used both sets to tune the results. The counts say nothing about how often agents will look up commands or how many tokens a finished task will use.

## How much of a command to show

We [sampled two commands](results/short-reads.json), a search in a results ledger and a 30-entry commit history. Keeping only the first and last line with `53 -e1` cost 120 o200k_base tokens, against 208 for three lines at each end with `53 -p` and 599 for full output. Piping to `119 -n1 -t1` cost 94 and left no recovery log. The replay uses a fixed path length for both saved logs.

Reading line four from each archive added 65 tokens. Reopening both in full after `53 -e1` brought the cost to 733. For a one-line commit hash, the command by itself cost 32, against 38 with `53 -e1`. The [preview replay](command_previews.py) verifies the archived bytes and the recovered lines.

## Which line broke the build?

We compiled a function that refers to an undefined constant, followed by 25 `#warning` directives. GCC 16.2.1 and Clang 23.1.5 both put the error near the top in C mode. In C++ mode, GCC printed it near the end and Clang printed it near the top.

| Compiler | Old first reply and command | With lookup if needed | Current `53` | Direct `make` |
| --- | ---: | ---: | ---: | ---: |
| gcc | 117 | 166 | 140 | 992 |
| g++ | 131 | 131 | 131 | 1,662 |
| clang | 121 | 166 | 140 | 1,381 |
| clang++ | 123 | 168 | 142 | 1,408 |
| Total | 492 | 631 | 553 | 5,443 |

These are o200k_base tokens. The first replies cost 61 more tokens in total. To identify the missing name and its location in all four builds, the old version needed seven calls and the new one needed four. Including those lookups, the cost fell from 631 to 553 tokens. The cl100k_base totals were 630 and 552. These counts omit model turns, caching and billing.

Run `make build/cops` and `python3 benchmarks/command_previews.py --builds` on Linux with all four compilers. Add `--check` to skip tokenization. The replay uses `-n8` to reproduce the old tail, charges the original command spelling and adds `19 -C0 -n1 LOG.gz error:` only when the error was missing. It uses a fixed log path for token counts and checks both archives against the direct build output. Compiler versions can change the order of diagnostics.

## Failures outside the tail

We asked for the first error and its source location in three small failures on Linux. In each case the location fell outside the last eight lines. We replayed the merged output through both runners, checked the exit codes and compared each decompressed log with the original bytes.

| Command | Last eight lines | With a separate lookup | Current `53` | Direct |
| --- | ---: | ---: | ---: | ---: |
| `python3 -m pytest -q` | 181 | 217 | 190 | 2,254 |
| `rustc --color never main.rs` | 86 | 131 | 102 | 180 |
| `go tool compile main.go` | 114 | 152 | 126 | 128 |

These o200k_base counts use the same fixed log path as the compiler replay above. With cl100k_base the columns total 372, 489, 408 and 2,548. If the tail alone answers the question, the extra line here costs 9–16 o200k_base tokens. Use `53 -n8` to request only the tail.

- pytest 9.2.0 with `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`. In `test_convert.py`, pass `[None, "bad", "3.5"] * 4` to a parametrized test that expects `as_int(value) == 0`. The function calls `int(value)` on line 4. The first location is `test_convert.py:4: TypeError`.
- Rust 1.100.0. In `main`, assign `"draft"` to a `u32` on line 2 and `Some(42)` to a `usize` on line 3. The first error is `E0308` at `main.rs:2:24`.
- Go 1.27.4. In `main`, print eleven undefined names on consecutive lines, starting with `println(noStart)` on line 3. The first location is `main.go:3:13`.

The lookup column adds `19 -C0 -n1 LOG.gz ': TypeError'`, `19 -C1 -n1 LOG.gz 'error['` or `19 -C0 -n1 LOG.gz undefined:` to the original reply. Versions and output width can change these counts.

## Missing and duplicate symbols

Can an agent name the first symbol that broke the link? We compiled a program that calls `compute_1` through `compute_20` in order. We linked it once with the functions missing and once with two copies of their definitions. Each build failed and the first symbol was missing from the last eight lines.

| Linker and failure | First reply with tail only | Tail then lookup | Current `53` |
| --- | ---: | ---: | ---: |
| GNU ld, missing | 957 | 1,143 | 1,031 |
| GNU ld, duplicate | 985 | 1,235 | 1,123 |
| LLD, missing | 411 | 575 | 463 |
| LLD, duplicate | 453 | 617 | 505 |
| Total | 2,806 | 3,570 | 3,122 |

Each row sums four compiler drivers on Linux (`gcc`, `g++`, `clang` and `clang++`). The first replies grew by 316 o200k_base tokens across 16 checks. Getting the first symbol took 16 calls instead of 32, saving 448 tokens when each check needed the lookup. If the tail alone answers your question, use `53 -n8`.

We used GCC 16.2.1, Clang 23.1.5, GNU ld 2.47 and LLD 23.1.5. The source files were `demo.c`, `first.c` and `second.c` (`.cc` for C++). Each function takes no arguments and returns void. We compiled with `-c`, then ran `CC -fuse-ld=bfd demo.o -o demo` and `CC -fuse-ld=bfd demo.o first.o second.o -o demo`, repeating with `-fuse-ld=lld`.

We replayed the merged output through [the previous runner](https://github.com/1337isnot1337/cops/tree/7a4c0e556928664c10589a1d8886adbf83cf9ec5) and the current native, portable and JSON readers. We also checked that `-n8` kept the old tail. All 80 logs decompressed to the original bytes. We counted each command and response separately with a fixed log path. For the extra call we used `19 -C0 -n1 LOG.gz 'undefined reference'` or the matching phrase `multiple definition`, `undefined symbol` or `duplicate symbol`.

## Pytest counts

In a [python-dotenv session](maintenance/README.md#run-with-the-user-rule), Codex ran `53 env PYTHONPATH=src python -m pytest -q` and got `ok`. It said it wanted to verify the count and ran pytest again. We replayed the first command on the same edits with the updated runner. It ran pytest once and returned `ok (175 passed, 41 warnings)`.

| Command and reply | o200k_base | cl100k_base |
| --- | ---: | ---: |
| First check with `ok` | 15 | 14 |
| Repeat with `PYTHONPATH=src python -m pytest -q > "$d/log"; tail -3 "$d/log"` | 57 | 56 |
| First check with counts | 22 | 21 |

The repeat returned a blank line, the pytest warning documentation link and `175 passed, 41 warnings in 1.54s`. We counted each command line without a trailing newline and each reply with one. The count adds seven tokens up front. If it replaces the repeat, the two totals fall from 72 to 22 and from 70 to 21. The second shell call also checked the CLI and Git state, so we still count that call in the live trial. Use `53 -n0` when the exit status alone is enough.

We saw the same sequence on Click. Replaying `PYTHONPATH=src 53 python -m pytest -q tests` on the agent’s first edit returned `ok (751 passed, 21 skipped, 1 xfailed)`. These counts add 12 tokens. In the original run, sending pytest to a file and reading its last three lines cost 64 tokens with o200k_base and 63 with cl100k_base.

## Check startup time

We timed the same commands before and after moving `53 -n` and `53 -k` into the Linux C runner. Each number is the median wall time in milliseconds over 20 fresh processes after one warmup per build. We alternated the order of the two builds on one x86-64 laptop with zlib and Python 3.14.10.

| Command | [c619ea8](https://github.com/1337isnot1337/cops/tree/c619ea8c25b6dd6347611b839e461cface433e5d) | With native options |
| --- | ---: | ---: |
| `53 /bin/true` (already native) | 1.7 | 1.5 |
| `53 -n1 /bin/echo '51 passed'` | 79.6 | 2.2 |
| `53 -k /bin/true` | 84.3 | 2.2 |
| `53 -kn1 /bin/cat large` | 87.7 | 8.2 |

The file `large` contained 131,072 copies of `build 3 of 4 ok` followed by a newline each (2 MiB). We checked each reply and decompressed each saved log outside the timed interval. Only the generated paths differed. These commands measure the cost of the wrapper and a small child process. A long test run would spend most of its time in the tests.

## Reading a saved check log

After a failed check, each lookup in the saved gzip log used to start Python. We timed six lookups on one x86-64 Linux laptop with zlib and Python 3.14.10. These are median wall times in milliseconds for 20 fresh processes per build, alternating which ran first. We warmed both builds and allowed Python to cache bytecode. All 240 replies and exit codes matched the portable reader.

| Command | [f7a7f40](https://github.com/1337isnot1337/cops/tree/f7a7f40cec2fcd323087b96d95ed7dcb1ed68402) | Native reader |
| --- | ---: | ---: |
| `11 -t2 run.log.gz` | 56.7 | 1.9 |
| `19 -C0 run.log.gz ValueError` | 71.3 | 2.5 |
| `20 run.log.gz` | 63.8 | 2.5 |
| `25 run.log.gz` | 74.1 | 2.9 |
| `24 run.log.gz 2049-2052` | 71.7 | 2.2 |
| `114 -b run.log.gz:2049,-1` | 81.6 | 2.6 |

To reproduce, save this as `process.py` and run `PYTHON_COLORS=0 53 python3 -B -u process.py`. Use the log path on the last line in place of `run.log.gz`. Our log took 5,572 bytes on disk and expanded to 40,194 bytes. The traceback includes the working directory, so sizes vary.

```python
def check(records):
    if len(records) < 2:
        raise ValueError("expected two input rows")

for n in range(2048):
    print(f"input {n} received")
check([1])
```

This measures startup and reading a small log. It excludes the original check and any agent calls.

## Previewing both ends in C

We timed fresh processes on one Linux laptop. Each number is the median in milliseconds over 17 runs per build after two warmups. We alternated which build ran first, allowed Python to cache bytecode and sent stdout to `/dev/null`. We compared the replies and decompressed the saved check log separately.

| Command | [38de3d3](https://github.com/1337isnot1337/cops/tree/38de3d36e21c68e9ea86b8c2d65e4d1d4b32e594) | C preview |
| --- | ---: | ---: |
| `119 short.txt` | 27.96 | 0.84 |
| `119 long.txt` | 28.44 | 1.43 |
| `119 long.txt.gz` | 32.74 | 3.80 |
| `53 -p /bin/cat long.txt` | 50.99 | 9.63 |
| `53 /bin/true` | 1.31 | 1.32 |

The short file contained `first` and `last` on separate lines. To reproduce the 1 MiB case, run `awk 'BEGIN {for (i=1;i<=65536;i++) printf "line %010d\n",i}' > long.txt` and `gzip -n -1 -c long.txt > long.txt.gz`. The `53 -p` measurement includes starting `cat` and saving the full log. The last row checks a command that already ran in C. These timings measure local commands only.

## Counting tokens in saved runs

For the [ten paired coding runs](workloads.md#complete-workflow-comparison), the published counters cover 22 attempts. We put the counters back into minimal Codex start and completion events. `56 before :: after` reproduced the four totals and reported the percentage changes. The command and its reply cost 28 tokens in both encodings. A jq loop that printed the totals alone cost 64. Its reply was shorter, with 15 tokens against 24. The COPS command took four tokens to write, against 49 for the loop.

Run `python3 benchmarks/token_receipts.py` with Bash and jq to [repeat this comparison](results/token-receipts.json). It checks both sums and runs `556 -m40` against the same counters. It does not call a model or repeat the coding tasks.

We also checked [what the clients actually log](../tests/test_edit_feedback_clients.py) on Linux. A local server sent scripted responses with fixed usage counters. Claude Code 2.1.353 made three tool calls in four turns. Its plain JSON result omitted the calls. Verbose JSON and both streaming variants recorded all three. Codex 0.179.0 made three patch attempts and ran two commands. It logged two successful edits as file changes and the failed patch as a tool call. One command ran inside `exec`. Counting every completed tool, command and edit would give six calls. `556 -d` reported five.

To repeat the client checks with Bubblewrap, set `COPS_TEST_CLAUDE` to the executable and `COPS_TEST_CODEX_RELEASE` to the standalone release directory. Run `python3 -m unittest discover -s tests -p test_edit_feedback_clients.py`. The clients run with empty credential stores and only loopback networking. This checks the [log formats](../docs/reference.md#compare-token-usage) without spending model tokens.

## Bundling different questions

We put the Git check, search and file reads in one shell call so each answer stays visible. In the [three replays](results/mixed-reads.json) the default COPS commands cost one token more than shell overall. Two flags cut the total from 470 to 452 tokens. They remove details already given in the command.

| Question on the 0.14.1 snapshot | Shell | COPS | COPS with shorter headings |
| --- | ---: | ---: | ---: |
| Is the version file clean, which commits touched it last, and what are the version and build defaults? | 115 | 120 | 109 |
| What was the timing method and how long did each scale case take? | 300 | 296 | 289 |
| Version and build defaults alone | 54 | 54 | 54 |

The first row uses `51 -q -l2 -g pyproject.toml` to keep the clean status and both commit subjects. The second uses `116 -b` to omit a repeated list of field names. The third repeats the short reads from the first row as a control. Totals are 469, 470 and 452 with `o200k_base` and 468, 469 and 451 with `cl100k_base`. These examples do not measure an entire editing task.

Run `python3 benchmarks/mixed_reads.py` on Linux in a full checkout with Bash, Git, ripgrep, jq and the two tokenizer files cached. It checks all replies against the pinned inputs, then counts each command and its output. The compact versions must beat their default counterparts in both encodings. Use `--check` for the answer checks alone.

## When to keep a command’s full output

`53 -p COMMAND` shows three lines from each end and keeps a gzip log if it skips or clips anything. For a command you can cheaply repeat, piping it into `119` costs less. If you already need every row, read them directly.

| Command | Direct | Pipe to `119` | `53 -p` | `53 -kn6` | `53 -p` then reopen in full |
| --- | ---: | ---: | ---: | ---: | ---: |
| Search 20 matching lines in the launch ledger | 190 | 71 | 89 | 86 | 288 |
| List 30 commit subjects | 409 | 101 | 119 | 114 | 533 |
| Print one commit ID | 32 | 34 | 37 | 53 | No log needed |

These are o200k_base counts. `53 -kn6` keeps the log and shows only the last six lines. The replay checks the displayed lines and decompresses each saved log to verify every byte. It substitutes a fixed absolute path for the random filename when counting tokens. The last column includes the second command and its reply.

If you need just the first omitted line, `114 -b LOG.gz:4` adds 29 tokens for the search and 36 for the history. Including that second read, the two tasks cost 273 tokens combined. Printing both full results up front cost 599.

## Reproduce

Use a full checkout on Linux with Python 3.14, Git, Bash, GNU sed, cut, jq, ripgrep and gzip. The [replay](command_previews.py) uses tiktoken with both rank files already cached. The measurements above used tiktoken 0.14.0. Command, stdout and stderr are encoded separately. The replay runs the Python CLI and charges the installed numeric spellings.

```sh
python3 benchmarks/command_previews.py
```

The replay checks the pinned file digest, reconstructs both sides of the edit comparison and verifies displayed lines and totals. A regression check requires at least 40% savings against full reads on each of the two fixed samples for definitions and prefixes. The threshold was set after measurement. It does not predict savings on other inputs. `--check` runs just the answer checks without tokenizers.

To reproduce the pooled token count from the [automatic selection](results/attempts-auto.json) and [directory count](results/attempts-count.json) runs, including the retries, run this from `benchmarks/results`.

```sh
118 -sg arm -p attempts -f attempts-count.json attempts-auto.json total_tokens
```

The two sums are 850,412 for COPS and 2,611,353 for shell.
