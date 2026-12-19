# Codex with a saved COPS rule

We ran [the same 30 requests on six release trees](README.md#five-requests-in-the-same-checkout) in 24 new sessions. Each session starts with a fresh checkout. The agent gets one request at a time and keeps its edits for four follow-ups. It chooses how to inspect the code, change it and run tests.

Stock Codex went first in one pair per project and second in the other. Each pair used GPT-6.3 Astra at low reasoning effort in Codex CLI 0.179.0 on Linux. Both agents got the same standard shell tools, filesystem permissions, project files, requests and time limit. We gave the agent with cops the command links, `g`, the pytest reporter and this user rule.

```text
Keep simple built-in reads and edits. Skip cops lookups.
29 -r0 A,B DIR batches definitions. 114 -C0 F:2-6 G:7-9 batches reads.
Use 53 CMD for noisy builds.
Use g for numbered searches and g --paths for file lists.
```

The text took 62 tokens in both o200k_base and cl100k_base, or 76 with the surrounding Codex instructions. A [local check](../check_agent_isolation.py) compared the starting messages and tool definitions. The usage totals include the instructions each time Codex sent them.

In the [earlier 24 sessions](README.md#results), we added the first three lines to the opening request. That launcher also [exposed extra paths](README.md#sandbox-overhead), and the runs used an earlier build. We report the studies separately. The differences between them can't tell us how much any one change contributed.

## Results

The 24 sessions used **13,748,885 tokens** across 120 requests. Each of the 24 submissions passed both the [project tests and independent checks](README.md#check-the-source-and-run-the-tests). We summed the counts for each setup before calculating percentages. Negative changes mean less with cops. The second row subtracts only cache hits.

| 12 sessions per setup | Stock | cops | Change |
| --- | ---: | ---: | ---: |
| Total tokens | 7,010,829 | 6,738,056 | −3.89% |
| Excluding cache hits | 352,245 | 340,035 | −3.47% |
| Plain input | 239,112 | 226,366 | −5.33% |
| Cache hits | 6,658,584 | 6,398,021 | −3.91% |
| Output | 113,133 | 113,669 | +0.47% |
| Completed tool calls | 258 | 253 | −1.94% |
| Completed shell commands | 258 | 249 | −3.49% |
| Usage updates | 374 | 376 | +0.53% |
| Seconds | 4,393.732 | 4,156.020 | −5.41% |
| Passed project tests | 12/12 | 12/12 |  |
| Passed independent checks | 12/12 | 12/12 |  |

The sessions with cops took about four minutes less in total. Times include commands and exclude startup and grading. The sessions ran one at a time on a shared laptop.

Total use fell in **5 of 12 pairs**, and use excluding cache hits fell in **8 of 12**. The first fmt pair saved 284,532 tokens. Across all 12 pairs the reduction came to 272,773.

We recalculated the comparison 12 times, leaving out a different pair each time. The change in total tokens ranged from −6.52% to +0.19%. Excluding cache hits, the range was −5.32% to −1.58%. These ranges describe the influence of individual pairs on this sample.

## By project

In round one, stock Codex went first. Total use fell 9.97% with cops. In round two, cops went first and total use rose 2.04%. Excluding cache hits, use fell 5.46% and 1.53% respectively.

| Project | Total 1 | Total 2 | Both rounds | Excluding hits 1 | Excluding hits 2 | Both excluding hits |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [python-dotenv](dotenv.txt) | +10.00% | +4.09% | +6.84% | −2.66% | −1.70% | −2.17% |
| [Click](click.txt) | +23.23% | +24.20% | +23.74% | +4.20% | +12.20% | +8.32% |
| [Packaging](packaging.txt) | −28.99% | −3.88% | −17.71% | −14.34% | +20.93% | +2.62% |
| [wheel](wheel.txt) | −3.81% | +23.02% | +8.03% | −4.57% | −7.82% | −6.17% |
| [fmt](fmt.txt) | −30.07% | +13.13% | −8.55% | −15.41% | −2.33% | −8.77% |
| [yaml-cpp](yaml.txt) | +3.21% | −18.33% | −8.75% | +2.64% | −17.87% | −8.22% |

The four Python projects together used 2.15% more tokens with cops, or 0.26% more excluding cache hits. The two C++ projects used 8.66% fewer, or 8.49% fewer excluding hits. The tasks and test suites differ by project. The two C++ projects alone tell us little about other C++ codebases.

## Cache prices

Cache hits made up 94.98% of stock tokens and 94.95% with cops. Of the 272,773 tokens saved, 260,563 were cache hits. Plain input fell by 12,746 tokens and output grew by 536.

We priced one output token at five plain input tokens. At a cache read price of 2.5% of plain input, the [weighted total](../workloads.md#cache-read-break-even) fell **1.71%** with cops. Six of 12 pairs cost less. At a 5% read price, it fell **2.03%** and seven pairs cost less. These examples use price ratios. Subscription limits and bills can differ.

Arrows show stock Codex followed by Codex with cops. The last two columns give the change in estimated cost at each read price.

| Project | Total tokens | Excluding cache hits | Completed tool calls | Shortcut calls | 2.5% | 5% |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| python-dotenv | 588,631 → 628,871 | 48,663 → 47,605 | 26 → 29 | 17 | −0.96% | −0.15% |
| Click | 634,992 → 785,739 | 44,857 → 48,591 | 31 → 37 | 35 | +14.51% | +15.68% |
| Packaging | 1,065,690 → 876,920 | 51,730 → 53,087 | 37 → 30 | 15 | +0.44% | −2.36% |
| wheel | 801,524 → 865,904 | 57,029 → 53,512 | 32 → 34 | 9 | −2.45% | −1.16% |
| fmt | 1,885,001 → 1,723,772 | 72,988 → 66,586 | 59 → 59 | 61 | −6.53% | −6.89% |
| yaml-cpp | 2,034,991 → 1,856,850 | 76,978 → 70,654 | 73 → 64 | 33 | −7.05% | −7.36% |

## Tokens by request

Each row covers 12 requests per setup at the same point in a conversation. The third request accounted for the largest drop. The fifth request cost more with cops at both read prices. Each follow-up asked for different work.

| Request | Total tokens | Excluding cache hits | Completed tool calls | Usage updates | Cost at 2.5% |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 | 943,374 → 1,058,566 | 72,493 → 71,633 | 61 → 68 | 86 → 98 | +1.44% |
| 2 | 1,007,006 → 913,247 | 66,051 → 62,944 | 48 → 42 | 68 → 63 | −1.68% |
| 3 | 1,265,966 → 1,025,965 | 61,836 → 53,162 | 49 → 40 | 69 → 58 | −12.39% |
| 4 | 1,591,240 → 1,376,837 | 74,469 → 69,814 | 45 → 42 | 69 → 64 | −5.93% |
| 5 | 2,203,243 → 2,363,441 | 77,396 → 82,482 | 55 → 61 | 82 → 93 | +7.42% |

We checked the 120 request counts against consecutive cumulative totals in the original event logs. The [token reader](../../docs/reference.md#compare-token-usage) and the session audit agreed on 750 changes to cumulative usage. An update can include several tools or none.

## What the agents ran

Every agent with cops used at least one shortcut. The launcher recorded 170 calls across 12 sessions, ranging from three to 43 per session. One shell call can run a script or a loop, so these calls are already part of the tool counts above.

| Command | Calls | Nonzero exits |
| --- | ---: | ---: |
| `g` searches and file lists | 91 | 3 |
| `53` quiet checks | 75 | 5 |
| `114` batched reads | 4 | 0 |

Four of the five nonzero checks reported a failing test, compiler error or linker error. In the other case the agent tried `53 PYTHONPATH=src python -m pytest -q`. The pinned runner treated the assignment as a program name. The agent worked around it. The pytest reporter shortened 39 of the 58 pytest runs with cops.

The trials kept the original build. Since then, [leading assignments](https://github.com/1337isnot1337/cops/pull/66) work in `53`, [quiet pytest checks retain counts](https://github.com/1337isnot1337/cops/pull/68), [simple path alternatives](https://github.com/1337isnot1337/cops/pull/69) share one file walk and [CTest behind env](https://github.com/1337isnot1337/cops/pull/72) reports empty selections. The numbers above include the failed checks and the agents’ follow-up commands.

## Repeat the first dotenv request

Across the two python-dotenv pairs in this study, the [first dotenv request](dotenv.txt) took 63,968 tokens with stock Codex and 97,264 with cops. Subtracting cache hits gives 12,678 and 12,469. The agents made four shell calls with stock Codex and seven with cops. One agent retried the failed assignment. Another ran pytest again after `53` returned only `ok`.

To see how often those extra calls recur, run eight pairs on a newer build. Each run starts a fresh session. The order is stock, cops, cops, stock, repeated four times so each setup goes first in four pairs. Count every attempt, including retries, and compare total tokens, tokens excluding hits, tool calls and pytest runs. Each submission gets all 152 release tests and the [three checks for this request](dotenv_check.py). These runs cover a single task. The model can choose a different sequence of commands on each attempt, so a change in the totals can't tell us how much either fix saved.

Follow the [profile setup and local check](README.md#run-with-the-user-rule) on the revision you want to test. From the repository root, the following Bash loop uses model quota.

```bash
set -eu
umask 077
source_commit=$(git rev-parse HEAD)
cd benchmarks/maintenance
for n in {1..16}; do
    python3 run.py dotenv "$n" --opening --cases "$CASES" --output "$TRIAL/opening" --profile-source "$source_commit"
    python3 grade.py dotenv --cases "$CASES" --private "$TRIAL/opening/dotenv/$n"
done
python3 audit.py "$TRIAL/opening/dotenv/"{1..16} > "$TRIAL/opening.jsonl"
python3 report.py --opening "$TRIAL/opening.jsonl"
```

## Delayed commands

In the first stock Packaging session, two commands that ran Black on multiple files started during request three and reported exit 130 during request five. The [audit](audit.py) matched their thread, turn, item ID and command text and counted them once each under request three. All shell starts had a recorded finish in this study.

We kept that pair. With both sides of it set aside, the other 11 pairs used 6,423,747 tokens in stock Codex and 6,321,161 with cops (−1.60%). Excluding hits, the counts were 325,396 and 317,037 (−2.57%). We also [tested Black separately](README.md#unfinished-commands) in the two sandboxes.

## Reproduce the comparison

To [count pairs from your own event logs](../../docs/reference.md#compare-paired-log-files), keep one file per session. For this study the matching orders are runs 1 and 4 on the left and 2 and 3 on the right for each project. For example, run `56 -p 1/events.jsonl 4/events.jsonl :: 2/events.jsonl 3/events.jsonl` in the directory for one project. The combined replay streams below each count as one file, so use them for totals.

We used [COPS at 46a9750](https://github.com/1337isnot1337/cops/tree/46a9750eaf9b2ffe9b0291f92fd127f7ab5e6ce3) for the agents, including the runner and [trial plan](plan.json). Follow the [profile instructions](README.md#run-with-the-user-rule) at that revision to run the sessions. Use a current checkout for [the audit](audit.py) so it can handle commands that finish in a later request.

To check the [published counts](profile-results.jsonl) without using a model, run these commands from the repository root in Bash.

```bash
cd benchmarks/maintenance
python3 report.py profile-results.jsonl
python3 report.py profile-results.jsonl --project click
python3 report.py profile-results.jsonl --request 5
python3 ../../cops.py 56 -d -w.025,5 \
  <(python3 report.py profile-results.jsonl --replay stock) :: \
  <(python3 report.py profile-results.jsonl --replay cops)
```

The replay reconstructs totals and tool counts from anonymous records. It leaves out commands, replies and account data. The `profile_source` field identifies the build used by both sides of each pair. The report rejects a mix of these records and records from the earlier study.
