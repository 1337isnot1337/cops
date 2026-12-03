# One-token final listing

`List -la DIR` runs the external `ls` found on PATH, with the original arguments, and packs its stdout. The child sees the program name `ls`. Its diagnostics, signals and exit code have the same handling as `g --ls ls -la DIR`. `List --help` forwards the original manual. The opt-in `make install-filters` target creates a case-sensitive link in the agent's bin directory. It checks all destination names for collisions first.

Use this spelling when the returned listing is the final display. Keep the original producer when `head`, `sort`, `awk` or another command consumes its rows. For an existing `ls -la DIR | head -20` display, the equivalent compact form is `ls -la DIR | g --ls head -20` with the native `g` installed. When a shell function shadows `g`, use `command g` or its external path. To preserve shell-specific `ls` functions, keep them in the originating shell and format their final stdout. `Decode` restores a complete packed stream.

## Replayed costs

We reused both cohorts from the [long-list controls](README.md). Before the new replay we fixed the substitution to unqualified `ls` in directly displayed listings. A qualified program path stayed explicit. GNU ls can include the invoked program name in help and diagnostics. Every prior head pipeline retained its final-consumer wrapper. No sort or other internal row consumer qualified for this replay. All 423 Codex captures identified Bash as their shell. The other 154 were completed Claude Bash calls. The records establish the command and returned listing. Historical function and alias resolution remains unknown.

| Calls | Plain shell command + visible output (o200k) | All `g --ls` | `List` with final-head fallback | Saved vs plain |
|---|---:|---:|---:|---:|
| Development, 59 final listings and 35 pipelines | 77,256 | 70,800 | 70,623 | 6,633 |
| Holdout, 390 final listings and 93 pipelines | 457,958 | 431,961 | 430,791 | 27,167 |

`List`, `LS`, `Dir`, `Listing` and `Files` tied on all rewritten full command strings on both tokenizers. We selected `List` and observed no preexisting command of that name on the test host. In the holdout, `List` saved three invocation tokens in all 390 eligible placements over `g --ls ls`. The mixed routing produced 372 wins, 98 ties and 13 losses against plain commands. On cl100k the total saving was 27,080. The 13 losses are head pipelines with no compressible rows. They cost three extra command tokens each.

For an envelope check, we required unique original command and output spans in their enclosing tool arguments and results, allowing JSON escaping and a transport-stripped trailing newline. Edits to the same enclosing call were accumulated before counting. For Codex we counted the recorded tool argument text and model-facing return text. For Claude we counted compactly serialized Bash input plus its matching result text. Tool names, protocol metadata, provider serialization and subsequent model requests are outside these totals. Eleven holdout commands and one development command lacked paired verified spans.

| Distinct matched tool envelopes | Plain args + results, o200k | Generic packed | Mixed |
|---|---:|---:|---:|
| Development, 93 calls | 245,973 | 239,743 | 239,569 |
| Holdout, 471 envelopes containing 472 commands | 1,001,829 | 976,490 | 975,347 |

For cold discovery, the following 32-token instruction replaced the prior 30-token o200k or 29-token cl100k instruction.

> List replaces external ls for final long listings. Before other consumers keep ls. Wrap final head with g --ls. @@L shares the prefix. Decode restores.

Charging it once per participating holdout session leaves 19,839 saved o200k tokens relative to plain commands, 712 more than the old guide and generic command. Charging it to every one of the 819 sessions leaves 959 saved. Simply adding the nine-token hint “List replaces external ls for final displays only.” to the old guide in each of the 197 sessions that had a name-eligible call would *cost* 603 tokens over the generic approach. The replay estimates conditional savings on recorded interactions. It provides no measured model adoption or billing effect.

## Native and shell controls

The native replay passed each retained final display through an external `ls` fixture that returned the retained bytes. The fixture ignored filesystem operands. Pipelines passed the post-head stream through the generic installed binary. Packed streams matched the previous mode and all recovered bytes matched the original retained bytes. A real GNU directory, separate from the captured data, verified filenames, symlinks, hidden entries, argument boundaries and diagnostics. A PATH sentinel confirmed a single invocation, unchanged flags, preservation of child exit 13 and signal status 143. Missing external ls returned 127.

On the test host, `List` resolved to the installed external name in Bash, stock Fish and configured Fish. All three decoded outputs matched `command ls`. The configured Fish `ls` function produced different output from external ls on the same fixture. Both shells also honored a deliberately defined `List` function ahead of PATH. Check `type List` in a customized shell. The installer leaves the existing external ls and shell functions in place.

In 45 rotating warm runs per command, median plain/generic/named times on the 96-file directory fixture were 6.71/8.32/8.25 ms. For the one-file control they were 5.94/7.35/7.40 ms. One token was enough to name the operation. The named and generic forms used the same binary and took comparable time in this measurement. [Receipt and tokenizer comparisons](names.json)

```sh
make build/cops-context
make install-filters BINDIR="$PWD/build/filter-bin"
python benchmarks/ls_prefix/fixture.py build/cops-context --list build/filter-bin/List --runs 45
```
