# Full filename lists from ripgrep

A fixed replay of 93 held-out Codex filename lists saved **7,534 tokens in returned tool text** with the native `g --paths` formatter. Every `g --unpack` result matched the original successful command's captured bytes. The replacement changed no command-token totals. It adds a child process on a direct call. Across 31 alternating repetitions on a small python-dotenv checkout, stock ripgrep took 2.702 ms median and the formatter took 3.013 ms.

| Local o200k_base measure | Development | Holdout |
| --- | ---: | ---: |
| Complete client-confirmed lists | 10 | 93 |
| Sessions with a confirmed list | 6 | 50 |
| Stock command → native command | 345 → 345 | 2,454 → 2,454 |
| Stock path body → native path body | 677 → 576 | 31,761 → 24,098 |
| Stock command plus path body → native | 1,022 → 921 | 34,215 → 26,552 |
| Tokens saved in the actual outer tool-return text under substitution | 85 | 7,534 |
| Smaller / equal / larger tool returns | 2 / 7 / 1 | 45 / 47 / 1 |

Each larger return cost one additional token. The two presentations of output cost differ because an outer tool can escape newlines and quotes when it serializes a shell result. Body counts measure standalone shell text. The outer-return measure replaces the matched text in its original envelope, checks the complete token difference, and counts an attributable range once. This replay measures fixed local strings. Provider requests, adoption, cache use and task completion were outside its scope.

## Which commands qualified

The fixed disjoint manifests had 112 development sessions (80 Codex, 32 Claude) and 819 holdout sessions (633 Codex, 186 Claude). We froze the pure-command screen before inspecting savings. A single literal successful `rg --files` with static selection options and operands qualified for matching. The screen excluded explicit output modes, compound commands, shell expansion, redirection, truncation, diagnostics and ambiguous displayed records. Cases were retained regardless of output size or compressibility. No direct Claude Bash invocation qualified in either manifest. [Eligibility plan](eligibility.txt)

The holdout had 119 matching single commands. Nineteen returned a nonzero status, including eight with exit 1. Four successful captures had a diagnostic or clipping marker, and three had no unique complete client match. The resulting 93 records contained 1,922 paths. All 93 were verified by exact matching within the recorded command's active interval through the first following outer tool return. Serialized wrappers prevented direct command-ID linking on these matches. In the 93 records there were 92 distinct command/output pairs. Counting each distinct pair once gave the same 7,534-token reduction.

The experimental rig passed each recorded source listing to a temporary ripgrep stand-in as NUL records, preserving the observed order, arguments and path text. The frozen native executable launched the stand-in with the expected options. We ran its real unpacker on every result. Historical LF-separated output cannot establish where a filename containing a literal newline originally ended. The separate fixture below exercises such names against real ripgrep. Historical command strings were never executed.

## Other ways to express the operation

The initial reversible projection used an unindented directory header and indented basenames for every adjacent same-directory run of two or more files. Its holdout saving was 8,205 returned tokens. A hypothetical single-token `f` frontend omitting `--files` would have cut input from 2,454 to 2,268; it needs a learned alias. A hypothetical explicit `rg -0 --files … | fg` would have raised input to 2,826. A transparent format change to literal `rg --files` has zero command overhead but changes bytes for shell consumers. No transparent override was tested or installed.

The independently specified native format uses a count and directory before literal basenames. It leaves short, low-byte-saving groups in ordinary form. The native comparison used one frozen build and one configuration. Its historical results came after the initial projection was assessed.

Existing `21` already handles bounded filename search. On the pinned real fixture, `21 -n3 '^src/'` returned the same three paths as `rg --files | rg '^src/' | head -n 3` with 7 versus 14 command tokens. Among the held-out direct calls, 92 fit its static filter syntax. Its default 30 would have omitted 792 paths across 13 lists. The remaining 79 lists fit in 30 on the recorded snapshot and their invocation totals were 1,879 stock and 1,753 for `21`. Using an explicit million-record cap across the 92 representable calls would cost 2,723 input tokens versus 2,409 for stock. This finite cap happened to exceed the longest observed result of 231 paths.

## Pipelines, recovery and setup

