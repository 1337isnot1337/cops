# Ordinary wheel shell reads

The four cold wheel tasks returned 55,517 shell-output tokens. Source-reading batches returned 47,043 (84.7%). Of those, 44,915 tokens matched the bytes of specific source, tests, documentation or configuration fragments. Mixed batches also ran commands such as status and search. The comparison keeps their observed outputs.

| Completed study | Output of source-reading batches | All shell output |
| --- | ---: | ---: |
| Ordinary wheel, four arms | 47,043 | 55,517 |
| Earlier wheel tuple, four arms | 49,201 | 56,070 |
| Earlier cold pytest, four arms | 45,783 | 50,479 |
| Final source-reader package pair | 17,957 | 19,121 |

Whole-call labels describe shell items containing source reads; only verified fragments are attributed to individual files. In the ordinary wheel block, pure source displays returned 8,418 tokens, mixed source displays 38,625, test-containing items 3,517, plain diff/status 703, search-only 134 and other items 4,120. The agents issued zero source-reader calls in the ordinary wheel tasks.

## Repeated bytes

The frozen v0.9.0 `r` reader was applied to verified terminal `cat` and bounded `sed` positions in the original commands. Each arm had an empty protected session. File versions came from the initial project or sealed milestones and had to reproduce the visible byte sequence. Earlier source deliveries in that arm could generate references after a later edit. All references expanded byte-for-byte. The replay follows observed completion order and leaves other shell neighbors in place. Parallel scheduling and information lost before the durable tool event remain uncertain.

| Cohort | Calls / read positions / fragments | Original command + output | With `r`, no recovery | References | Extra if every reference fetched |
| --- | ---: | ---: | ---: | ---: | ---: |
| Ordinary wheel | 26 / 44 / 69 | 917 + 47,043 | 896 + 41,362 | 21 | 5,951 |
| Earlier wheel tuple | 23 / 45 / 71 | 912 + 49,201 | 916 + 44,325 | 16 | 5,078 |

The existing reader saved 5,702 and 4,872 tokens respectively when earlier source remained usable. Retrieving every reference added 249 and 206 tokens over the originals. This sensitivity includes recovery commands and complete returned bytes, batching handles from each original read operation. No provider calls were made. Historical shell items can combine stdout and stderr; the verified source fragments match file bytes exactly.

## First reads and the next decision

All four ordinary agents read the entire 240-line upstream tags test module in the first request of stage three. Two next patched the implementation. The other two read documentation and the new release test first. All later added two or three tests, reused the existing `wheelpath` fixture and preserved all eleven original top-level definitions. The full cases can still inform compatibility decisions.

The four original mixed commands and all their output cost 14,772 tokens. Keeping their other results and projecting just this file produced the following alternatives:

| Information returned | Complete command + output |
| --- | ---: |
| Existing contents of the entire module | 14,772 |
| All top-level definition lines with `111` | 7,261 |
| Top-level definitions and `wheelpath` body in one shell call using `111` and `27` | 7,590 |
| Module preamble, fixture and test signatures with ordinary awk | 7,942 |

These projections omit existing test bodies. The ordinary regex `rg -n '^def '` and existing `111` returned the same 122-token definition list on this pinned flat module. The observed per-arm lookups happened early enough to leave 4, 6, 5 and 5 provider requests in that stage. Those requests averaged 33,418–34,088 provider tokens including cached input. One more lookup round could exceed all of a given arm's potential savings, even if the smaller source were repeated in every remaining request. The name of a fixture may itself require an earlier lookup. The replay establishes neither task completion under a projection nor savings in provider accounting.

Two agents also printed the complete 227-line `WheelFile` implementation before editing the unpack CLI. The code under discussion used read-side metadata, and none of the four arms modified the dependency. The original two batches cost 5,397 tokens. Reading `WheelFile.__init__` via existing `27` reduced the batches to 2,528; a caller-specific ordinary ripgrep search reduced them to 1,927. Another agent read lines 44–105 in the corresponding stage. All original stage-one solutions passed the sealed grader, as did the other two milestones in all four arms. Conditional alternatives discard information about other methods.

## Reproduction

The [receipt](results/wheel-source-reads.json) records individual arm counts, earlier study families and all conditional controls. The checker uses o200k_base, Bash tree-sitter and a native v0.9.0 build with ripgrep support. The public sdist control reproduces the exact original file fragments and alternative projections without private session data.

```sh
make all
python benchmarks/wheel_source_reads.py --sdist wheel-0.45.1.tar.gz
python benchmarks/wheel_source_reads.py --session COMPLETED_ARM --initial INITIAL_FIXTURE
```

The second form additionally requires the original arm's durable event/row and milestone directories. It executes only the reader and fixed source-inspection controls. It verifies retained bytes and does not execute commands from a transcript.
