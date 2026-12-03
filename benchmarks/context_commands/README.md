# Standalone names for stream filters

If the agent already runs numeric COPS commands from `~/.local/bin`, run `make install-filters` from the source checkout. For an existing custom directory, use `make install-filters BINDIR=/your/agent/bin`. These three case-sensitive links share the same native executable. The installer checks every name before creating links, accepts links to this build and refuses unrelated files, directories and dangling links. Upgrades from a different checkout require removing the old links explicitly. Plain `make install` and Python-only `cops link` install their usual numeric commands independently.

| Command | Equivalent | Operation |
| --- | --- | --- |
| `Paths [CMD ARG...]` | `g --- [CMD ARG...]` | Pack a newline-separated filename list |
| `Blocks [CMD ARG...]` | `g ---- [CMD ARG...]` | Fold repeated stdout blocks |
| `Decode` | `g --unpack` | Restore a complete packed stream from stdin |

For an existing filename pipeline, append `| Paths`. To retain the source command’s status as well as its stderr, use `Paths rg --files` or `Blocks lake env lean File.lean`. All arguments after a filter name are passed to the child. `Decode < saved-output` reconstructs retained bytes. A truncated frame reports an error and omitted tool output can only be recovered if retained upstream.

## Replay of 200 complete calls

The comparison uses the 57 previously qualified path displays (37 sessions) and 143 Lean/build displays (26 sessions). One session appears in both, giving 62 distinct source transcripts. Each spelling was substituted into the original shell command inside the recorded JavaScript or JSON arguments. Batched path calls sharing an argument object accumulated edits in order. The native entry points produced the same packed bytes via stdin and child execution, and every recorded body decoded exactly. Both tokenizers charge one token for each capitalized name, including after a space.

| Cohort | Calls | o200k command + output saved vs stock shell, `g` → names | cl100k, `g` → names |
| --- | ---: | ---: | ---: |
| Filename final pipe, direct | 11 | 362 → 373 | 361 → 372 |
| Filename final pipe, pipeline | 46 | 8,224 → 8,270 | 6,908 → 6,954 |
| Compiler, recent | 87 | 5,289 → 5,376 | 5,205 → 5,292 |
| Compiler, earlier disjoint | 56 | 1,167 → 1,223 | 1,153 → 1,209 |
| **Total** | **200** | **15,042 → 15,242** | **13,627 → 13,827** |

The choice of names saves exactly one input token in all 200 calls. The output savings belong to the existing formatters. Historical results came from Codex. Combined compiler stdout/stderr and timing between writes limit the compiler replay. The cohort totals include every qualifying call, including short replies that cost more to format. These measurements count each emitted argument and tool result once. [Filename replay](../rg_file_lists/matching.md) · [Compiler replay](../diagnostic_blocks/README.md)

As a numeric control, hypothetical IDs 180 for filename lists, 181 for blocks and 182 for decoding saved zero additional tokens on all 57 final pipes and six in total on the 143 normal compiler calls under either tokenizer. Shell whitespace before a decimal ID often uses its own token. Under the existing registry, each registered operation also exposes a Python route and a corresponding JSON ID. Stream filters can emit arbitrary bytes and forward arbitrary child options. The standalone entry points reuse those existing native semantics. No IDs were allocated.

### Discovery and recovery

The equivalent legend `Paths [CMD] packs filename lists; Blocks [CMD] folds repeated stdout; Decode restores.` costs 19 tokens with either encoder. Its `g` equivalent costs 24 o200k / 23 cl100k. Replacing an already-requested equivalent legend once in all 62 sessions would save another 310 / 248 tokens. Adding the new legend from scratch once per session would instead cost 1,178 tokens, exceeding the 200 invocation-token improvement by 978. The names are documented in the on-demand reference. There is no automatic guide. Provider input reuse, caching and task behavior were unobserved.

Immediate full decoding of all 57 path calls spent 228 fewer o200k argument tokens with the names (171 fewer cl100k). For the 143 compiler calls the equivalent full-decode arguments spent 566 fewer o200k tokens (423 cl100k). The complete original output is returned in either case. If a private packed log already exists, decoding all 20 folded compiler results with `Decode < "$p"` saves 60 o200k / 40 cl100k command tokens compared with `g --unpack < "$p"`. It still returns the same 26,166 raw o200k tokens plus new tool framing. [Recovery and per-route costs](results.json)

### Installed behavior and local timing

Neither the capitalized nor lowercase triple occupied an executable, alias, builtin or function in the tested host PATH, configured Bash and Fish login shells, or sh. The configured Fish shell did resolve `g` to a function. The capitalized names also keep `Paths` distinct from the existing `cops paths` operation. With the original PATH and a mount-isolated copy of its numeric command directory, sh, Bash and configured Fish all resolved the new names and preserved exact stdout, stderr and child status. The twelve preexisting context formatter tests also passed through the installed aliases.

Across 61 warm alternating launches per spelling on the same byte fixtures, median milliseconds for dispatcher / standalone were 1.82 / 1.73 for filename packing, 1.71 / 1.78 for block packing, and 1.30 / 1.32 for decoding. Both spellings execute the same binary. Run the installer and direct-command regression tests with:

```sh
make build/cops-context
python -m unittest discover -s tests -p 'test_context*.py'
```
