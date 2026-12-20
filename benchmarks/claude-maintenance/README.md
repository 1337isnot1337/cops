# 24 Claude Code sessions on wheel, Packaging and Click

With compact pytest and helper instructions, Claude Code used **14.0% fewer tokens on Click** than stock, or **9.8% fewer excluding cache reads**. It added aliases for renamed commands, kept old scripts working and updated help across five requests.

Across all three projects, this setup saved **165,231 tokens (2.3%)**. The median saving was **9.9%** across six matched pairs. Each of the 24 submissions passed its upstream and independent checks.

| Six sessions per setup | Total tokens | Excluding cache reads | CLI estimate | Tool calls | Seconds |
| --- | ---: | ---: | ---: | ---: | ---: |
| Stock | 7,082,926 | 524,378 | $4.0111 | 255 | 2,096 |
| Compact pytest and helper instructions | 6,917,695 | 509,833 | $3.8952 | 286 | 2,006 |
| Helper instructions and command links | 6,638,666 | 496,229 | $3.7751 | 268 | 1,915 |
| Compact pytest | 8,257,755 | 542,023 | [Five matched prices](#one-unmatched-price) | 286 | 2,290 |

With just the instructions and links, Claude used 6.3% fewer tokens overall, but only two of six pairs improved. In the twelve sessions with links, the command meter recorded zero uses of the numbered commands or `g`.

## Where the difference came from

Both setups below ran the same five requests twice per project. The second round reversed the order. The percentage changes compare the sums of the two rounds.

| Project | Stock | Compact pytest and instructions | Change | Excluding reads | CLI estimate |
| --- | ---: | ---: | ---: | ---: | ---: |
| [Click](../maintenance/click.txt) | 2,592,618 | 2,230,155 | −14.0% | −9.8% | −11.2% |
| [Packaging](../maintenance/packaging.txt) | 2,527,560 | 2,534,789 | +0.3% | +3.6% | +3.4% |
| [wheel](../maintenance/wheel.txt) | 1,962,748 | 2,152,751 | +9.7% | −3.3% | −2.0% |

Four pairs used fewer total tokens. Only two used fewer tokens excluding cache reads and two cost less at CLI list prices. Across all six, tokens excluding reads fell **2.8%**, estimated cost fell **2.9%** and elapsed time fell **4.3%**. Tool calls rose **12.2%**.

Totals rose 4.8% in round one and fell 8.3% in round two. Leaving out one pair at a time gives a range from a 3.0% increase to a 9.2% saving. Leaving out Click altogether gives a 4.4% increase. These workloads cover 120 requests and 28,897,042 tokens, but only three projects.

## What Claude ran

| Setup | Bash requests | Read requests | Permission denials | pytest runs | Compact reports |
| --- | ---: | ---: | ---: | ---: | ---: |
| Stock | 156 | 9 | 48 | 43 | 0 |
| Compact pytest and helper instructions | 131 | 25 | 38 | 49 | 47 |
| Helper instructions and command links | 127 | 22 | 35 | 47 | 0 |
| Compact pytest | 148 | 17 | 44 | 54 | 54 |

An [observer](../pytest_observer.py) counted 193 pytest runs. It recorded 101 completed compact reports in 103 runs with the reporter enabled. With only the reporter, Claude ran pytest 11 more times than stock and used 16.6% more session tokens. Compact output alone didn't keep sessions short.

Tool calls count requests, including rejected ones. For example, [one stock run](replay/click-6-stock.jsonl) requested lowercase `bash`. Claude Code returned an unknown-tool error. That request counts as `other`, separately from Bash and permission denials.

## How we ran it

We ran Claude Code 2.1.353 with `claude-sonnet-5-5` at low effort and [cops at 51457c2](https://github.com/1337isnot1337/cops/tree/51457c25c85d1bb761c17428783060dab3e0d21d). Each session started with a fresh checkout. We kept the same conversation and files for five requests. Time runs from sending each request to receiving its result, summed across requests. It excludes independent grading.

Claude could use Bash, Read, Edit, Write, Grep and Glob. The shell had no network access. All setups shared the same permissions within a project, including specific pytest commands. We disabled automatic memory and hooks. No MCP servers were connected. Permission denials and retries within completed requests count toward the results.

The two setups with links got the [three-line rule](../../prompts/cops-rules.md) plus `Use g for numbered searches and g --paths for file lists.` at the end of the first request. Compact pytest used the opt-in plugin. We ran the four setups in this order, then reversed each row.

| Project | First | Second | Third | Fourth |
| --- | --- | --- | --- | --- |
| wheel | Stock | Compact | Both | Links |
| Packaging | Compact | Both | Links | Stock |
| Click | Both | Links | Stock | Compact |

We [graded](../maintenance/grade.py) the submitted source against the original tests in a clean checkout, then ran checks Claude hadn't seen. Each of the eight submissions per project got the same counts.

| Project and pinned revision | Upstream tests | Independent checks |
| --- | --- | --- |
| [wheel](https://github.com/pypa/wheel/tree/7855525de4093257e7bfb434877265e227356566) | 21 passed in the archive and metadata modules | [12 passed](../maintenance/wheel_check.py) |
| [Packaging](https://github.com/pypa/packaging/tree/d8e3b31b734926ebbcaff654279f6855a73e052f) | 26,921 passed, 6 warnings | [5 passed](../maintenance/packaging_check.py) |
| [Click](https://github.com/pallets/click/tree/fd183b2ced1cb5857784fe7fb22f4982f671f098) | 739 passed, 21 skipped, 1 expected failure | [8 passed](../maintenance/click_check.py) |

## One unmatched price

The fifth request in [Click's first compact-only session](replay/click-4-reporter.jsonl) reported 6,663 output tokens in `usage` and 6,695 in the model increment. The stream also recorded a retry. We couldn't establish why the counts differed. We kept the original request counts for all six pairs. Using the model count adds 32 tokens and leaves the compact-only increase at 16.6%. Dropping that pair gives a 15.8% increase.

The CLI estimated $0.6639221 for that session. COPS leaves its matched cost null. Across the five remaining pairs, compact pytest alone cost an estimated $3.5776 versus $3.4574 for stock, **3.5% more**. All six price pairs for the combined setup matched. These are Claude Code estimates at list prices. Subscription usage and billing can differ.

## Outside the comparison

We paused one wheel session during its second request. A separate stock pilot finished with no pytest runs recorded. We added `tests/*.py` to the allowed pytest targets for every setup and restarted the study with the same prompts. A later stock Packaging session stopped on an authentication error. Its replacement completed all five requests. Charging the interrupted attempt to stock would change the combined setup's savings from 2.3% to 3.5%, or from 2.8% to 5.0% excluding reads.

| Recorded work outside the 24 sessions | Tokens | Excluding reads |
| --- | ---: | ---: |
| Completed request before the pause | 100,062 | 17,367 |
| Four access checks | 173,720 | 19,468 |
| Stock wheel pilot | 781,413 | 76,738 |
| Connection check | 648 | 648 |
| Interrupted Packaging attempt | 84,338 | 12,276 |
| Recorded total | 1,140,181 | 126,497 |

The paused request itself had no final usage record.

## Replay the counts

[Session data](replay/checks.jsonl) includes grades, timings, cache reads and writes, pytest outcomes and tool counts. `cli_estimate_usd` records the CLI estimate. `reported_cost_usd` requires agreement with the usage counters. Excluding reads still counts cache writes, plain input and output.

The 24 replay files retain the request totals and model increments. We grouped tool requests by turn, replaced identifiers and omitted prompts, answers, arguments and file contents. The checks and timings come from the original runs. The replay lets you verify token and price arithmetic without a model account.

Run these from the repository root. The filenames sort by project and then session number, so the two sides line up by project and round.

```sh
d=benchmarks/claude-maintenance/replay
python3 -BS cops.py 556 -dp --usd "$d"/*-stock.jsonl :: "$d"/*-both.jsonl
python3 -BS cops.py 556 -dp --usd "$d"/*-stock.jsonl :: "$d"/*-links.jsonl
python3 -BS cops.py 556 -dp "$d"/*-stock.jsonl :: "$d"/*-reporter.jsonl
python3 -BS cops.py 556 -d "$d"/click-4-reporter.jsonl
```
