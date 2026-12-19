# Five requests in the same checkout

Can an agent save tokens when it chooses what to read, edits the files and runs its own tests? [The earlier patch comparison](../workloads.md#complete-workflow-comparison) gave one agent selected source up front. Here both agents start with the repository and a request.

Each session begins with a fresh copy of a release tree and a single request. Codex reads the repository, changes files and runs its own tests. We send four follow-ups in the same conversation and keep the edits. For example, the first python-dotenv request asks for converters and a CLI command. The last one asks for a way to validate a deployment without printing its credentials.

The first python-dotenv request adapts [a reader's description](https://github.com/1337isnot1337/cops/issues/16). We wrote our own cases for it. We didn't have the reader's hidden suite.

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

We plan to run four sessions per project, 120 requests in total. A line containing only `---` separates consecutive requests in the text files. The agent gets no grading feedback. For python-dotenv we corrected one check after the first run because it matched the example value on the test’s own source line. We rescored all four submissions with the correction. For yaml-cpp both setups use the same compiler flag to include `cstdint` because the release needs it on GCC 16.

We count total tokens, tokens excluding cache hits, output tokens, tool calls and elapsed time. We also track shortcut use and whether the pytest reporter shortened output. The [cache price calculation](../workloads.md#cache-read-break-even) shows how to compare different input and output prices.

The sessions are in progress. We’ll report both rounds for every project, including failed checks and increases in token use.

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

## Replay the counts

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
