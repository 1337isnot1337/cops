# Compact the final path list of a search pipeline

`g --pack-paths` reads LF-delimited display text from stdin. It groups adjacent rows with a shared directory prefix. `g --unpack` restores the original bytes, including empty lines, CR, embedded control bytes and a missing final newline. The filter passes through long records as literals and escapes lines that resemble a frame. For arbitrary filenames requiring machine parsing, keep ripgrep's NUL output.

| Invocation | Exit status |
|---|---|
| `rg -l needle src \| head -50 \| g --pack-paths` | Default shell pipeline status is the final filter's status. |
| `g --pack-paths rg -l needle src` | The formatter runs the original command directly and propagates its status when formatting succeeds. |
| `g --pack-paths sh -c 'rg -l needle src \| head -50'` | The formatter propagates the wrapped shell's pipeline status and leaves its stderr alone. Specify the original shell and options when their semantics matter. |

Placing the formatter last preserves the input to filters, counts and consumers. Running `g --unpack` on retained packed bytes is lossless. Rerunning a search can give a different result if the underlying tree changed.

## Historical display costs

The same 112-file discovery and file-disjoint 819-file holdout as the filename listing study were scanned for successful ordinary ripgrep matched-file displays in Codex and Claude shells. The direct set accepts a lone search with an optional directory change. A separate exploratory set accepts end displays whose entire original pipeline consisted of the search and ordinary head, tail, sed range or sort filters. The filter changes only the final displayed stdout. Calls consumed by editing, counting, xargs and other data processing were excluded.

Each retained body was confirmed complete in a model-facing tool return. The native binary packed the actual visible body as bytes, and unpacking reproduced every body exactly. The local o200k_base estimate changes the command and replaces the original bytes in that serialized tool result. It excludes model discovery, new decisions and whole-task provider usage.

| Holdout | Calls | Original command | Command with final filter | Command retaining child status | Returned tokens removed | Net saved with child status |
|---|---:|---:|---:|---:|---:|---:|
| Direct search | 11 | 567 | 633 | 622 | 395 | 340 |
| Existing display pipeline | 46 | 2,335 | 2,611 | 3,057 | 8,364 | 7,642 |

In the 46 display pipelines across 28 sessions, using the plain final pipe saved 8,088 command-plus-return tokens, with 31 wins and 15 losses. Explicitly wrapping the original pipeline with `sh -c` gave 29 wins and 17 losses. Two returns accounted for 1,758 of the 8,364 removed return tokens. All retained holdout bodies were from Codex. Claude had 43 positive-list occurrences in compound commands or pipelines and zero complete qualifying end-display receipts. The original shell records confirmed success for the retained cases. Independent stderr bytes and intermediate pipeline statuses could not be reconstructed from every historical tool receipt.

The search recognized `-l` and `--files-with-matches`. No confirmed `--files-without-match` body qualified. In ripgrep `-L` follows symbolic links. Native fixture controls checked positive, negative, traversal, absent-match and malformed-regex cases for exact recovered bytes, child status and stderr.

Recovery costs depend on how the packed bytes are kept. Feeding all 46 original pipelines through the formatter and its decoder in the same shell would cost 2,841 command tokens, 506 more than the originals, and return the original output. Rerunning all 33 changed searches would add 1,691 invocation and 37,244 raw source tokens on a stable tree. No automatic cache or recovery is assumed.

A warm fixture containing 120 files timed `rg -l --sort path needle . | head -n 100` over 31 alternating measurements per form. Median elapsed times were 4.381 ms for the original shell pipeline, 4.950 ms for the final pipe and 4.759 ms for the status-preserving wrapper. These local wall times vary with the repository and host. [Aggregate receipt](matching.json)

## Short spelling for the final filter

`g ---` selects the same formatter as `g --pack-paths` when the three dashes are its first argument. `g --- COMMAND ARG...` runs a child and propagates its status. `g -- ---` searches for the literal three dashes using ripgrep. The shipped binary adds this mode to the existing optional executable.

We replayed the same 57 held-out complete filename displays with the real tool-call arguments and model-facing serialized returns. For one background operation we recovered the originating shell call and the later poll that delivered its output. All 57 short-form packed bodies matched the long form byte-for-byte and unpacked exactly. The following figures include shell quoting inside the original JS or JSON envelope. Positive numbers are local command-plus-return tokens saved relative to the original shell tool interaction.

| Tokenizer | Calls | Final pipe, long → short | Wins / ties / losses | Child status, long → short | Wins / ties / losses |
| --- | ---: | ---: | --- | ---: | --- |
| o200k, direct | 11 | 329 → 362 | 8 / 0 / 3 for both | 340 → 373 | 8 / 0 / 3 for both |
| o200k, pipeline | 46 | 8,086 → 8,224 | 31 / 0 / 15 for both | 7,454 → 7,592 | 29 / 0 / 17 for both |
| cl100k, direct | 11 | 328 → 361 | 8 / 0 / 3 for both | 339 → 372 | 8 / 0 / 3 for both |
| cl100k, pipeline | 46 | 6,770 → 6,908 | 31 / 0 / 15 for both | 6,192 → 6,330 | 27 / 0 / 19 → 28 / 0 / 18 |

Adding a final filter across all calls cost 344 input tokens for `--pack-paths`, 230 for `--list`, 194/195 for `-=` and **173 for `---`** (o200k/cl100k). For plain command strings the corresponding long and short totals were 342 and 171. As a separate control, we serialized each command into a Bash tool’s JSON argument object. The long and short totals there were also 342 and 171 on both tokenizers. All matched historical receipts came from Codex. The JSON control estimates a payload cost and provides no measurement of Claude’s provider tokenizer. The saved input has the same size when the same pipeline immediately decodes the result with `g --unpack`. In that control, the output is the full original and every call costs additional input.

The existing, on-demand shortcut paragraph becomes six tokens shorter on both tokenizers. A new instruction, “For final filename lists append | g ---; g --unpack restores.”, would cost 15 or 14 tokens. Adding it once per participating session costs 555 or 518 tokens across 37 distinct sessions, exceeding the 171-token change in these calls. If injected into every measured input, it would cost 324,540 or 302,904 tokens over 21,636 increasing usage receipts. As a fixed-trajectory sensitivity, counting the three-token saving once per emitted call and in each subsequent observed input through the next recorded compaction gives 9,561 tokens on either tokenizer. Prompt retention, provider framing and cache reuse can change this estimate. This change updates the existing reference without adding a startup instruction.

The short and long pipe forms took 3.649 and 3.624 ms respectively over 41 alternating launches per form on the existing 120-file fixture. Bash, sh and fish preserved the literal-pattern case, child status, and exact recovery in local tests. [Measurement receipt](short_filter.json)
