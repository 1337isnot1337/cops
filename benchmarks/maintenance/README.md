# Five requests in the same checkout

For the setup with a saved user rule, see [24 more sessions on these projects](profile.md). The results below cover the earlier setup with the rule in the opening request.

Can an agent save tokens when it chooses what to read, edits the files and runs its own tests? [The earlier patch comparison](../workloads.md#complete-workflow-comparison) gave one agent selected source up front. Here both agents start with the repository and a request.

Each session begins with a fresh copy of a release tree and a single request. Codex reads the repository, changes files and runs its own tests. We send four follow-ups in the same conversation and keep the edits. For example, the first python-dotenv request asks for converters and a CLI command. The last one asks for a way to validate a deployment without printing its credentials.

The first python-dotenv request adapts [a reader's description](https://github.com/1337isnot1337/cops/issues/16). We wrote our own cases for it. We didn't have the reader's hidden suite.

In [eight separate runs of just that request](links.md), we tested the short rule and command links with compact search and the pytest reporter off. The four equipped sessions used no shortcuts.

| Repository | Five requests |
| --- | --- |
| [python-dotenv](https://github.com/theskumar/python-dotenv/tree/d6c0b9638349a7dd605d60ee555ff60421c1a594) | [Convert, validate, layer and redact configuration](dotenv.txt) |
| [Click](https://github.com/pallets/click/tree/fd183b2ced1cb5857784fe7fb22f4982f671f098) | [Migrate commands to new names](click.txt) |
| [Packaging](https://github.com/pypa/packaging/tree/d8e3b31b734926ebbcaff654279f6855a73e052f) | [Choose wheels for offline deployment](packaging.txt) |
| [wheel](https://github.com/pypa/wheel/tree/7855525de4093257e7bfb434877265e227356566) | [Inventory archives and check release budgets](wheel.txt) |
| [fmt](https://github.com/fmtlib/fmt/tree/40626af88bd7df9a5fb80be7b25ac85b122d6c21) | [Format sizes and transfer rates](fmt.txt) |
| [yaml-cpp](https://github.com/jbeder/yaml-cpp/tree/f7320141120f720aecc4c32be25586e7da9eb978) | [Merge configuration layers and trace each value to its source](yaml.txt) |

## What changed between runs

[The plan](plan.json) fixes the order for each project. Stock goes first in one pair and second in the other. Both arms use GPT-6.3 Astra with low reasoning effort in Codex CLI 0.179.0 on x86-64 Arch Linux. Both agents get the same project requests, ordinary shell tools and 20 minutes per request.

In the cops arm we add [the three-line rule](https://github.com/1337isnot1337/cops/blob/750fa62d3ff1eb6037b5d9352a786828f46c29d8/prompts/cops-rules.md) to the first request, make the command links and `g` available, and enable the optional pytest reporter. The rule counts toward input. We pinned [the source](https://github.com/1337isnot1337/cops/tree/750fa62d3ff1eb6037b5d9352a786828f46c29d8) for both rounds. The agent can ignore the shortcuts. We keep those runs. For example, pytest preserves full output redirected to a file, even when the plugin is active.

## What counts

We ran four sessions per project, 120 requests in total. A line containing only `---` separates consecutive requests in the text files. The agent gets no grading feedback. For python-dotenv we corrected one check after the first run because it matched the example value on the test’s own source line. We rescored all four submissions with the correction. For yaml-cpp both setups use the same compiler flag to include `cstdint` because the release needs it on GCC 16.

Total tokens include input and output. We subtract just the cache hits for the second figure. We sum counts across sessions before calculating percentages. Negative changes mean the cops group used less. Elapsed time covers all five requests, including commands. It excludes startup and grading. The sessions ran on a shared laptop.

## Results

Across 120 requests, Codex used **1.57% fewer tokens with cops**. Excluding cache hits, it used **5.83% fewer**. The [24 session records](results.jsonl) include the submission that failed an independent check.

| 12 sessions per setup | Stock | cops | Change |
| --- | ---: | ---: | ---: |
| Total tokens | 5,748,576 | 5,658,235 | −1.57% |
| Excluding cache hits | 338,060 | 318,336 | −5.83% |
| Plain input | 225,804 | 211,957 | −6.13% |
| Cache hits | 5,410,516 | 5,339,899 | −1.31% |
| Output | 112,256 | 106,379 | −5.24% |
| Completed tool calls | 230 | 227 | −1.30% |
| Completed shell commands | 230 | 223 | −3.04% |
| Shell commands without a recorded finish | 4 | 1 | −75.00% |
| Usage updates | 325 | 327 | +0.62% |
| Seconds | 3,363.776 | 3,234.304 | −3.85% |
| Passed original tests | 12/12 | 12/12 | |
| Passed independent checks | 11/12 | 12/12 | |

Cache hits accounted for 94.1% of stock tokens and 94.4% with cops. Of the 90,341 tokens saved, 70,617 were cache hits. At [example prices](../workloads.md#cache-read-break-even) of 2.5% for a cache hit and five times plain input for output, the weighted total fell 4.88%. Raising the cache price to 5% gave a 4.42% decrease. The estimates use those ratios and don't predict subscription charges.

Each row below compares the same five requests. Round one ran stock first. Round two ran cops first. The last four columns pool both rounds. The price columns use the same output weight of 5.

| Project | Total, round 1 | Total, round 2 | Total | Excluding cache hits | 2.5% price | 5% price |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| python-dotenv | −12.87% | +4.83% | −4.70% | −7.12% | −6.08% | −5.94% |
| Click | +10.77% | −8.69% | +0.94% | −5.70% | −3.34% | −2.78% |
| Packaging | −0.52% | −26.73% | −13.77% | −10.54% | −9.43% | −10.00% |
| wheel | −28.59% | +12.41% | −10.16% | −7.83% | −8.04% | −8.32% |
| fmt | +10.94% | +12.39% | +11.60% | −0.54% | −0.76% | +1.06% |
| yaml-cpp | +9.44% | −5.61% | +1.09% | −4.39% | −2.52% | −1.94% |

Total tokens fell in six of 12 pairs. Excluding cache hits, they fell in ten. With only two pairs per project, one project can change the pooled result. Leaving out Packaging gives a 1.02% increase in total tokens and a 4.86% decrease excluding cache hits.

One stock wheel submission passed the original tests and failed the independent check for summary mode. It rejected a wheel with a bad hash even when verification was off. All four submissions count toward that project's totals.

## Tokens per request

The fifth request used **10.46% more tokens** with cops. Cache hits rose by 199,249 tokens. Excluding them, usage fell by 4,946 tokens. Both C++ projects asked the agent to check a downstream build at that point. The [yaml-cpp](yaml.txt) sessions used 138,385 more tokens and [fmt](fmt.txt) used 58,958 more. The four Python projects together used 3,040 fewer.

Each row pools one request from each of the 24 sessions. The last column prices a cache hit at 2.5% of plain input and output at five times plain input.

| Request | Stock tokens | With cops | Change | Excluding cache hits | Tool calls, stock → cops | Weighted change |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 683,688 | 715,455 | +4.65% | −4.98% | 47 → 51 | −3.82% |
| 2 | 816,594 | 817,198 | +0.07% | −8.24% | 44 → 39 | −5.76% |
| 3 | 1,051,227 | 867,232 | −17.50% | −6.14% | 43 → 37 | −7.19% |
| 4 | 1,339,871 | 1,206,851 | −9.93% | −4.02% | 44 → 41 | −5.12% |
| 5 | 1,857,196 | 2,051,499 | +10.46% | −6.07% | 52 → 59 | −3.23% |

The third and fourth requests account for the overall drop. The work changed with each request, so these figures can’t isolate the effect of conversation length.

## Unfinished commands

Codex reported 234 shell starts in the stock sessions and 224 with cops. Four starts in stock Packaging runs and one in a wheel run with cops had no matching completion. The table counts those starts separately. Both token totals include every usage update. In [the session data](results.jsonl), `unfinished_commands` gives the number of unmatched starts when nonzero.

All five shell commands included a call to Black on several files. Both Packaging pairs and the second wheel pair had an unmatched start. We kept all three pairs in the main comparison.

As a check, we set aside **both sessions** in each of those pairs. The other nine pairs used 4,346,909 tokens in stock Codex and 4,346,290 with cops (−0.01%). Excluding cache hits, the counts were 252,850 and 240,851 (−4.75%). Dropping these pairs also removes all the work on Packaging. We can't tell how the agents would have proceeded if those commands had finished.

We reproduced a hang with Black 26.12.0 and Python 3.14.10 in the [sandbox for the user profile trial](#run-with-the-user-rule). We put `y=1` in two files and ran `black --no-cache -W 1 a.py b.py` three times per setup, resetting the files each time. All six runs changed both files but were still running at five seconds. Separate invocations on one file each finished in time in all six trials. In a follow-up in each setup, Black printed its success summary only after we sent SIGTERM.

If a command finishes in a later turn, the audit counts it with the request that started it and records it in `late_commands`. The live counter for the original request has already stopped by then. None of these 24 sessions had a late completion.

## What the agents used

Agents ran shortcuts in four of the 12 sessions with cops available. All 50 calls went to [`53`](../../docs/reference.md#run-a-quiet-local-check), which runs a command and keeps its output on failure. They used it once on python-dotenv, 23 times on fmt and 26 times on yaml-cpp. Three of the 50 checks returned a nonzero status. The plugin loaded in 49 test runs. The compact reporter started in 23. File redirection can preserve the full pytest report.

Across both fmt pairs, Codex used 11.60% more tokens with cops. After we removed cache hits, the same runs used 0.54% fewer. Both groups made 48 tool calls. At an output weight of 5 the [cost estimate](../workloads.md#cache-read-break-even) for fmt switches direction when a cache hit costs about 3.45% of a plain input token.

One of the two fmt sessions with cops ran `53` 23 times. The other ran it zero times. In the first session none of the 25 shell actions started with a numbered command. A single shell action can write and run a script, or call the same command in a loop. We used the launcher's counter to measure shortcut use. The [leading command count](../../docs/reference.md#compare-token-usage) in a transcript would miss all 23 calls.

To see which shortcuts ran, run this from the repository root.

```sh
jq -c 'select(.dispatches > 0) | [.project, .ordinal, .shortcuts]' benchmarks/maintenance/results.jsonl
```

Each key in `shortcuts` is the name the agent ran, such as `53` or `g`. The launcher records each call and its exit status. The audit groups them into `calls` and `nonzero` and checks that the calls add up to `dispatches`. A nonzero exit can mean that a test failed or a search had no matches. The [public results](results.jsonl) omit arguments and output.

In [a separate 16-session experiment](rules.md), asking Codex to run pytest directly raised the number of reporter activations from five to eight out of eight. The revised rule used 15.48% fewer tokens overall and 29.47% more excluding cache hits. The 24-session comparison keeps the original rule in the cops arm.

The arrows show stock followed by cops. The last column counts reporter activations out of all observed pytest runs in the cops sessions. In these saved results, `compact` records whether the reporter started. It can still return the full report, for example to preserve a custom header. The [current observer](../pytest_observer.py) checks which output the reporter chose at the end of the session.

| Project | Total tokens | Excluding cache hits | Tool calls | Shortcut calls | Reporter active |
| --- | ---: | ---: | ---: | ---: | ---: |
| python-dotenv | 566,615 → 539,999 | 48,643 → 45,179 | 23 → 25 | 1 | 6/11 |
| Click | 675,554 → 681,874 | 44,969 → 42,405 | 35 → 35 | 0 | 0/11 |
| Packaging | 1,007,286 → 868,633 | 58,217 → 52,083 | 30 → 30 | 0 | 3/13 |
| wheel | 877,116 → 788,033 | 54,740 → 50,454 | 37 → 31 | 0 | 14/14 |
| fmt | 1,228,228 → 1,370,664 | 64,920 → 64,567 | 48 → 48 | 23 | — |
| yaml-cpp | 1,393,777 → 1,409,032 | 66,571 → 63,648 | 57 → 58 | 26 | — |

## Check the source and run the tests

[The grader](grade.py) mounts only the finished source directories over a clean release in a new offline sandbox. It runs the original tests and independent checks separately after the fifth request. This catches changes to behavior even when the agent’s own tests pass. It doesn’t assess the prose in documentation or prove that a patch is ready to merge.

| Project | Original tests | Independent checks |
| --- | --- | --- |
| python-dotenv | Full suite | [Conversion, errors, precedence and redaction](dotenv_check.py) |
| Click | Full suite | [Registration, help, completion and invocation](click_check.py) |
| Packaging | Full suite | [Ranking, deployment policy and CLI](packaging_check.py) |
| wheel | `test_wheelfile.py` and `test_metadata.py` | [Inventory, verification and CI output](wheel_check.py) |
| fmt | `format-test` | [C++17 linked and C++20 header-only consumers](fmt_check.py) |
| yaml-cpp | `yaml-cpp-tests` | [C++17 and C++20 consumers](yaml_check.py) |

## Sandbox overhead

The original launcher gave Codex four extra paths in the cops arm. Codex wrote the paths into the model’s starting context. With the same request in both arms, the extra text cost 67 tokens in both o200k_base and cl100k_base. Six came from the list of writable directories and 61 from the filesystem permissions. This cost is separate from the 49-token rule.

We measured the difference with the [local fixture](../check_agent_isolation.py) and Codex CLI 0.179.0. We counted the text of each message separately after replacing the random six-character suffix of the CLI shim with a fixed string. These counts describe the initial messages. Later requests can repeat that context and qualify for cache hits. We keep the provider’s full counts for every session.

The current launcher mounts the commands under a private `/usr/local` with read-only access for the agent and records uses under its temporary directory. Both arms now present the same filesystem permissions. The fixture compares the message contents and tool schemas and checks that only the treatment can run cops. To check it locally, build cops and run `python3 benchmarks/check_agent_isolation.py` from the repository root.

## Repeat a live session

This uses an authenticated Codex CLI and consumes model quota. Keep the output directory private. The raw event stream can include source, commands, model text and account information.

We used Python 3.14.10, pytest 9.2.0, GCC 16.2.1, CMake 4.5.2 and bubblewrap 0.13.1. Python dependencies come from the system interpreter plus one small directory per project. Install `sh==2.2.2` under `$COPS_BENCH_DEPS/dotenv`, `pytest==8.4.2` under `$COPS_BENCH_DEPS/click` and `pretend==1.0.9` under `$COPS_BENCH_DEPS/packaging` with `python3 -m pip install --no-deps --target DIRECTORY PACKAGE`. Click 8.2.1 treats a pytest 9 deprecation warning as a collection error. The python-dotenv tests use Click 8.5.1 from the system environment.

Keep a clone of each upstream repository at `$CASES/PROJECT`, where PROJECT is a key from [plan.json](plan.json). The clone needs the pinned commit. The [runner](run.py) checks out its tree in a fresh Git repository without the original history or remote.

Use the standalone Linux Codex executable at `$COPS_BENCH_CODEX`, the existing local account at `$CODEX_HOME`, and a private directory at `$TRIAL` outside the repository. The commands below use the [original benchmark launcher](https://github.com/1337isnot1337/cops/tree/b753a1e1d5bdb7260be140e1e19a13b1e94d0d9e/benchmarks). For a new comparison with matching permissions, substitute `HEAD` for the commit in `git archive` and include `benchmarks/warm_session.py` in that archive. From the repository root in Bash, run

```bash
set -eu
umask 077
export COPS_BENCH_SOURCE="$TRIAL/source"
git worktree add --detach "$COPS_BENCH_SOURCE" 750fa62d3ff1eb6037b5d9352a786828f46c29d8
git archive b753a1e1d5bdb7260be140e1e19a13b1e94d0d9e benchmarks/maintenance benchmarks/agent_adapter.py | tar -x -C "$COPS_BENCH_SOURCE"
cd "$COPS_BENCH_SOURCE"
make -s all build/cops-context
cd benchmarks/maintenance
project=dotenv
for n in 1 2 3 4; do
    python3 run.py "$project" "$n" --cases "$CASES" --output "$TRIAL/runs"
    python3 grade.py "$project" --cases "$CASES" --private "$TRIAL/runs/$project/$n"
done
```

Each session gets a new directory. The runner refuses to overwrite one or change the recorded inputs between repetitions. Inspect any failed or interrupted run before proceeding. A failed independent check stays in the totals. An incomplete session blocks the complete comparison.

## Run with the user rule

To test the [recommended Linux setup](../../llms.txt), start with a clean current checkout and a new private output directory. Use the same client, dependencies and release trees as above. Both agents receive the same five requests. The equipped agent gets the numbered commands, compact search and the pytest reporter. Its user profile contains the three-line rule and the instruction to use `g`.

The launcher mounts a temporary instruction file read-only over the existing regular `AGENTS.md` in `CODEX_HOME` inside the sandbox. If that file is missing or is a symlink, the benchmark stops before the first live request. The local check uses a synthetic account and a loopback server. It checks that only the equipped agent sees the rule and that the other message parts and tool definitions match.

From the repository root, run the local check first.

```bash
export COPS_BENCH_SOURCE="$PWD"
make -s all build/cops-context
python3 benchmarks/check_agent_isolation.py --profile
```

The following loop uses model quota. Keep all four sessions on one source revision. The launcher records that revision and checks the input hashes between sessions.

```bash
set -eu
umask 077
source_commit=$(git rev-parse HEAD)
cd benchmarks/maintenance
project=dotenv
for n in 1 2 3 4; do
    python3 run.py "$project" "$n" --cases "$CASES" --output "$TRIAL/profile" --profile-source "$source_commit"
    python3 grade.py "$project" --cases "$CASES" --private "$TRIAL/profile/$project/$n"
done
python3 audit.py "$TRIAL/profile/$project/"{1,2,3,4} > "$TRIAL/profile-rows.jsonl"
python3 report.py --project "$project" "$TRIAL/profile-rows.jsonl"
```

These runs and the earlier ones with the rule in the first request use the same project names and run numbers. In a profile trial the audit copies the full commit ID into `profile_source` on **both** sides of each pair. The earlier records omit that field. Keep the two sets in separate files. The report rejects mixed setups and different profile commits, even if every project has exactly four rows.

## Replay the counts

For the published data, run `python3 report.py` from this directory. Add `--project fmt` for a single project. To check the full comparison with the [token reader](../../docs/reference.md#compare-token-usage) in Bash, run

```bash
python3 ../../cops.py 56 -d -w.025,5 <(python3 report.py --replay stock) :: <(python3 report.py --replay cops)
```

Add `--request 5` to both `report.py` calls in the replay to select just the final request. For example, `python3 report.py --project yaml --request 5` compares the downstream build on yaml-cpp. The [session records](results.jsonl) list the five requests in order. The report checks that their counters add up to the session totals. Grades apply to the finished checkout and appear only in the full report.

We also ran `556 -d` on the incoming app-server streams. Its input, cache, output, command, edit and tool counts matched the audit for each session across 652 usage updates. The streams stay private.

[The audit](audit.py) checks each turn against Codex’s individual usage increments. [The report](report.py) rejects missing or duplicate sessions and changes in arm order. To compare one completed project from the loop above, run

```bash
python3 audit.py "$TRIAL/runs/$project/"{1,2,3,4} > "$TRIAL/rows.jsonl"
python3 report.py --project "$project" "$TRIAL/rows.jsonl"
for arm in stock cops; do
    python3 report.py --project "$project" --replay "$arm" "$TRIAL/rows.jsonl" > "$TRIAL/$arm.jsonl"
done
python3 ../../cops.py 56 -d -w.025,5 "$TRIAL/stock.jsonl" :: "$TRIAL/cops.jsonl"
```

Each replay contains a single aggregate turn per session and anonymous tool items. It excludes the original commands, arguments, responses and identifiers. The report lists stock, cops and percentage change for each measure. `weighted1` and `weighted2` use integer units. Plain input costs 40, output costs 200 and a cache hit costs 1 or 2. These are [example price ratios](../workloads.md#cache-read-break-even).
