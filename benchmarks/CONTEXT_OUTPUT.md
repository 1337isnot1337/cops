# Native search output

Build the optional terminal formatter with `make build/cops-context`. Use `make install-context BINDIR=/path/to/agent/bin` to give the binary the one-token name `g` on an agent’s PATH. The target preserves any existing command with that name. The formatter passes ordinary ripgrep arguments unchanged to `rg` and groups numbered matches by path. Use `g --exec COMMAND ARG...` to format the final stdout of an existing command or shell pipeline. Both forms pass through the command's stderr and shell exit status. The formatter may buffer up to 64 result rows per block, so stdout and stderr may interleave differently. Use this format at the point where an agent reads the result. Programs that consume conventional ripgrep rows can read the expanded stream.

## Numbered searches without surrounding lines

A header like `@@4<TAB>src/reader.c:` supplies the path for the next four hits. Each row starts with its line number and a colon. A colon alone in that field advances by one line. Consecutive hits can also share a range like `@@10-16:*<TAB>src/reader.c`. [Example and decoding](../docs/reference.md#ripgrep-and-diagnostic-output)

I compared 12 searches on the COPS source tree. Both versions of `g` restored the original output byte for byte in every case.

| Tokens for command and complete stdout | `rg` | `rg --heading` | `g` at fb56962 | `g` with shared paths |
| --- | ---: | ---: | ---: | ---: |
| o200k_base | 409,847 | 308,944 | 393,392 | 307,153 |
| cl100k_base | 403,911 | 303,613 | 387,622 | 301,836 |

With o200k_base the new formatter used 21.9% fewer tokens than the previous version and 0.6% fewer than headings. Headings were cheaper on six individual searches. A few large results dominate these totals. An agent that clips output will see different counts. This comparison excludes the rest of a session, cache reuse and provider prices.

To reproduce, extract `git archive fb5696297f40f836afa9d0d1fa580abc48f4c32f src tests native` into an empty directory. Build each formatter in its own checkout. In the extracted tree, run each command in the table with `--sort path -n -F "$term" src tests native`. The terms were `return`, `TODO` (no hits), `raise`, `pytest`, `import`, `cache`, `self.assertEqual`, `json`, `"def "` (trailing space), `error`, `args` and `main`. I used ripgrep 16.0.0 on Linux with no config. For each command I counted the shell text from `shlex.join` and UTF-8 stdout separately with `tiktoken` 0.14.0 `encode_ordinary`, then added the counts.

## Earlier context measurements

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
