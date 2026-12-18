# What a shorter first read buys

These measurements count the command and its visible reply. They exclude model requests, tool wrappers and follow-up reads. For costs through a finished edit, see the [paired coding runs](workloads.md#complete-workflow-comparison).

| Question | Commands compared | o200k_base | cl100k_base |
| --- | --- | ---: | ---: |
| What changed in one definition? | `29 -Gr0` → `29 -Gd` across four edits | 2,284 → 745 | 2,282 → 733 |
| What do the first 160 characters show? | `114 -b` → `114 -bW160` across 42 lines | 4,456 → 2,370 | 4,453 → 2,369 |
| How big is the selected prompt? | `52 --prompt --compact` → `52 --summary` | 2,684 → 38 | 2,668 → 38 |
| How many tokens did each group use? | `jq` → `118 -sg` on both verification ledgers | 53 → 33 | 52 → 32 |
| What’s at each end of the log? | `sed` with known line numbers → `119` | 429 → 404 | 431 → 406 |
| Is the results file valid JSON? | `python3 -m json.tool` with stdout redirected → `53` | 13 → 13 | 13 → 13 |

## When to ask for more

**Changes to a function.** The replay applies the reported hunks to the old lines and checks the new definition. File-wide `git diff -U0` and `51 -U0` also show other changes. They cost 2,552 and 2,512 o200k_base tokens across these four files. On a control with one isolated edit, `29 -Gd` cost 165 tokens and `51 -U0` cost 174. Use the file review to catch unrelated edits.

**Long lines.** The sample covers two long JSONL files, two files with overlapping ends, one interval and a narrow CSV control. Shell prefixes without clipping marks cost 2,363 o200k_base tokens. With the same ellipses they cost 2,396. On the narrow control, adding `-W160` cost two extra tokens and saved nothing. For values beyond the prefix, use a JSON field projection or an unabridged read.

**Prompt size.** The replay selects `task_context` from the indexed `src/cops_brief.py` at `6e15872`. It verifies that the summary reports the exact UTF-8 size of the prompt. The summary identifies what was selected. Read the source too when you need to assess the code.

**Checks.** Printing the formatted JSON cost 293 tokens in each encoding. Both quiet commands cost 13 on success. `53` returns a short failure preview and preserves the complete failure output in a gzip log.

## Reproduce

Use a full checkout on Linux with Python 3.14, Git, Bash, GNU sed, cut and jq. The [replay](command_previews.py) uses tiktoken with both rank files already cached. The measurements above used tiktoken 0.14.0. Command, stdout and stderr are encoded separately. The replay runs the Python CLI and charges the installed numeric spellings.

```sh
python3 benchmarks/command_previews.py
```

The replay checks the pinned file digest, reconstructs both sides of the edit comparison and verifies displayed lines and totals. A regression check requires at least 40% savings against full reads on each of the two fixed samples for definitions and prefixes. The threshold was set after measurement. It does not predict savings on other inputs. `--check` runs just the answer checks without tokenizers.

To reproduce the pooled token count from the [automatic selection](results/attempts-auto.json) and [directory count](results/attempts-count.json) runs, including the retries, run this from `benchmarks/results`.

```sh
118 -sg arm -p attempts -f attempts-count.json attempts-auto.json total_tokens
```

The two sums are 850,412 for COPS and 2,611,353 for shell.
