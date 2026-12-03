# Reading several intervals from one file

`r tomlkit/items.py 116-205 1680-1720` reads both intervals in ascending line order, opening the file once. The full command takes 16 tokens with `o200k_base`. A comparable GNU sed invocation is `sed -n '116,205p;1680,1720p' tomlkit/items.py`. Both returned the same 4,393 bytes on the pinned TOMLKit source. [Executable benchmark](source_ranges.py) · [Measured inputs, output digests and timings](results/source-ranges.json)

## Command costs in actual coding sessions

| Sample | Session files with a match / screened | Complete shell commands | Multi-range sed expressions | Tokens saved over sed | Tokens saved over repeated-path r |
| --- | ---: | ---: | ---: | ---: | ---: |
| Development | 36 / 112 | 152 | 159 | 847 | 2,100 |
| File-disjoint holdout | 111 / 819 | 447 | 475 | 2,544 | 6,677 |
| Fresh TOMLKit cohort | 4 / 4 | 24 | 28 | 148 | 179 |

Each column prices the full recorded shell command with the original neighboring operations. The two comparison forms replace only the matched sed expressions. The table uses `o200k_base`. Against the recorded sed expressions, `cl100k_base` gave the same differences. The holdout contained 633 Codex and 186 Claude files. One malformed candidate record was excluded. These figures describe command strings. Whether an agent would discover the spelling, whether its client replays earlier commands, and whether it asks for a result again all affect total task tokens. Even a four-token hint in all 819 sessions would cost 3,276 tokens on its first exposure. [Per-client counts](results/source-range-commands.json) · [Historical command scanner](source_range_commands.py)

The scanner accepts literal single-file `sed -n` expressions in successful recorded shells, either alone or as members of top-level lists. It excludes pipes, redirected reads, overlapping ranges, dynamic operands and quoted scripts embedded in other commands. GNU sed visits disjoint ranges in file order, including when clauses appear out of order. The scanner sorts those ranges before pricing them. A successful compound shell can contain an unexecuted or failed member. The pricing is conditional on a readable file and an agent shell with the optional reader installed. The original client captures stay private.

## Replaying delivered source reads

A separate replay retained the original JavaScript and returned text for 54 calls in the four TOMLKit sessions. Across 115 eligible source reads (151 spans), ordinary commands and replies cost 118,995 tokens. The previous reader with session references cost 114,003. The same reader with grouped ranges cost **113,824**, saving **5,171 tokens (4.35%)** overall. Grouping the path accounts for 179 of that saving. Each of the 25 references expanded to the original bytes, including 20 retrieved after the file changed. Fetching the first reference once per attempt left 4,531 tokens saved. Fetching every reference in batches cost 162 more than ordinary shell reads.

The replay credited only source actually displayed to the model, restored the sequence of tracked edits, and preserved the surrounding shell output. It held the call sequence and client metadata fixed. The enrolled agents used their ordinary source tools. The live study records provider usage for those agents. Additional provider requests for recovery remain unmeasured. [Live task outcomes](tomlkit-frame.md)

## Bytes, exit codes and time

Three real selections on pinned public TOMLKit files cost 58 command tokens with GNU sed, 57 when repeating the file path in `r`, and 43 with the new syntax. Each returned identical bytes and status zero. Individual warm-cache medians ranged from 1.74–1.87 ms for sed, 1.42–1.60 ms for repeated-path reads and 1.38–1.54 ms for same-file reads (64 balanced launches per method). Source size and the location of the final range matter.

| Synthetic 16 MB file, median wall time | GNU sed | GNU sed with explicit quit | Repeated-path r | Same-file r |
| --- | ---: | ---: | ---: | ---: |
| Two ranges near the start | 23.41 ms | 1.73 ms | 1.57 ms | 1.62 ms |
| Three widely separated ranges | 28.33 ms | 29.91 ms | 17.80 ms | 12.34 ms |

The benchmark runs with reader history disabled and includes process startup and both output streams. It also checks binary bytes, a missing final newline, and a bounded pipe read while the writer stays open. A missing file exits 1 in the reader and 2 in GNU sed. Use ascending, nonoverlapping inclusive bounds. Overlapping sed print clauses can emit duplicates and require their original expression.

Run `make build/cops-read` and `python benchmarks/source_ranges.py --reader build/cops-read --rounds 64 --tokens`. Add `--tomlkit PATH` for the three verified public-source comparisons at the registered revision. For a local command audit, pass a JSONL manifest containing `format` (`codex`, `claude` or `app-server`) and `path` to `benchmarks/source_range_commands.py`. Token pricing uses tiktoken. The historical scanner also uses tree-sitter and tree-sitter-bash. [Pinned TOMLKit source](https://github.com/python-poetry/tomlkit/tree/29c31d2d08f6e6070345e07c8e0a0b9bb8a2ed85)
