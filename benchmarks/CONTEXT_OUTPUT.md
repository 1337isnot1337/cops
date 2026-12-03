# Native context output prototype

Build the optional terminal formatter with `make build/cops-context`. Use `make install-context BINDIR=/path/to/agent/bin` to give the binary the one-token name `g` on an agent’s PATH. The target preserves any existing command with that name. It accepts ordinary ripgrep arguments, passes them unchanged to `rg`, and compacts consecutive numbered result lines. Use `g --exec COMMAND ARG...` to format the final stdout of an existing command or shell pipeline. Both forms pass through the command's stderr and shell exit status. The formatter may buffer up to 64 result rows per block, so stdout and stderr may interleave differently. Use this format at the point where an agent reads the result. Programs that consume conventional ripgrep rows can read the expanded stream.

A block header such as `@@10-16:12,15<TAB>src/main.py` introduces seven literal source lines in order. Source lines 12 and 15 matched. The other five were context. An empty path field corresponds to bare numbered lines. Unpacked rows use the original path, separators, numbers, source text and line endings. Literal result lines beginning with two at signs gain one escape character. `g --unpack < packed.txt` restores the original bytes. `g --pack` formats an already selected input stream. When the exit status of an existing pipeline matters, wrap its original shell invocation with `--exec`.

In the historical replay, 17 direct searches used 500 command tokens with either name. Their returned data shrank from 22,955 to 20,922 tokens. Wrapping the eight original selectors in an extra shell increased their command text by 103 tokens, and their returned data shrank from 12,904 to 8,647. All 25 retained outputs expanded byte-for-byte. The combined command and output total fell from 36,700 to 30,513 o200k tokens. Those earlier records combine stdout and stderr. All 25 came from Codex. Fourteen additional Claude context searches appeared inside compound commands without isolated matching results. Adoption, subsequent context growth and changes in task success require a live comparison.

The pinned python-dotenv fixture checks ordinary ripgrep, ripgrep's built-in headings and the native formatter directly. With one searched file, command plus output cost 187 tokens with ripgrep, 189 with headings and 160 with compact output. With multiple files, the corresponding totals were 427, 240 and 232. Headings accounted for most of the multi-file saving. Wrapping a separate `head` selection reduced 227 tokens to 142 while returning the same 15 original rows on expansion. These three native calls took approximately 0.55, 0.57 and 1.72 milliseconds longer than the corresponding ordinary shells on one machine (31 rotated repeats).

The scoped filename-only audit found two attributable result sets with three paths. Grouping their directories saved zero output tokens. A new direct filename-only command was projected to save 38 invocation tokens across the 24 scoped calls that already began with the literal list flag. The prototype targets numbered source rows.

```sh
make build/cops-context
python tests/test_context_output.py -q
python benchmarks/context_output_costs.py PYTHON_DOTENV_CHECKOUT build/cops-context --repeat 31
```

The benchmark requires Linux CPU affinity, `git`, Bash, ripgrep and `tiktoken`. It extracts upstream Git object `d6c0b9638349a7dd605d60ee555ff60421c1a594`, verifies full decoded stdout, and records wall time through the shell. The machine-readable numbers are in [the receipt](results/context-output.json).

## Filename lists

Run `g --paths [DIR ...]` for a complete list with ripgrep’s file and ignore rules. Use `g --paths -g '*.py' --hidden src` to scope it. The mode also accepts type filters, `--no-ignore`, `--follow`, `--sort` and `--sortr`. Use `--` before paths beginning with a dash. It reads NUL-delimited names from ripgrep, keeps their original order, and groups adjacent files when their common directory would cost more to repeat. A header such as `@@3<TAB>src/tests/` supplies the prefix for the next three basenames.

Pipe the result into `g --unpack` to reconstruct the original uncolored newline-separated byte stream. A filename containing a line break contributes that same line break to the reconstruction. For machine processing of arbitrary filenames, use `rg --files -0` directly. Use the compact format at the end of a command shown to an agent. A downstream filter such as `rg '^src/'` sees different lines after grouping.

Across 93 held-out complete direct listings, invocation cost stayed at 2,454 tokens and the model-facing result texts fell by 7,534 tokens. All 93 decoded to identical bytes. [Exact costs, timings and use in a pipeline](rg_file_lists/README.md)
