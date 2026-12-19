# Eight Claude Code sessions on python-dotenv

We gave Claude the same [five requests](../maintenance/dotenv.txt) twice per setup. With compact pytest and the helper instructions, Claude used **22.0% fewer tokens** than stock. Excluding cache reads, the difference was **3.2%**. Claude Code estimated **6.8% less** at list prices. All four sessions with shortcuts available finished without using one.

| Two sessions per setup | Total tokens | Excluding reads | CLI estimate | Tool calls | Time |
| --- | ---: | ---: | ---: | ---: | ---: |
| Stock | 2,734,342 | 188,736 | $1.4475 | 119 | 455.806 s |
| Compact pytest | 2,594,003 | 181,351 | $1.3919 | 112 | 450.349 s |
| Links and instructions | 2,602,830 | 185,217 | $1.4246 | 126 | 459.299 s |
| Both | 2,131,636 | 182,698 | $1.3494 | 122 | 424.450 s |

**Every submission passed 152 upstream tests and 10 of 11 independent checks.** Request three asked for all errors together, with unknown types taking precedence. [The check](../maintenance/dotenv_check.py#L91-L99) applies that priority within each field. It expects two invalid values, one missing key and one unknown type in the same response. All eight submissions returned only the unknown type. The wording left room for that reading. We kept the original check and scores.

## Why the order matters

We reversed the order in round two. All three setups used fewer tokens and cost less than stock in round one. All three used more tokens and cost more in round two.

The first stock session ran pytest 12 times. In the last stock session, pytest ran once, collected zero tests and exited with status 5. Claude Code denied nine shell calls in that session that included `python -m pytest`. That session used less than a third as many tokens as the first. With only two pairs, we can’t tell how much the setup contributed to the difference.

| Run | Setup | Total tokens | Excluding reads | CLI estimate | Denials | Pytest runs | Compact |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [1](1-stock.jsonl) | Stock | 2,058,553 | 109,940 | $0.8794 | 13 | 12 | 0 |
| [2](2-reporter.jsonl) | Compact pytest | 1,381,575 | 95,740 | $0.7362 | 12 | 5 | 5 |
| [3](3-both.jsonl) | Both | 1,179,918 | 91,556 | $0.6701 | 13 | 6 | 6 |
| [4](4-links.jsonl) | Links and instructions | 1,231,542 | 96,316 | $0.7299 | 8 | 7 | 0 |
| [5](5-links.jsonl) | Links and instructions | 1,371,288 | 88,901 | $0.6947 | 14 | 8 | 0 |
| [6](6-both.jsonl) | Both | 951,718 | 91,142 | $0.6793 | 9 | 5 | 5 |
| [7](7-reporter.jsonl) | Compact pytest | 1,212,428 | 85,611 | $0.6558 | 7 | 7 | 7 |
| [8](8-stock.jsonl) | Stock | 675,789 | 78,796 | $0.5681 | 10 | 1 | 0 |

## Test output on the same code

The 23 pytest runs with the reporter enabled all returned a short summary and a log path. With only the reporter enabled, total session tokens fell 5.1% and Claude Code’s cost estimate fell 3.8%.

To measure just the output, we repeated both grading suites offline on each of the eight final submissions with the reporter enabled. For each run we compared the saved pytest report with the summary from that same run, including its log path. All eight patches gave the same sizes.

| One run per suite | Full report | Compact report | Reduction |
| --- | ---: | ---: | ---: |
| 152 upstream tests passed, 34 warnings | 1,687 bytes | 59 bytes | 96.5% |
| 10 independent checks passed, 1 failed | 1,158 bytes | 317 bytes | 72.6% |

The shorter failure report kept the test name, location and assertion about the three missing errors. The original grade of the first stock submission also had two warnings about `fork()` that didn’t recur in the replay. All 16 replays matched the original exit statuses and failing test names. These byte counts depend on the paths, test output and pytest version.

## How we ran it

Claude Code 2.1.353 used `claude-sonnet-5-5` at low effort on Linux. Each session started with a fresh checkout of [python-dotenv at d6c0b96](https://github.com/theskumar/python-dotenv/tree/d6c0b9638349a7dd605d60ee555ff60421c1a594). We sent [five requests](../maintenance/dotenv.txt) one at a time in the same conversation. They cover type conversions, a schema, error reporting, layered configuration and redaction. Claude could edit the checkout and run its own tests. It never saw the independent checks.

We built [cops at 0cdaa8a](https://github.com/1337isnot1337/cops/tree/0cdaa8a47404e9c0a3f6fc4c6ab531987f6b59a8). Stock had neither feature. The reporter setup added compact pytest without changing a word in the prompts. The links setup added the command links and [three lines of instructions](https://github.com/1337isnot1337/cops/blob/0cdaa8a47404e9c0a3f6fc4c6ab531987f6b59a8/prompts/cops-rules.md) at the end of the first request. The last setup combined the two features.

Every session had the same six tools (Bash, Read, Edit, Write, Grep and Glob), `acceptEdits` permissions and the same shell sandbox. We explicitly allowed `PYTHONPATH=src python -m pytest -q` in all four setups. Claude Code still denied some tool calls. The table counts those separately. A denied call may already be in the tool total. We disabled hooks, memory, MCP servers and pytest plugin discovery. A [pytest observer](../pytest_observer.py) counted test runs in every setup.

[The grader](../maintenance/grade.py) mounted each submission’s source over the original release in a separate offline environment. It ran the upstream suite and the [independent checks](../maintenance/dotenv_check.py) without the reporter. Elapsed time covers the five responses including tools and excludes grading.

## Check the totals

Each numbered file contains usage, cost, turns and tool names for five requests. We replaced identifiers, omitted tool inputs and kept only tool names for permission denials. [The separate counts](checks.jsonl) include elapsed time, shortcut calls, pytest runs, runs returning zero, compact reports and both test scores.

The CLI reports cumulative costs as well as costs since the last result. We added the latter after checking each request’s plain input, cache reads, cache writes and output. Total tokens include all four. Excluding reads keeps the writes. The dollar figures are Claude Code’s list-price estimates. Subscription charges and limits can differ.

Run these commands in Bash from the repository root on current main. The two stock files are paired with each setup in round order.

```bash
d=benchmarks/claude-dotenv
for setup in reporter both links; do
    python3 cops.py 56 -dp --usd "$d"/{1,8}-stock.jsonl :: "$d"/[2-7]-"$setup".jsonl
done
```
