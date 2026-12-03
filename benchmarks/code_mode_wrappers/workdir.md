# Repeated working directories in Code Mode

Omitting an explicitly repeated shell default saved **40,105 o200k tokens** on a file-disjoint holdout. Storing the first genuinely different directory per session saved a further **25,448**. Both numbers price complete JavaScript input fields for the original command sequence, including first use. Together they amount to 1.31% of the 4,989,068 original tokens in the fields with verified defaults. The counterfactual provider usage, elapsed time and model adoption are unknown. [Aggregate receipt](workdir_results.json)

## What counts as the default

The unit is a Codex session and turn ID. A turn qualified when its recorded cwd agreed with a completed ordinary shell call that omitted `workdir`. A single unambiguous shell item had to match the command and report its cwd and exit code. All independently qualified witnesses in the turn had to agree. Exact logical path spelling is significant, including symlink names and trailing slashes. The scanner decodes local file URIs at the protocol boundary.

Of 41,885 confirmed explicit fields, 21,226 were in such turns. Their 3,358 exact default matches occurred in 2,863 calls across 56 sessions. Another 17,868 fields named different directories. The 20,659 fields without independent default evidence stay unchanged in this comparison. Requiring the omitted-workdir witness to have returned *before* the explicit call leaves 2,137 redundant fields worth 25,949 o200k or 27,331 cl100k tokens. Session-level metadata alone cannot establish the working directory at a later turn.

| Policy on verified turns | Development o200k / cl100k saved | Holdout o200k / cl100k saved |
| --- | ---: | ---: |
| Remove the exact default property | 402 / 449 | 40,105 / 42,405 |
| Additional saving from storing first nondefault directory | 4,052 / 4,377 | 25,448 / 27,697 |
| Additional saving from storing first long nondefault directory instead | 5,492 / 5,963 | 28,646 / 31,015 |

The long-directory sensitivity uses the first path literal of at least 12 o200k tokens, including its quotes. It registers that path on first use without assuming it recurs. In the holdout it changed 2,758 fields and won, lost or tied in 89, 18 and 70 sessions respectively under o200k. Among winning sessions the median first positive cumulative saving came on the second changed cell. The long-directory subgroup with a surviving verified linked-worktree backlink accounted for 395 replacements and 4,011 saved tokens. Deleted checkouts have no verifiable backlink.

## One slot and its teaching cost

For a directory the agent already expects to revisit, use one unused key in the current Code Mode session. Keep a different directory literal. The registration and its first shell call share one cell.

```js
store("d","/example/repository/linked-checkout");text(await tools.exec_command({cmd:"git status",workdir:load("d")}))
text(await tools.exec_command({cmd:"git diff",workdir:load("d")}))
```

The [one-line field guide](workdir.tip) costs 29 tokens in either encoding. Charging it once per session that registers a long nondefault path leaves **25,456 / 27,825** net tokens. Charging its text once in all 639 logged session IDs leaves **10,115 / 12,484**. Charging it once per each of 88,046 validated original provider receipts loses **2,524,688 / 2,522,319**. These are explicit copy-count scenarios. The study did not observe an agent consulting the guide. Reading the guide from a repository-root shell costs 22 tokens for the complete Code Mode input plus 29 for the returned line under o200k. Charging all 51 once for each of the 110 selected sessions leaves 23,036 tokens. Tool metadata, discoverability and the cost of an additional provider round are unmeasured. The aggregate also prices the 14-token omission hint.

## Other baselines

Ignoring the distinction between default and nondefault would produce a much larger figure. The first-directory policy saved 118,215 / 134,642 tokens on all 33,619 confirmed cells. It saved 1.36% of their original 8,671,905 o200k tokens. It registered 304 times, initially costing 1,669 extra o200k tokens. Later calls saved 119,884. Of 339 eligible sessions, 240 won, 59 lost and 40 tied. At least 33,427 of the original cells linked uniquely to a provider usage increment containing a single tool action. This identifies original exposure only. Retention, caching, any extra lookup round and provider billing for different source are unknown.

The older fixed-options technique stores a command wrapper including every flag and the original result projection. On the same 8,652 confirmed nondefault single-command cells in 140 holdout sessions, the directory-only slot saved **13,485 / 14,536**, compared with **188 / 192** for the whole template. Both started with identical concise direct source and registered on the second occurrence of their first eligible identity. The directory strategy changed 1,622 calls. Only 35 calls shared sufficient exact flags and projection for the registered template. In the development subset of 1,120 cells the o200k savings were 3,381 and 129 respectively.

## Reproduce

Use the manifest and dependencies in the [wrapper study](README.md). Scan the same frozen byte ceilings on each pass. The public receipt contains counts and token sizes only. The study never executes source from a transcript.

```sh
python benchmarks/code_mode_wrappers/workdir.py manifest.jsonl
python benchmarks/code_mode_wrappers/workdir_default.py manifest.jsonl
python benchmarks/code_mode_wrappers/workdir_fixed.py manifest.jsonl
python benchmarks/code_mode_wrappers/workdir_check.py
```

Acorn finds directly awaited literal calls and eagerly awaited Promise batches. The driver pairs each command and explicit cwd with an observed completed shell item and a successful outer Code Mode result. The holdout included 2,590 nonzero shell exits. It preserves the existing return expression and options, patches only the property value or removes the proved-redundant property, and prices the whole field after each change. Sources above 300,000 characters and outer results above 650,000 bytes are excluded from the explicit-field cohort. The simulation skips a conflicted store key, overlapping lookups before setup completes and ambiguous source. An offline smoke recovered a stored directory in a second fresh Code Mode cell. Eviction, restarts and model recall remain unmeasured. The store policy never rebinds its chosen directory. Synthetic checks cover new isolates, full results, stdout, other options and directories, concurrent calls, exceptions, nonzero exits, ongoing processes and Unicode offsets.
