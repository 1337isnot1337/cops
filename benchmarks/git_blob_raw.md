# Raw ranges from Git blobs

`30 -r REV:PATH FIRST LAST` streams inclusive physical lines from one Git blob. Its named form is `cops repo lines -r`. The command reads the object once, preserves its bytes and LF delimiters and stops when it reaches the requested end. A selection past EOF succeeds with the available bytes. Raw output requires an unnumbered stream and rejects JSON and save flags.

## Historical command comparison

An offline holdout covered 819 Codex and Claude main and worker session files, disjoint from the original 112-file discovery set. We parsed successful standalone Git display commands, optionally with a repository selection or directory change, and retained literal head or sed ranges. This produced 186 range commands in 75 sessions. Stored shell captures for 85 exceeded 6,000 characters.

We independently resolved immutable object versions in available Git object stores and verified their selected bytes against historical shell captures. Ten ranges in eight sessions met that standard. All ten complete source ranges were also positively matched in the corresponding model-facing tool returns. Many historical working directories had disappeared and a slice from a mutable ref could not establish the original object. Running native raw mode and the original Git selection against the verified objects produced identical bytes on all ten.

| Verified cases | Calls | Original invocation tokens | Raw invocation tokens | Identical stdout tokens | Bytes |
|---|---:|---:|---:|---:|---:|
| Above the ordinary preview limit | 3 | 149 | 142 | 6,297 | 23,659 |
| Below the limit | 7 | 371 | 351 | 6,928 | 24,566 |
| Total | 10 | 520 | 493 | 13,225 | 48,225 |

Above the preview limit, the existing plain command showed a preview and a private artifact path. On these three LF-terminated ranges, each artifact omitted the final LF. `530 … | jq -r '.lines[]'` recovered all three ranges using 160 invocation tokens, compared with the original commands' 149. Unterminated and invalid-UTF-8 inputs also need an exact-byte mode.

**Including stdout, the ten calls cost 13,745 tokens with Git and 13,718 with raw mode.** The seven sed pipelines saved 32 invocation tokens together. The three head pipelines cost five extra tokens together. On the broader 186-command set, the 136 sed substitutions saved 665 invocation tokens and the 50 head substitutions cost 69 extra. Those broader counts are syntactic estimates. The original bytes could be verified for only the ten calls above.

A lookup with `8 30` cost 20 command-plus-return tokens. Charging it once saves seven tokens across the ten verified calls. Charging it once per observed session costs 133 extra tokens across the ten calls or 904 extra on the broader set. These measurements use `o200k_base` on commands and output. No live model ran, so the results do not establish agent adoption, provider-token savings or task time.

The ten verified ranges were also timed from a shell against warm local objects with the historical paths mapped to the surviving object database. Each command was warmed once, then the two forms alternated for six measured runs per range. Median elapsed time over 60 runs per form was 6.51 ms for raw mode and 7.32 ms for the Git pipeline. Host load and Git object storage affect these timings.

## Reproduce the portable comparison

Build the native executable with `make`, then run `python benchmarks/git_blob_raw.py` with `tiktoken` installed. It creates a temporary Git repository, checks the complete output bytes and counts command and stdout tokens for three synthetic cases. The historical captures are private. [Portable fixture receipt](results/git-blob-raw.json)
