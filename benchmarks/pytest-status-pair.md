# Pytest child stderr in status comparisons

A subprocess test often compares `(result.returncode, result.stderr)` with `(expected_code, "")`. Pytest can abbreviate the stderr inside that tuple even when it contains a complete child traceback. The compact reporter now identifies the child exception and its final source location. It requires an exact two-element tuple on both sides, plain integer statuses, matching exact string or bytes channel types, and an empty comparison channel. Existing full-log recovery still exposes pytest's original report.

Two recorded maintenance sessions used this assertion shape. After a compact report omitted the child diagnosis, one agent ran the child command with a fresh manifest. The shell command cost 56 tokens and its output cost 612. Another agent constructed a temporary input and called the command implementation directly, spending 92 command tokens and receiving 24 tokens of Click usage text. These are observed `o200k_base` costs for the logged command and its result. Neither run used the new reporter.

## Matched local replay

Two completed python-dotenv release snapshots reproduced the original shadowing of the built-in `list` and `set` by Click commands. Each comparison used the same affected checkout and targeted pytest invocation. A separate Click 8.2.1 subprocess exercised `wrap_text` with an invalid width. The baseline contained the five-failure selection change at `3872e38`.

| Checkout and fault | Before tokens | After tokens | Before median ms | After median ms |
| --- | ---: | ---: | ---: | ---: |
| First release, manifest type check | 390 | 282 | 597 | 601 |
| First release, set constructor | 283 | 165 | 652 | 654 |
| Second release, manifest type check | 305 | 74 | 1,661 | 1,675 |
| Second release, set constructor | 310 | 62 | 2,096 | 2,031 |
| Click, invalid wrapping width | 61 | 51 | 371 | 364 |

The five reports fell from **1,349 to 634 tokens**, a reduction of 715 tokens (53.0%). Identical diagnoses also allowed the existing selector to group failures. All five comparisons preserved the exit status, counts and recovered full pytest log after normalizing temporary paths, memory addresses and elapsed time. Token counts omit the randomized log locator. Times are medians of three interleaved launches per condition after a warm-up, on one CPU. The release snapshots reflect completed submissions with the faults restored.

In the eight retained dotenv outputs that already included a child diagnosis, the deepest frame belonged to project code in every case. The real Click reproducer ends in Python's `textwrap._wrap_chunks` and identifies the invalid width. It includes an earlier project frame in `src/click/formatting.py`. The retained runs provide no observed follow-up saving from adding that location to the compact report.

## Reproduce the portable controls

Use the prepared python-dotenv repair fixture and an extracted Click 8.2.1 source distribution. The driver copies their source into temporary workspaces and adds one subprocess assertion per package. Supply two reporter checkouts and a Python executable with pytest and Click. The driver requires `tiktoken`. [Dotenv fixture setup](child-trace-repair/README.md) · [Click 8.2.1 source pin](agent_click_task.py)

```sh
python benchmarks/pytest_status_pair.py --before /path/to/3872e38 --after src \
    --dotenv /path/to/prepared-dotenv --click /path/to/click-8.2.1 \
    --python /path/to/python-with-pytest
```

The portable controls produced 54→54 tokens for the single dotenv failure and 57→47 for Click. Both exposed the underlying exception and retained identical recovery text apart from duration. The multi-failure replay above also captures the effect of grouping repeated diagnoses.
