# Native search output

Build the optional terminal formatter with `make build/cops-context`. Use `make install-context BINDIR=/path/to/agent/bin` to give the binary the one-token name `g` on an agent’s PATH. The target preserves any existing command with that name. The formatter passes ordinary ripgrep arguments unchanged to `rg` and groups matches by path. Use `g --exec COMMAND ARG...` to format the final stdout of an existing command or shell pipeline. Both forms pass through the command's stderr and shell exit status. The formatter may buffer up to 64 result rows per block, so stdout and stderr may interleave differently. Use this format at the point where an agent reads the result. Programs that consume conventional ripgrep rows can read the expanded stream.

## Numbers in filenames

**5.9% fewer tokens** across 48 searches of 44 JSON Lines files. In a name like `click-1-both.jsonl`, the old formatter read `-1-` as a context line number. Its 170 group headers all showed partial filenames. The new formatter printed 1,749 explicit paths and every one matched a tracked file. Both versions restored the original ripgrep bytes on every search.

| Commands and complete replies | `rg` | `rg --heading` | `g` at c4c4419 | Updated `g` |
| --- | ---: | ---: | ---: | ---: |
| o200k_base | 1,989,254 | 1,842,726 | 1,963,910 | 1,847,673 |
| cl100k_base | 1,986,672 | 1,840,144 | 1,961,328 | 1,845,091 |

`rg --heading` cost 0.27% less overall. The updated `g` cost less on 13 calls and kept the distinction between hits and surrounding rows in uncolored output. These are search costs alone. The sample deliberately selects names containing a number between dashes.

To repeat the comparison, use the `benchmarks` tree at `c4c4419cdbdf2b7b1a9018b2864ae77ffcd25322` with ripgrep 16.0.0 on Linux. Run each command with `--sort path -F TERM -g '*-[0-9]-*.jsonl' benchmarks`. Repeat with `-n`, `-C2` and `-n -C2` before `-F`. Use `message`, `usage`, `input`, `output`, `tokens`, `Grep`, `Read`, `Bash`, `Edit`, `Write`, `tool_use` and `assistant`. Count the command from `shlex.join` and stdout separately with `tiktoken` 0.14.0 `encode_ordinary`. Stderr was empty. Check each explicit header path against `git ls-files` and compare `g --unpack` with plain ripgrep for the same flags.

## Plain searches and context ranges

We compared the same 12 searches in three modes on each of two source trees. Plain searches now group repeated paths. With surrounding lines, consecutive ranges can reuse the preceding filename. Numbered searches without context served as a control.

| Tree and flags | `rg` | `rg --heading` | `g` at 4981b7c | Current `g` |
| --- | ---: | ---: | ---: | ---: |
| COPS, plain | 373,723 | 273,464 | 373,723 | 277,316 |
| COPS, `-n` | 409,847 | 308,944 | 307,153 | 307,153 |
| COPS, `-n -C2` | 1,269,785 | 901,670 | 893,417 | 859,470 |
| python-dotenv, plain | 11,537 | 8,321 | 11,537 | 8,394 |
| python-dotenv, `-n` | 12,721 | 9,402 | 9,275 | 9,275 |
| python-dotenv, `-n -C2` | 29,674 | 18,412 | 17,865 | 17,085 |

These are o200k_base counts for the command plus full stdout. Ordinary headings cost slightly less for plain searches on both trees. The new `g` cost less than headings for the two numbered modes. All 72 outputs decoded to the exact bytes from `rg`. This replay excludes any model calls, clipping and cache costs.