The holdout contained another 768 direct pipelines and 1,233 compound commands containing a filename listing. Neither arm gets a projected saving on these operations. Among the pipelines, ripgrep itself was the next command in 543, followed by `head` in 82 and `sort` in 35. On the public fixture, ordinary output piped through `rg '^src/'` matched nine paths. Passing native packed output to the same regex returned zero matches and exit 1. Inserting `g --unpack` before the regex restored all nine and exit 0.

A full ordinary rerun following each of the 46 changed holdout displays would add 30,356 raw command and standalone output tokens, before tool envelopes or another model request. A saved-stream scenario that tees every initial native output to `list.packed` and later runs `g --unpack <list.packed` on each changed list adds 29,617 command and model-visible span tokens. These two recovery scenarios use different output boundaries; both exceed the initial saving. Reading the directory prefix in the packed result needs no follow-up.

A sample 29-token usage instruction would cost 1,450 tokens if sent once to the 50 holdout sessions with a qualifying read, or 23,751 if sent once to all 819. The study did not send that instruction. Loading guidance per provider request could cost more.

## Filtering filenames

In both [Click sessions with the saved rule](../maintenance/README.md#run-with-the-user-rule), Codex piped `g --paths docs` into `grep`. Both replies included `commands.rst` and `commands-and-groups.rst`. The directory appeared in a separate header that the filter discarded. Both sessions also read files under `docs/` using the right paths.

To get the paths in one call, use `21 'command|group' docs`.

```text
docs/commands.rst
docs/commands-and-groups.rst
```

We compared `rg --files DIR | grep -E 'PATTERN'` with `21 'PATTERN' DIR` on the [six pinned releases](../maintenance/plan.json). Run each from the release root with the patterns below. Use `docs` and `tests` except for fmt (`doc`, `test`) and yaml-cpp (`docs`, `test`).

| Project | Documentation | Tests | Paths across both searches |
| --- | --- | --- | ---: |
| python-dotenv | `index\|reference` | `cli\|main` | 3 |
| Click | `command\|group` | `command\|option` | 11 |
| Packaging | `specif\|version\|require\|tag` | `specif\|version\|require\|tag` | 10 |
| wheel | `pack\|unpack\|convert\|tags\|cli` | `file\|metadata` | 12 |
| fmt | `api\|syntax` | `format\|chrono` | 7 |
| yaml-cpp | `Emit\|Parse\|Tutorial` | `emit\|parse` | 7 |

Both versions of `21` returned the same 50 paths as the shell pipelines, comparing sorted lines. Across the 12 commands and their replies, the counts fell from 586 to 514 tokens in o200k_base and from 579 to 507 in cl100k_base. The command text accounted for the difference. The longest result had nine paths. For more than 30 matches, `21 -c` reports the total and shows how to fetch the next page.

As a separate check, we replaced `rg --files` with `g --paths` before the filter. On this run, 11 of 12 replies differed from the full paths. Grouping depends on the order of the files. Use `g --paths` for display and `rg --files -0` for a pipeline that needs every filename.

We timed the C runner on the same 12 searches. The [previous runner](https://github.com/1337isnot1337/cops/tree/8a20e2accb0ce4b6b9dd294fbb5e32247e91cb48) launched `rg` once to list files and again to filter them. For short alternatives like `command|group`, the new runner filters the first stream itself. Complex patterns and case-insensitive searches still use ripgrep’s matcher.

After one warmup per build and search, we timed 12 repetitions, alternating the order of the builds. Median wall time across 144 pairs on a shared Linux laptop went from 11.99 ms to 10.97 ms. The new build finished first in 117 pairs. The median for the wheel documentation search rose from 11.06 ms to 11.70 ms.

### Filename filters from live sessions

Across [88 Codex sessions](../maintenance/profile.md), 56 had access to `g`. In 14 of those, Codex piped a grouped filename list into grep. Twelve of the 15 filters returned at least one filename without its directory. Three searches for `cli` in wheel returned only a directory header.

We replayed the [11 distinct filters](filters.tsv) on the [pinned Click, Packaging and wheel releases](measurements.json), counting each as often as Codex used it. We sorted both file listings before filtering to make the groups repeatable. Live runs used a different order and sometimes included newly written tests.

| Across 15 calls | Complete paths | o200k_base | cl100k_base |
| --- | ---: | ---: | ---: |
| `rg --files DIR \| grep …` | 55 | 589 | 562 |
| `21 PATTERN DIR` | 55 | 509 | 482 |

Both commands returned the same paths after sorting. The 80-token difference in each encoding came from the commands. The totals include stdout and exclude the replay’s extra `--sort path` option. No query returned more than five paths. Filtering the sorted `g --paths` output directly gave 43 rows without a single complete path.

Run [the replay](check-filters.sh) with `bash check-filters.sh DIR --tokens` from this directory. Under `DIR`, use clean checkouts named `click`, `packaging` and `wheel` at the listed commits. The replay uses `sha256sum` or `shasum` to check the filter list and the sorted results. Omit `--tokens` to run it without tiktoken.

### Which search instruction worked for Codex?

With the Filter rule, Codex never piped a grouped file list into a text matcher. It ran `21 -c` three times. All three instructions gave correct answers on every task.

| Last line of the saved rule | Shell calls | Grouped lists piped to a matcher | Total tokens | Excluding cache reads |
| --- | ---: | ---: | ---: | ---: |
| Usual · `Use g for numbered searches and g --paths for file lists.` | 21 | 8 | 275,985 | 17,274 |
| Filter · `g PAT searches text. 21 -c PAT searches paths.` | 17 | 0 | 242,972 | 31,040 |
| Both · `g searches, g --paths lists, 21 -c filters filenames.` | 22 | 4 | 283,847 | 24,284 |

Each row covers 12 fresh Codex sessions on GPT-6.3 Astra at low effort. We ran each rule once per project and repeated the three runs in reverse order. The 36 sessions passed all 216 field checks and left the source trees unchanged.

Filter used **12.0% fewer tokens** overall than Usual. It won five comparisons, lost five and tied two. The three filename searches (Click, curl and ripgrep) used 19.7% fewer tokens. The three inventories (fmt, Express and Gin) used 0.3% more. Click alone saved 34,757 tokens, more than the net saving of 33,013.

We kept the usual rule. Filter used 79.7% more tokens excluding cache reads. The first model updates had nearly identical input totals (96,078 vs 96,076), but Filter read 14,336 fewer tokens from cache. After those updates, Filter used 7,128 tokens excluding cache reads and Usual used 7,760. These short tasks tell us little about longer coding sessions.

[Questions, answer keys, revisions and run order](search-rules.json) · [Session counts](sessions.jsonl) · [Arithmetic checks](check-rules.jq)

Run this in the same directory for totals by project, task type and round. It checks the published counters. It cannot regrade private transcripts. We compared exact JSON objects after removing an optional leading `./` from path fields. A single shell call can invoke several shortcuts. `piped_matcher` counts direct `g --paths` pipelines into a text matcher regardless of exit code.

```sh
jq -es --slurpfile study search-rules.json -f check-rules.jq sessions.jsonl
```

## Reproduction and receipts

With a local python-dotenv Git repository containing the pinned revision, a built cops binary, the tested native formatter, Git, ripgrep and Python with tiktoken installed, run:

```sh
python benchmarks/rg_file_lists/controls.py /path/to/python-dotenv /path/to/cops /path/to/cops-context
```

The script archives the specified Git revision, constructs a fresh index, adds ignored, untracked and hidden probes, pins to one CPU and uses ordinary pipes. In this fixture 31 files appeared in both common enumerations. One untracked file appeared only in ripgrep, and eight tracked dotfiles appeared only in the Git index. A nine-name edge case with a literal newline had ten newline bytes on ordinary stdout; the native NUL-based enumeration and unpacker recovered the exact ordinary byte stream. Numbered `21` quotes special filenames and produced different display bytes on that edge case.

The historical input and tool-return content stays private. The aggregate records corpus fingerprints, binary hash, screening outcomes, token boundaries and per-scenario recovery costs. The individual observations contain numeric measurements only. [Aggregate](historical.json) · [Observations](observations.jsonl) · [Public fixture results](controls.json)

## Formatter startup

The native formatter uses `posix_spawnp` to launch its child. On a sorted 64-file listing, two alternating trials reduced median elapsed time from 2.644 to 2.524 ms and from 2.361 to 2.286 ms. Each build ran 151 measured times per trial after four warm-ups. Both runs used one CPU, an ordinary pipe and byte-identical output. The gains measured here are about one tenth of a millisecond per invocation.

Build the previous formatter from commit `66eadf8` and the current formatter with the same compiler and options. Run `python benchmarks/rg_file_lists/spawn_timing.py BEFORE AFTER` to compare a filename listing, an empty child and a short text result.
