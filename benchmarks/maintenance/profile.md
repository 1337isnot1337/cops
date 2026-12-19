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

Four of the five nonzero checks reported a failing test, compiler error or linker error. In the other case the agent tried `53 PYTHONPATH=src python -m pytest -q`. The pinned runner treated the assignment as a program name. The agent worked around it. The compact reporter started in 39 of the 58 pytest runs with cops. The [observer used for these runs](README.md#what-the-agents-used) counted activations. It could count a run even if the reporter later kept the full output.

The trials kept the original build. Since then, [leading assignments](https://github.com/1337isnot1337/cops/pull/66) work in `53`, [quiet pytest checks retain counts](https://github.com/1337isnot1337/cops/pull/68), [simple path alternatives](https://github.com/1337isnot1337/cops/pull/69) share one file walk and [CTest behind env](https://github.com/1337isnot1337/cops/pull/72) reports empty selections. The numbers above include the failed checks and the agents’ follow-up commands.

## Repeat the first dotenv request

Across the two python-dotenv pairs in this study, the [first dotenv request](dotenv.txt) took 63,968 tokens with stock Codex and 97,264 with cops. Subtracting cache hits gives 12,678 and 12,469. The agents made four shell calls with stock Codex and seven with cops. One agent retried the failed assignment. Another ran pytest again after `53` returned only `ok`.

We repeated just that request in **16 fresh sessions** using [the build and plan in 0cdaa8a](https://github.com/1337isnot1337/cops/tree/0cdaa8a47404e9c0a3f6fc4c6ab531987f6b59a8). We kept the model, effort, client, release tree and four-line profile rule from the six-project comparison. The order was stock, cops, cops, stock, repeated four times. Each setup went first in four pairs.

**All eight pairs used more total tokens with cops.** Every solution passed all 152 release tests and [the three checks for this request](dotenv_check.py). We adapted the task from [issue #16](https://github.com/1337isnot1337/cops/issues/16). We didn't have the reader's 51 hidden tests.

| Eight sessions per setup | Stock | cops | Change |
| --- | ---: | ---: | ---: |
| Total tokens | 253,477 | 389,181 | +53.54% |
| Excluding cache hits | 49,025 | 64,390 | +31.34% |
| Cache hits | 204,452 | 324,791 | +58.86% |
| Plain input | 37,342 | 52,206 | +39.81% |
| Output | 11,683 | 12,184 | +4.29% |
| Shell calls | 16 | 28 | +75.00% |
| Seconds in the request | 303.5 | 339.4 | +11.80% |

Every agent ran pytest once. Five agents used `53` and saw the test count. One used the leading assignment that failed in the earlier study. Two agents used `g`. The compact reporter started in six of the eight pytest runs with cops.

Stock Codex made two shell calls in every session. With cops, one session took two calls, two took three and five took four. Six of the eight agents with cops ran a separate shell command that included Git after running pytest. Stock Codex made no calls after the one that ran pytest. We counted Git checks inside a longer shell command as part of that call.

### Where the difference came from

The first model call in each session happened before the agent saw any tool output. Across the eight sessions, the first calls with cops took 600 more input tokens. They also had 14,464 fewer cache hits. Two sessions with cops started with zero hits. We don't know why those prompts missed the cache.

| Tokens excluding cache hits | Stock | cops |
| --- | ---: | ---: |
| First model call | 6,504 | 21,575 |
| All later calls | 42,521 | 42,815 |

The first calls account for 15,071 of the 15,365 extra tokens excluding hits. Across the five pairs with the same starting hit count, cops used 57.56% more tokens in total and 2.11% more excluding hits. That subset still includes every call in those sessions.

Across all eight pairs the [weighted totals](#cache-prices) rose 20.20% at a 2.5% cache read price and 22.07% at 5%. Output had a weight of five in both calculations. Each pair cost more at both weights.

| Pair, stock → cops | Total tokens | Excluding cache hits | Cache hits on first call | Shell calls |
| --- | ---: | ---: | ---: | ---: |
| 1 | 31,747 → 53,218 | 6,147 → 13,277 | 7,296 → 0 | 2 → 4 |
| 2 | 31,725 → 54,446 | 6,131 → 6,483 | 7,296 → 7,296 | 2 → 4 |
| 3 | 31,499 → 43,298 | 5,954 → 5,903 | 7,296 → 7,296 | 2 → 3 |
| 4 | 31,689 → 43,509 | 6,140 → 6,058 | 7,296 → 7,296 | 2 → 3 |
| 5 | 31,858 → 55,565 | 6,260 → 6,549 | 7,296 → 7,296 | 2 → 4 |
| 6 | 31,373 → 31,823 | 5,965 → 13,306 | 7,296 → 0 | 2 → 2 |
| 7 | 31,890 → 53,164 | 6,245 → 6,385 | 7,296 → 7,296 | 2 → 4 |
| 8 | 31,696 → 54,158 | 6,183 → 6,429 | 7,168 → 7,296 | 2 → 4 |

### Check the 16 sessions

We checked the [published counts](opening-results.jsonl) against 60 usage updates in 16 distinct event logs. The fields `first_input`, `first_cached` and `first_output` cover the first model call. The session totals already include that call.

From the repository root in Bash, replay the counts without a model.

```bash
cd benchmarks/maintenance
python3 report.py --opening opening-results.jsonl
python3 ../../cops.py 56 -d -w.025,5 \
  <(python3 report.py --opening opening-results.jsonl --replay stock) :: \
  <(python3 report.py --opening opening-results.jsonl --replay cops)
```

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

## Compare two saved rules

In the [eight dotenv pairs](#repeat-the-first-dotenv-request), six agents with cops ran a separate Git check after pytest. Would asking the agent to combine checks save a round trip?

Both setups have the command links, `g` and compact pytest. The only change is the first sentence of the saved rule. The usual version starts with “Keep simple built-in reads and edits.” The other starts with “Batch related checks in one shell call.” Both rules in this study took 62 tokens with o200k_base and cl100k_base.

Use the [same five requests per project](README.md) and the same model, effort and tests. On each project, run the usual rule, the batching rule twice, then the usual rule again. Compare sessions 1 to 2 and 4 to 3. Each pair covers all five requests, including any retries.

For a full comparison, report the 12 pairs together and the 10 pairs outside python-dotenv separately. The dotenv runs suggested the wording. Check whether one project accounts for the difference. Count both test scores, tool calls, elapsed time, output, total tokens and tokens excluding cache hits. Include the first model call in the totals and show how many cache hits it got. Check both [cache prices](#cache-prices).

### Batching results

**We kept the usual opening sentence.** In [24 new sessions](batching-results.jsonl), asking Codex to batch checks cut tool calls by 3.72% but increased tokens excluding cache hits by 6.25%. Batching used fewer tokens in six of 12 pairs. Excluding cache hits, it used fewer in two.

| Across 120 requests | Usual | Batch | Change |
| --- | ---: | ---: | ---: |
| Total tokens | 6,048,853 | 6,116,035 | +1.11% |
| Cache hits | 5,721,863 | 5,768,623 | +0.82% |
| Plain input | 220,017 | 233,816 | +6.27% |
| Output | 106,973 | 113,596 | +6.19% |
| Tokens excluding cache hits | 326,990 | 347,412 | +6.25% |
| Completed tool calls | 242 | 233 | −3.72% |
| Shortcut calls | 173 | 259 | +49.71% |
| Time | 3,690.3 s | 3,739.0 s | +1.32% |

Both rules passed all 12 upstream suites and 11 of 12 independent suites. The two misses came from different pairs on wheel. In each case [asking for a summary without verification](wheel_check.py#L73-L87) raised an error on a bad hash. The check expected five files and an error only when verification was requested.

A single shell call can run many commands. On Click, Codex made one fewer tool call with batching but ran 32 more shortcuts, including 13 batched reads. Both rounds passed. Even with fewer calls, tokens excluding cache hits went up 14.21%.

Round 1 and Round 2 show the change in total tokens in each pair. Arrows go from the usual rule to batching.

| Project | Round 1 | Round 2 | Both rounds | Excluding hits | Tool calls | Shortcuts |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| python-dotenv | −8.37% | +7.03% | −1.22% | −0.76% | 26 → 26 | 13 → 25 |
| Click | +7.56% | +6.27% | +6.89% | +14.21% | 36 → 35 | 24 → 56 |
| Packaging | +23.08% | +99.86% | +61.02% | +23.11% | 27 → 31 | 20 → 26 |
| wheel | +4.39% | −12.81% | −4.59% | +4.96% | 35 → 33 | 20 → 29 |
| fmt | −2.44% | −13.01% | −7.53% | +3.13% | 57 → 49 | 59 → 76 |
| yaml-cpp | −8.63% | −10.14% | −9.52% | −1.36% | 61 → 59 | 37 → 47 |

Outside python-dotenv, the ten pairs used 1.35% more tokens with batching and 7.39% more excluding hits. At the two [cache read prices](#cache-prices), weighted usage rose 6.31% and 5.55% on those ten pairs. Across all 12 pairs it rose 5.35% and 4.73%. Four pairs cost less at each price.

#### How much one pair changed the result

The second Packaging pair accounted for 290,905 extra tokens, including 282,657 cache hits. The batching session ran pytest 13 times against seven. In request four, two commands that included Black had no recorded exit status. Both sessions completed all five requests and passed both suites. The totals include both.

Removing just that pair changes total use from a 1.11% increase to a 3.89% decrease. Excluding hits, batching still used 3.99% more. Even dropping the entire Packaging project leaves a 3.34% increase excluding hits. Leaving out any one of the six projects gives an increase of 3.34% to 8.55% on that measure.

The first model call in each session accounted for 83,968 cache hits across the usual runs and 87,424 across the batching runs. Removing those calls raises the difference excluding hits to 7.60% (313,384 → 337,204). Across the five requests, the last had the largest increase excluding hits (16.32%). These runs shared a machine with other work, especially during the final yaml-cpp pair. Treat the elapsed times as observations from this run.

#### Check the counts

```bash
cd benchmarks/maintenance
python3 report.py --batching batching-results.jsonl
python3 report.py --batching --request 5 batching-results.jsonl
```

#### Run new sessions

We used Codex CLI 0.179.0, GPT-6.3 Astra at low effort and [this build](https://github.com/1337isnot1337/cops/tree/0cdaa8a47404e9c0a3f6fc4c6ab531987f6b59a8). A local wrapper set the order and substituted the two rules in the saved profile. The [published runner](https://github.com/1337isnot1337/cops/pull/81) now does both with `--batching`. The trials used `114 -C0` throughout. The [current short rule](../command-previews.md#reading-up-to-the-end-of-a-file) uses `114 -u`.

Follow the [profile setup](README.md#run-with-the-user-rule) on the revision you want to test. From the repository root, this Bash loop uses model quota for 24 sessions.

```bash
set -eu
umask 077
source_commit=$(git rev-parse HEAD)
cd benchmarks/maintenance
for project in dotenv click packaging wheel fmt yaml; do
    for n in 1 2 3 4; do
        python3 run.py "$project" "$n" --batching --profile-source "$source_commit" \
            --cases "$CASES" --output "$TRIAL/batching"
        python3 grade.py "$project" --cases "$CASES" --private "$TRIAL/batching/$project/$n"
    done
done
python3 audit.py "$TRIAL/batching/"{dotenv,click,packaging,wheel,fmt,yaml}/{1,2,3,4} > "$TRIAL/batching.jsonl"
python3 report.py --batching "$TRIAL/batching.jsonl"
python3 ../../cops.py 56 -d -w.025,5 \
  <(python3 report.py --batching "$TRIAL/batching.jsonl" --replay usual) :: \
  <(python3 report.py --batching "$TRIAL/batching.jsonl" --replay batch)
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
