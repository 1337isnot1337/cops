# Reusing Code Mode shell wrappers

A stored helper starts to pay on the **seventh typical call that already returns stdout alone**. The full-result wrapper failed to break even in every observed thread. These are costs of the JavaScript input field for a fixed command sequence. Agent adoption, total provider tokens and elapsed time were not measured.

For full results, `9` supplies a recipe that also changes the returned representation. Pricing input and output together saved 248,929 o200k tokens across 12,091 held-out calls after checking for clipping. [Raw shell results and actual client limits](frames.md)

Repeated working directories accounted for another measurable cost. Omitting verified defaults and storing one reused directory saved 65,553 tokens on the matched input fields. A separate client test found that dropping an explicit output cap could enlarge the returned text. [Working directories](workdir.md) · [Wait and output defaults](defaults.md)

## Replay

The file-disjoint Codex holdout contained 81,755 Code Mode calls. The replay matched 35,602 completed single-command wrappers across 481 session IDs and kept the original shell argument expression intact. The table uses `o200k_base`. The differences are identical under `cl100k_base`. Costs include registration in the first matching call and each later lookup. No extra provider request is needed for registration.

| Original result sent to the model | Calls | Submitted JS | Concise direct JS | Stored JS | Saving against concise direct |
| --- | ---: | ---: | ---: | ---: | ---: |
| Full tool result | 9,987 | 4,272,365 | 4,266,880 | 4,278,787 | −11,907 |
| Stdout alone | 22,302 | 4,059,505 | 4,018,433 | 3,958,257 | 60,176 |
| Explicitly JSON-stringified result | 3,313 | 844,961 | 831,706 | 826,627 | 5,079 |
| All three | 35,602 | 9,176,831 | 9,117,019 | 9,063,671 | 53,348 |

Shortening the submitted source directly saved 59,812 tokens. Adding helpers for all three shapes saved a further 0.59% of the concise direct fields. That policy won in 180 threads, lost in 248 and tied in 53. The 80-file development split had mainly full-result wrappers and **lost** 2,574 tokens with the same policy. The complete aggregate includes both splits and encodings. [Replay receipt](results.json)

For the stdout-only policy, the first line below registers and invokes the helper. Later calls use the second form. `ARGS` stands for the unchanged argument object. A fresh isolate must await the returned promise.

```js
store("y","async a=>text((await tools.exec_command(a)).output)");await eval(load("y"))(ARGS)
await eval(load("y"))(ARGS)
```

With `{cmd:"git status"}`, concise direct stdout costs 15 tokens, registration plus first use costs 30, and reuse costs 12. Six calls tie, and seven save three tokens. Across the holdout, 289 threads contained the stdout shape. Registration ran in 260 of them. The policy won in 200 threads, lost in 56 and tied in 33 of those 289. It also left 192 threads without stdout-shaped calls untouched. Recharging registration per recorded turn reduced the saving from 60,176 to 53,984 tokens. In the development split the stdout-only policy saved 1,264.

The full-result form `text(await tools.exec_command(ARGS))` is already cheap. Across the holdout, repeatedly using `await eval(load("x"))(ARGS)` tied or cost one more token per call before registration. The original full and stringified receipts included 4,747 ongoing shells with session IDs and 705 completed commands with nonzero exits. Changing these calls to stdout alone can discard the state an agent needs for its next action.

## What it costs to teach the helper

The following projections apply only to the matching stdout-only policy. The 14-token pointer names this benchmark. Its cost excludes opening the referenced file. The 41-token self-contained instruction shows both calls. The exact instruction strings appear in the receipt. Both encodings count them identically. Registration remains charged separately because the model must still generate it.

| Hypothetical exposure | Charged copies | Net saved with 14-token pointer | Net saved with 41-token instruction |
| --- | ---: | ---: | ---: |
| Once per logged holdout session ID | 639 | 51,230 | 33,977 |
| Once per session with a matched stdout call | 289 | 56,130 | 48,327 |
| Once per matched stdout call | 22,302 | −252,052 | −854,206 |
| Once per validated provider usage receipt | 88,046 | −1,172,468 | −3,549,710 |

With the example above, paying for the pointer once moves the first winning call from seven to eleven. The self-contained instruction moves it to twenty. The once-per-session projection assumes the model remembers the helper and uses it wherever the historical output shape matches. In development, charging the pointer once per logged session left 144 tokens saved. The self-contained instruction lost 2,016.

The provider row counts distinct observed increases in cumulative usage matching the last reported total. It excludes missing or inconsistent receipts. The 633 holdout files contained 639 distinct logged session IDs, including inherited session metadata. A rendered instruction can be retained, cached or removed on later turns. These projections charge exactly the stated number of copies and do not establish what a provider would bill.

## Result and storage checks

The classifier accepts a single literal shell argument object and either an inline await or one temporary result variable. It excludes JS comments, including tool pragmas, side effects, multiple shell calls, dynamic arguments and more complex result processing. Only originals with a completed outer Code Mode result qualify. The decoder retains the result shape, arguments, exception behavior and asynchronous wait. The stdout-only helper neither adds nor removes an exit field relative to its source.

For 17,637 zero-exit and 1,085 nonzero-exit stdout-only calls, the captured shell output exactly matched the model-facing text. Another 3,359 had a corresponding completion but different or clipped rendered text. For 221 the replay could not pair a unique completed shell command. These calls retain their original projection in the code comparison. A synthetic separate-isolate check covers success, empty-output failure, an ongoing shell and a thrown error.

The replay falls back to direct calls when an observed storage key conflicts or is dynamic. An offline check with the actual Code Mode bridge recovered a stored arithmetic function across fresh isolates. The holdout contained 576 keyed loads following a store under a different recorded turn ID. These observations leave service restarts, eviction, model recall and retries unmeasured.

## Reproduce

Use Python with `tiktoken`, Node.js and Acorn 8 (tested with 8.14.0). Put one JSON object per line in a local manifest with `format` set to `codex` and `path` set to a transcript file. An optional `limit` is a byte ceiling for a frozen file snapshot. The driver parses transcript source as data. It executes only the synthetic cases in the separate check. It prints aggregate counts without shell commands, paths, tool results or session identifiers.

```sh
deps=$(mktemp -d)
npm install --prefix "$deps" acorn@8.14.0
NODE_PATH="$deps/node_modules" python benchmarks/code_mode_wrappers/measure.py manifest.jsonl
python benchmarks/code_mode_wrappers/check.py
```
