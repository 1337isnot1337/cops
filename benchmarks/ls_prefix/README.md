# Repeated metadata in a long directory listing

`g --ls ls -la DIR` runs the original command and groups consecutive output rows with identical permissions, link count, owner and group. The optional `List -la DIR` name runs the same external ls with fewer invocation tokens. [Name and pipeline comparison](names.md). A header without a star, `@@L3<TAB>PREFIX`, means each of the next three literal lines begins with the displayed prefix, including its trailing space. Size, timestamp, filename, symlink target and sort order stay visible. `g --unpack` or the optional `Decode` command restores the original bytes.

When consecutive rows have the same English month, day and time or year,
the header can also share that text. In the following example replace
`*` with the padded size at the start of each row, then append the rest of
that row after the timestamp. The first size includes three leading spaces.

```text
@@L3	-rw-r--r-- 1 owner group * Dec 25 18:19
   1 README
2048 Makefile
  16 config
```

A run within a mixed listing gets its own header only when the repeated
timestamps cover the extra headers and an eight-byte margin. Nondecimal
sizes and unfamiliar dates retain their original text. Use a matching decoder for starred headers. The measurements below
used the earlier prefix-only encoder.

For an existing `ls -la DIR | head -20` display, use `ls -la DIR | g --ls head -20`. The original consumer selects its 20 input lines before packing. The child wrapper looks up its executable on PATH, retains its exit status and passes stderr directly to the caller. Shell aliases and functions need to stay in the originating shell. Plain `g --ls` reads stdin. The encoder buffers up to 64 rows or 64 KiB per group. Literal lines starting with `@@` receive an extra escape byte. Unrecognized layouts pass through as literals.

## Captured shell displays

Two disjoint sets contained 112 and 819 prior Codex/Claude session files. Before measuring the candidate, we fixed the grouping rule, the eight-byte minimum saving and the qualification criteria in a private plan. These were existing history cohorts previously examined for other features. No complete command-plus-result duplicated a development example in the holdout.

| Cohort (o200k) | Calls | Sessions with a match | Plain command + output | Packed command + output | Net saved | Saved after teaching |
|---|---:|---:|---:|---:|---:|---:|
| Development | 94 | 43 | 77,256 | 70,800 | 6,456 | 5,166 |
| Holdout | 483 | 229 | 457,958 | 431,961 | 25,997 | 19,127 |
| Holdout, Codex | 336 | 154 | 322,159 | 301,864 | 20,295 | 15,675 |
| Holdout, Claude | 147 | 75 | 135,799 | 130,097 | 5,702 | 3,452 |
| Holdout, next decision inspected metadata | 12 | 11 | 10,914 | 10,151 | 763 | 433 |

On cl100k the gross savings were 6,428 and 25,910 tokens. Each changed invocation cost three extra tokens on both tokenizers. In the holdout, 372 calls won and 111 lost exactly those three tokens. On the smaller development set 67 won and 27 lost. The seven development Claude examples saved 117 o200k tokens, three fewer than teaching their four sessions.

The teaching column charges 30 o200k tokens (29 cl100k) once per participating session for the following instruction. Charging all 819 holdout sessions once reduces the total o200k benefit to 1,427 tokens. Repeated instructions, tool schemas, provider token accounting and adoption were outside the replay.

> For long ls output, wrap ls or its final head with g --ls. @@L groups share the exact prefix. g --unpack restores.

The larger set contained 105,002 completed shell calls. A shell-syntax scan found 4,268 containing a long-list command. We required a successful, visibly returned, untruncated result with one unambiguous ordinary long-format directory block. The narrow audit accepted literal single-directory operands, short options drawn from `-lhaA1`, standard GNU timestamps, and simple names. Compound cases needed one identifiable output block; the only accepted pipe consumer was a literal final `head`. The compared commands target a captured, non-TTY display. A child sees a pipe when wrapped. These restrictions apply to the measurement. The native stream accepts arbitrary bytes.

Thirty-eight of the 483 holdout results were standalone, 352 were other compound commands and 93 used a final head. We joined Codex's completed shell output to the model-facing return, or used the matching Claude Bash result. The replay fed each retained listing block into the native binary, checked byte recovery, then replaced just that block in its containing return. Token counts sum the separately tokenized full shell command string and full captured result text. Historical commands were never rerun. Terminal text recording can normalize or omit final newlines. The byte check applies to the retained text.

The separately dispatched action after 12 holdout listings inspected metadata. Six of those calls packed and six cost three additional command tokens each. On 39 other calls, the next action read a listed file or a descendant of a listed directory. Those calls saved 3,323 o200k tokens in aggregate. Adjacency gives no proof a field was unnecessary or a request could have been skipped. For tasks requiring only names and types, ordinary GNU `ls -F` with the same hidden-entry policy has a smaller display. It discards sizes, timestamps, ownership and symlink targets. It is a different operation.

## Recovery and timing

A complete packed stream contains its own source bytes. To see its original layout later, retain the stream or repeat the listing. Repeating just the original listing or its head pipeline at the same location and returning the raw result once for every call would add 29,959 o200k tokens in development or 136,498 in the holdout. After per-participating-session teaching, the savings cover 17.2% or 14.0% of those respective recovery costs. The percentages describe a fraction of token cost; individual calls vary in size. Rerunning `ls` can observe changed filesystem state.

For exact later decoding, this Bash example assumes an existing private destination in `$packed`. Place the parenthesized command at the original listing position, or around its final head. The script preserves the wrapped command's status.

```bash
(g --ls ls -la DIR | tee "$packed"; exit "${PIPESTATUS[0]}")
g --unpack < "$packed"
```

Keeping every listing with that status-preserving Bash form adds 1,242 development or 6,415 holdout command tokens above the packed invocation. Returning every saved listing again with `g --unpack` adds another 29,253 or 133,502 command-plus-output tokens. In the holdout, teaching and saving every listing leave enough savings to pay 9.5% of that full recovery cost. The shorter installed `Decode` spelling reduces the holdout recovery charge to 132,053. Immediate decoding in the original shell would produce the original display and add 1,618 or 8,347 command tokens over plain execution. These counterfactuals exclude tool-call envelopes, private filename setup and filesystem I/O.

The synthetic fixture compares an ordinary 96-file directory plus hidden/symlink entries with a one-file negative control. A 31-run, alternating-order local sample recorded median plain/packed times of 9.67/12.15 ms for the directory and 6.72/8.18 ms for the file. Measured command-plus-output costs were 2,497/1,570 and 29/32 respectively on both tokenizers. This timing includes process startup and the original `ls`. It reflects one host under concurrent load. The file owner, coreutils version, filesystem and host scheduling can affect reproduction. [Aggregate and fixture receipt](results.json)

```sh
make build/cops-context
python -m unittest discover -s tests -p 'test_context*.py'
# fixture.py requires tiktoken and GNU ls
python benchmarks/ls_prefix/fixture.py build/cops-context
```