Use the COPS snapshot and terms below. For [python-dotenv 1.0.1](https://github.com/theskumar/python-dotenv/tree/d6c0b9638349a7dd605d60ee555ff60421c1a594), search `src tests` for `as_bool`, `as_int`, `as_list`, `__all__`, `get_key`, `cli`, `click`, `KEY`, `dotenv`, `Key not found`, `default` and `value`. We picked these terms from [the reported task](https://github.com/1337isnot1337/cops/issues/16) and the source. This measures search output only. The reporter’s agents chose their own commands.

Run each program with `--sort path`, then the flags in the table, then `-F "$term"` and the directories. Keep searches that find nothing. Compare both versions of the packed output with the original using the current `g --unpack`. The numbered control also produced identical packed bytes on both versions.

A long line used to force the formatter to allocate space for the entire row before deciding to pass it through. We piped 32 MiB of zeros without a newline into `g --pack` and expanded the stream with `g --unpack`. The median peak resident memory of the packer over five runs fell from 34,464 to 1,720 KiB on Linux. We measured the child with [resource_run.c](resource_run.c) and compared the recovered bytes with `head -c 33554432 /dev/zero`.

## Surrounding lines without line numbers

`g -C2` used to repeat the path on almost every line. We ran the same searches as above with `-C2`, `-A3` and `-B1`, without `-n`. The new formatter shares one path across adjacent windows. Of 72 searches, 54 got shorter and 18 tied. Counting each command and all of stdout in o200k_base, the total fell from 2,768,271 tokens to 2,009,947 (**27.4%**). The COPS tree accounts for most of that total.

| Tree and flags | `rg` | `rg --heading` | `g` at 13d7e43 | New `g` |
| --- | ---: | ---: | ---: | ---: |
| COPS, `-C2` | 1,145,787 | 779,977 | 1,126,152 | 806,006 |
| COPS, `-A3` | 997,761 | 686,887 | 978,113 | 709,424 |
| COPS, `-B1` | 619,142 | 436,323 | 599,623 | 452,209 |
| python-dotenv, `-C2` | 25,956 | 14,877 | 25,317 | 15,939 |
| python-dotenv, `-A3` | 23,964 | 14,363 | 23,325 | 15,208 |
| python-dotenv, `-B1` | 16,380 | 10,610 | 15,741 | 11,161 |

`rg --heading` took 1,943,037 tokens. It was cheaper on 54 calls. In these uncolored results it drops the distinction between matched and surrounding lines. If you need that distinction, `g` marks each hit with a colon and [keeps the original rows recoverable](../docs/reference.md#ripgrep-and-diagnostic-output). We checked the exit status and stderr against ripgrep and expanded all 72 outputs byte for byte. The other 72 calls above kept the same packed bytes.

For the [README example](../README.md), run `rg -C2 'usecwd: bool' src` and `g -C2 'usecwd: bool' src` in python-dotenv 1.0.1. Count the shell text without the prompt and stdout separately. Both o200k_base and cl100k_base gave 78 and 54 tokens. These measurements cover one shell call at a time. They exclude agent behavior and cache pricing.

## Numbered searches without surrounding lines

A header like `@@4<TAB>src/reader.c:` supplies the path for the next four hits. Each row starts with its line number and a colon. A colon alone in that field advances by one line. Consecutive hits can also share a range like `@@10-16:*<TAB>src/reader.c`. [Example and decoding](../docs/reference.md#ripgrep-and-diagnostic-output)

I compared 12 searches on the COPS source tree. Both versions of `g` restored the original output byte for byte in every case.

| Tokens for command and complete stdout | `rg` | `rg --heading` | `g` at fb56962 | `g` with shared paths |
| --- | ---: | ---: | ---: | ---: |
| o200k_base | 409,847 | 308,944 | 393,392 | 307,153 |
| cl100k_base | 403,911 | 303,613 | 387,622 | 301,836 |

With o200k_base the new formatter used 21.9% fewer tokens than the previous version and 0.6% fewer than headings. Headings were cheaper on six individual searches. A few large results dominate these totals. An agent that clips output will see different counts. This comparison excludes the rest of a session, cache reuse and provider prices.

To reproduce, extract `git archive fb5696297f40f836afa9d0d1fa580abc48f4c32f src tests native` into an empty directory. Build each formatter in its own checkout. In the extracted tree, run each command in the table with `--sort path -n -F "$term" src tests native`. The terms were `return`, `TODO` (no hits), `raise`, `pytest`, `import`, `cache`, `self.assertEqual`, `json`, `"def "` (trailing space), `error`, `args` and `main`. I used ripgrep 16.0.0 on Linux with no config. For each command I counted the shell text from `shlex.join` and UTF-8 stdout separately with `tiktoken` 0.14.0 `encode_ordinary`, then added the counts.

## Consecutive matches in numbered context

When three or more adjacent lines match, the header can list the first and last number. For example, `g -n -C2 -F value src` in python-dotenv 1.0.1 shows `@@31-39:33-35,37` in `src/dotenv/__init__.py`. Four lines matched. The other five are context. The nine source lines below the header stay intact.

We compared the formatter at [87a574f](https://github.com/1337isnot1337/cops/commit/87a574f17003ab0f4b802d42e294b28d74d46f04) with the range format. For each tree, run `g --sort path -n -C2 -F "$term" DIRS` with the 12 terms and directories in [filename and count searches](#filename-and-count-searches). The COPS search used the fb56962 source snapshot above. We counted the shell command and full stdout separately with o200k_base.

| Tree | Before | With ranges | Shorter replies |
| --- | ---: | ---: | ---: |
| COPS | 859,470 | 855,677 | 11 |
| python-dotenv | 17,085 | 16,985 | 4 |
| Click | 123,414 | 122,741 | 6 |
| curl | 2,141,140 | 2,131,076 | 10 |
| fmt | 919,824 | 916,346 | 11 |

The total fell from 4,060,933 to 4,042,825 tokens (0.45%). Of the 60 replies, 42 shrank and 18 stayed the same. Both versions matched ripgrep’s exit code and stderr. The new decoder restored ripgrep’s exact stdout from both sets. These totals include long outputs an agent may truncate.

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

## Filename and count searches

`g -l error src` can share one directory across matching filenames. `g -c error src` does the same for matching line counts. You can put the output flag on either side of the pattern. The formatter forwards the original arguments to ripgrep. Use `g --unpack` before a program that expects ripgrep rows.

We compared [the previous formatter](https://github.com/1337isnot1337/cops/tree/06a21c56de27da128f26d4634e0a0e10dc541e09) with the same commands after grouping. The old totals also match plain `rg` here. Each row counts the command and full stdout for 49 calls.

| Tree | o200k_base | cl100k_base |
| --- | ---: | ---: |
| COPS | 39,250 → 34,142 | 39,017 → 33,932 |
| python-dotenv | 2,920 → 2,402 | 2,901 → 2,399 |
| [Click 8.2.1](https://github.com/pallets/click/tree/fd183b2ced1cb5857784fe7fb22f4982f671f098) | 8,576 → 6,518 | 8,500 → 6,424 |
| [curl 8.14.1](https://github.com/curl/curl/tree/fdb8a789d2b446b77bd7cdd2eff95f6cbc814cf4) | 316,437 → 221,645 | 315,152 → 221,286 |
| [fmt 11.2.0](https://github.com/fmtlib/fmt/tree/40626af88bd7df9a5fb80be7b25ac85b122d6c21) | 16,913 → 13,843 | 16,692 → 13,594 |

All 245 calls preserved the exit code and decoded bytes. With o200k_base, 197 replies cost less, 45 tied and three cost two extra tokens each. Those three searches for `abort` in fmt grouped two files under `test/gtest/gtest/`. curl accounts for 90% of the reduction. Complete lists already cost the same with `g --paths`.

To replay, run `g --files --sort path DIRS` once per tree. Then run `g --sort path FLAG -F TERM DIRS` with `-l`, `-c`, `--files-without-match` and `--count-matches` for each term. Keep empty results. Use ripgrep 16.0.0 without a config and count the shell spellings with `shlex.join` as above.

- Use the COPS and python-dotenv inputs above. For Click, use the COPS terms on `src tests`.
- For curl (`lib src tests`) and fmt (`include src test`), use `return`, `TODO`, `struct`, `void`, `namespace`, `static`, `const`, `#include`, `error`, `int`, `abort` and `size_t`.

### Putting the flag after the pattern

`g error -l src`, `g -e error -l src` and `g -l error src` now group the same files. We repeated the 48 COPS searches above with the result flag in three positions. All 144 calls kept ripgrep’s exit status and stderr. Decoding the output recovered the original stdout byte for byte.

| Arguments between `g --sort path` and `src tests native` | [Before](https://github.com/1337isnot1337/cops/tree/2756d8bb2bd5ec2d426e24270518ec256cf5a493) | Current |
| --- | ---: | ---: |
| `FLAG -F TERM` | 33,046 | 33,046 |
| `-F TERM FLAG` | 37,940 | 33,046 |
| `-F -e TERM FLAG` | 38,036 | 33,142 |

These totals count commands and full replies with o200k_base. For each of the last two rows, 44 calls cost less and four tied. With cl100k_base, the second row dropped from 37,716 to 32,844 and the third from 37,812 to 32,940.

## Filename lists

Run `g --paths [DIR ...]` for a complete list with ripgrep’s file and ignore rules. Use `g --paths -g '*.py' --hidden src` to scope it. The mode also accepts type filters, `--no-ignore`, `--follow`, `--sort` and `--sortr`. Use `--` before paths beginning with a dash. It reads NUL-delimited names from ripgrep, keeps their original order, and groups adjacent files when their common directory would cost more to repeat. A header such as `@@3<TAB>src/tests/` supplies the prefix for the next three basenames.

Pipe the result into `g --unpack` to reconstruct the original uncolored newline-separated byte stream. A filename containing a line break contributes that same line break to the reconstruction. For machine processing of arbitrary filenames, use `rg --files -0` directly. Use the compact format at the end of a command shown to an agent. A downstream filter such as `rg '^src/'` sees different lines after grouping.

Across 93 held-out complete direct listings, invocation cost stayed at 2,454 tokens and the model-facing result texts fell by 7,534 tokens. All 93 decoded to identical bytes. [Exact costs, timings and use in a pipeline](rg_file_lists/README.md)
