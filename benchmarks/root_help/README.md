# Root help on demand

`cops -h` and `cops --help` list the installed root commands and groups and show how to look up a signature. Use `cops GROUP` for its children, `cops q KEY...` for a keyword search, and `cops q ID` for one operation's options. With command links installed, `8 KEY...` searches the same index. `cops -hh` prints the original full argparse help, including the description of each documented group. Named and numbered subcommands retain their existing help.

## Paired command benchmark

The baseline is public commit `3e877e0`. The command text costs four `o200k_base` tokens for each of `cops -h`, `cops --help` and `cops -hh`. Counts below include the command and returned stdout. Both implementations returned identical bytes for each candidate command.

| Path | Baseline | Compact root help |
| --- | ---: | ---: |
| `cops --help` | 392 | 102 |
| Full help directly, `cops -hh` | 392 | 392 |
| Full help after a first root probe | 392 from the original probe | 494 across both calls |

A first root probe saves 290 tokens. An agent that subsequently needs the full list spends 102 more tokens than the original single full lookup, plus its extra tool round. The full output is byte-identical to the old root help. Root help advertises recovery and the lookup commands. This change adds zero standing instructions. Adding the optional 17-token reminder in the [benchmark receipt](results.json) would charge it on every session where it was supplied.

| Fresh process, median ms | Baseline | Compact root help |
| --- | ---: | ---: |
| Native `cops --help` | 95.788 | 0.794 |
| Python `cops --help` | 104.690 | 101.695 |
| Native `cops -hh` | 129.326 | 129.308 |
| Python `cops -hh` | 125.146 | 125.222 |

The native build takes the group names and short help from the Python parser at build time. Full help still runs the original parser. These machine-specific timings cover process start through exit with captured stdout and stderr, warm filesystem and interpreter caches, and one warm-up per command. Each cell has 31 samples, with baseline and candidate order alternating. Output and status checks also cover lookup by word and ID, named and numbered command help, global options, and errors.

For new measurements, build both revisions with `make`. Use a Python environment with `tiktoken`. Pin both arms to the same available CPU with `taskset` if desired.

```sh
python benchmarks/root_help/measure.py BASELINE_CHECKOUT CANDIDATE_CHECKOUT
```

## Archived discovery commands

A frozen stand-alone command filter covered three Codex profiles and one Claude profile from December 1 through December 3, 2026 at 10:00 UTC, exclusive. It screened 161 Codex and 39 Claude transcript files. It matched direct invocations up to 240 characters and excluded shell pipes, compound commands, substitutions, globs, redirections and multi-line input. The search control counted the numbered and legacy ID spellings selected by that filter. No stand-alone Claude invocation matched.

| Codex command family | Successful calls | Command tokens | Shell output tokens |
| --- | ---: | ---: | ---: |
| Root help | 11 | 44 | 3,121 |
| Named command help | 6 | 33 | 929 |
| Numbered command help | 1 | 3 | 90 |
| Selected ID/search commands | 5 | 28 | 271 |

Each of the 23 full captured outputs appeared in the first subsequent model-facing tool result. The 11 root calls came from 11 distinct sessions. All 11 received workspace instructions specifically directing agents to use `cops --help`. Five used the same recurring assignment family, and one concerned development of COPS itself. These counts measure the cost of instructed discovery. Some results included other commands run in the same tool batch. Substituting the current public compact output into each matched span preserved surrounding text, its JSON escaping and trailing-newline treatment. The 11 complete tool-result texts measured 34,787 tokens originally and 32,581 after substitution, saving 2,206 on that replay. Shell output alone measured 3,121 and 1,078. The recordings contain two historical help formats and older command inventories, so this cross-version replay measures prospective output size. The paired command benchmark above holds the public parser inventory fixed.

All 11 next commands were available in the same turn and the five-following-command window covered 55 shell completions. Seven immediate commands were compound shell actions and four invoked other programs. A single third-following command included a named COPS help request and rendered its usage within a successful batch. No COPS operation or lookup was identifiable in these windows. Discovery adoption, provider-billed token changes and successful-task costs remain unmeasured here.
