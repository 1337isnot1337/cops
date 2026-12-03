# Source-read replay

Four cold python-dotenv release sessions generated 74 shell items. This analysis selected the 18 recorded outputs larger than 2,000 bytes whose shell commands contained `cat`, `sed` or `rg`. They accounted for 177,205 of 205,181 recorded shell-output bytes. The agents had ordinary shell tools during those sessions. The replay substitutes the native reader afterward.

The grouped reader at `40a4019` saved **4,473 of 43,981 command and output tokens (10.17%)**. All four sessions saved tokens. The sums of the four median shell times fell from 104.31 to 92.53 ms with in-place edits and from 115.07 to 101.56 ms with atomic replacements. These are local shell results on a shared host.

| Invocation | Command tokens | Output tokens | Total |
|---|---:|---:|---:|
| Original shell commands | 731 | 43,250 | 43,981 |
| One `cops-read` per operand | 779 | 38,869 | 39,648 |
| One `r` per operand | 715 | 38,869 | 39,584 |
| Grouped `r` | 639 | 38,869 | 39,508 |

Fetching one omitted CLI helper in the third milestone used 7 command tokens and returned 117 tokens (481 bytes). The replay still saved 4,349 tokens after that retrieval. Fetching all 37 handles separately cost 4,911, exceeding the original total by 438. Grouping all recoveries from the same shell result cost 4,871, exceeding it by 398. The break-even refetch probability was 91.1% for individual handles or 91.8% when all references from a result were recovered together. The historical agents never faced that choice.

All selected reads happened before the first recorded edit in their milestone. Replaying the original commands in the corresponding starting trees reproduced the recorded statuses and outputs. Parallel `rg` sometimes changes the order of matches from different files. Timed pairs used a one-thread ripgrep configuration in both arms. Fifteen reproduced the historical byte order. The remaining three contained the same lines in a different order. Expanding every emitted reference reproduced the paired shell bytes exactly in every case.

The replay routed 44 direct `cat`, inclusive `sed` range and single-file `head` operations, preserving 19 adjacent non-read commands. Two multi-file `head` calls printed headings, one `tail` required counting from EOF, and one `cat` piped into a filter required full input. Those four stayed in shell. Only one of the 18 complete commands was a standalone single-file read. Six batches consisted entirely of routable reads. The other 12 combined native reads and ordinary shell. The recorded operands existed and were readable. A grouped reader that stops on error can change the continuation behavior of shell commands separated by a semicolon when an earlier operand fails.

[Per-arm source replay results](results/source-refs-replay.json) report command and returned tokens separately with `o200k_base`. Each command includes its full shell text and its unmodified neighbors. An elapsed value is the median of 15 complete per-arm sequences, with shell and reader order alternating. Timing includes Bash and the processes it launches. The workspace has a fresh reader history in each repetition. Each current output came from the native executable. Every handle was retrieved and checked against the actual shell bytes before calculating recovery costs.

The retained snapshots identify exact file contents. They do not record editor inodes. The replay applies each stage's changed bytes first by writing existing files in place, then in a separate series by atomically replacing changed files. A selected follow-up recovers the CLI helper range in the third milestone of the second plain session. Another calculation charges for retrieving every handle once. When a shared probability of refetch applies to each handle, the break-even fraction is the initial token saving divided by the sum of all individual recovery-command and recovery-output tokens. Additional model requests, schema costs, provider-side truncation and API pricing are outside this command replay.

Matching only at the same line number missed most of the repeated source. Among routed file reads, 18,519 bytes repeated across stages in same-file blocks of at least eight lines and 256 bytes, with four substantive lines. Of those, 14,624 appeared only at shifted offsets. In one case, 37 identical lines of `main.py` moved from line 261 to 311. The first reader required the same inode and line number. It saved 999 output tokens under in-place edits and zero under atomic replacement. Same-path matching recovered those 999 under both write modes. Recognizing unchanged blocks at shifted offsets saved 4,381 output tokens under both.

## Reproduce a public file-range comparison

This example uses two multi-file `sed` commands from the second plain session, on upstream v1.0.1. It applies a controlled one-line edit to the second read. The private stage snapshots contained the agents' own longer edits. The script verifies the literal changed line, the unobserved tail of the CLI source and every recovered byte. It edits the CLI again before retrieving the earlier `unset` implementation as a separate follow-up.

```bash
git clone https://github.com/theskumar/python-dotenv.git /tmp/source-replay-dotenv
make build/cops-read
python -m pip install tiktoken
python benchmarks/source_refs.py /tmp/source-replay-dotenv ./build/cops-read
```

Use `--style long` for one `cops-read` per file, `--style short` for one `r` per file and `--style batch` for one `r` per pair of files. The public replay needs Bash and a Python environment with tiktoken. It uses files from the pinned Git object and leaves the input checkout untouched. [Upstream python-dotenv revision](https://github.com/theskumar/python-dotenv/tree/d6c0b9638349a7dd605d60ee555ff60421c1a594)
