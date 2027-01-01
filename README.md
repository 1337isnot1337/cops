<p align="center">
  <a href="docs/assets/cops-dark.svg#gh-dark-mode-only"><img src="docs/assets/cops-dark.svg" width="234" alt="cops"></a>
  <a href="docs/assets/cops-light.svg#gh-light-mode-only"><img src="docs/assets/cops-light.svg" width="234" alt="cops"></a>
</p>

<p align="center"><strong>Save tokens in Claude Code and Codex across all your projects.</strong></p>

<p align="center">
  <img src="https://img.shields.io/badge/status-work_in_progress-b45309?style=flat-square" alt="Work in progress">
  <a href="https://github.com/1337isnot1337/cops/releases/latest"><img src="https://img.shields.io/github/v/release/1337isnot1337/cops?style=flat-square&amp;color=2878d7" alt="Latest release"></a>
  <a href="docs/portable.md"><img src="https://img.shields.io/badge/Python-3.11%2B-2878d7?style=flat-square" alt="Python 3.11 or newer"></a>
</p>

**cops** (Compact Operations) gives your agent [137 shell commands](SHORTCUTS.md) for reading code, checking Git and running tests. Each command name costs one token. [Set up once per agent profile](#set-up).

<a name="674-fewer-tokens-in-10-paired-codex-patch-trials"></a>
## 75.7% median token savings in 10 paired Codex patch trials

Codex used fewer tokens with cops in **all 10 pairs**. Across the ten, it saved **1,760,941 tokens (67.4%)**. All 20 submissions passed independent checks.

We ran the same issue twice on each of [five projects](benchmarks/workloads.md#complete-workflow-comparison), reversing the order the second time. In each pair, one agent used the shell to find and edit files. The other got [source selected by cops](docs/checked-tasks.md) and returned a patch.

| GPT-6.3 Astra on Linux | Shell | cops |
| :--- | ---: | ---: |
| Total tokens, including retries | 2,611,353 | 850,412 |
| Tokens excluding cache hits | 394,937 | 353,932 |
| Completed `exec` calls | 78 | 16 |

Excluding cache hits, Codex used fewer tokens in **8 of 10 pairs**. Savings on that measure were **18.7% at the median** and **10.4% overall**. Cache hits accounted for 97.7% of the total reduction. The cops runs took **17.3% longer**.

<details>
<summary>How cache prices affect the cost</summary>

Codex used 22.4% fewer uncached input tokens and generated 33.2% more output tokens with cops. If output costs five times as much as uncached input, [these ten pairs break even](benchmarks/workloads.md#cache-read-break-even) when cache hits cost **4.21%** of the uncached input price. Above that rate, cops costs less. Below it, the shell costs less.

</details>

## 19.3% fewer tokens in two Claude Code pairs on NetworkX

Claude Code worked through [five requests about shortest paths](benchmarks/claude-networkx/README.md) twice per setup. All six submissions passed **733 upstream tests and 13 independent checks**.

With compact pytest and helper instructions, Claude Code used **15.6% fewer tokens excluding cache reads**. Its cost estimate fell **16.3%** and the runs took **18.1% longer**. Only one of those two sessions used a numbered command.

| Claude Code on NetworkX | Total tokens | CLI estimate |
| :--- | ---: | ---: |
| Stock | 4,332,142 | $2.1113 |
| Compact pytest | 3,631,875 | $2.0239 |
| Compact pytest and helper instructions | 3,497,199 | $1.7680 |

With compact pytest alone, total tokens fell **16.2%** and the estimated cost fell **4.1%**. One pair cost more.

<details>
<summary>80.7% fewer total tokens in 10 Claude Code patch pairs</summary>

Claude Code used fewer tokens with cops in all 10 pairs. **7 of 10** cops submissions passed every check, compared with **4 of 10** shell submissions. Excluding cache reads, token use rose 4.4%. Claude Code’s cost estimate rose 9.6%.

We ran the same five tasks as the Codex patch trial. [Results by project, failed checks and replay files](benchmarks/claude-patches/README.md)

</details>

<details>
<summary>Eight Claude Code sessions on python-dotenv</summary>

With compact pytest and helper instructions, Claude used **22.0% fewer tokens** than stock, or **3.2% fewer excluding cache reads**. Its cost estimate fell **6.8%**. None of the four sessions with shortcuts available used one.

All eight submissions passed 152 upstream tests and missed the same independent check. [The two rounds went in opposite directions](benchmarks/claude-dotenv/README.md#why-the-order-matters). Stock ran pytest 12 times in one session. In the other, its only run collected zero tests.

</details>

<details>
<summary>9.9% median token savings in six Claude Code pairs across three projects</summary>

With compact pytest and helper instructions, Claude Code used fewer tokens than stock in **four of six pairs**. Across all six, it used **2.3% fewer tokens**, or **2.8% fewer excluding cache reads**. Its cost estimate fell 2.9%.

[All 24 submissions](benchmarks/claude-maintenance/README.md) across four setups passed the upstream and independent checks. Click accounted for the overall saving. Without Click, total tokens rose 4.4%. Compact pytest alone used 16.6% more tokens than stock. No session used a shortcut.

</details>

## 3.9% fewer tokens across 24 Codex sessions, 3.5% fewer excluding cache hits

We gave Codex [five linked requests](benchmarks/maintenance/profile.md) on each of six Python and C++ projects. On fmt, it built a file size formatter, then added transfer rates and rounding. It chose what to read, edited files and ran tests. We ran each sequence twice per setup and reversed the order in round two. The cops sessions used a four-line rule saved in the agent’s profile, compact search and the pytest reporter.

| GPT-6.3 Astra on Linux | Stock | cops |
| :--- | ---: | ---: |
| Total tokens | 7,010,829 | 6,738,056 |
| Tokens excluding cache hits | 352,245 | 340,035 |
| Completed tool calls | 258 | 253 |
| Passed original and independent checks | 12/12 | 12/12 |

The 24 sessions used **13.75 million tokens**. With cops, total use fell in **5 of 12 pairs**. Excluding cache hits, it fell in **8 of 12**. One fmt pair saved 284,532 tokens, more than the net saving of 272,773 across all 12 pairs.

Cache hits accounted for **95.5% of the reduction**. If a cache hit costs 2.5% of a plain input token and output costs five times as much as plain input, [estimated cost](benchmarks/maintenance/profile.md#cache-prices) fell **1.7%**.

<details>
<summary>Token changes by project</summary>

| Project | Total tokens | Excluding cache hits |
| :--- | ---: | ---: |
| [python-dotenv](benchmarks/maintenance/dotenv.txt) | +6.8% | −2.2% |
| [Click](benchmarks/maintenance/click.txt) | +23.7% | +8.3% |
| [Packaging](benchmarks/maintenance/packaging.txt) | −17.7% | +2.6% |
| [wheel](benchmarks/maintenance/wheel.txt) | +8.0% | −6.2% |
| [fmt](benchmarks/maintenance/fmt.txt) | −8.6% | −8.8% |
| [yaml-cpp](benchmarks/maintenance/yaml.txt) | −8.8% | −8.2% |

All 12 agents with cops used shortcuts. They ran 91 searches and file listings, 75 quiet checks and four batched reads. One shell call can run several shortcuts.

[Both rounds](benchmarks/maintenance/profile.md#by-project) · [Tokens by request](benchmarks/maintenance/profile.md#tokens-by-request) · [Session data](benchmarks/maintenance/profile-results.jsonl)

In [24 more sessions](benchmarks/maintenance/profile.md#batching-results), both setups had cops. Asking Codex to batch checks cut tool calls from 242 to 233. Shortcut calls rose from 173 to 259. Codex used **1.1% more tokens** and **6.2% more excluding cache hits**.

</details>

<details>
<summary>Earlier 24 sessions with the rule in the first request</summary>

On [an earlier build](benchmarks/maintenance/README.md#results), we put a three-line rule in the first request. Four of 12 agents with cops used shortcuts. These sessions used **11.41 million tokens**. With cops, total use fell **1.6%** and use excluding cache hits fell **5.8%**. All 12 submissions with cops and 11 of 12 stock submissions passed both suites.

In three pairs, Codex [logged no exit status for a formatting command](benchmarks/maintenance/README.md#unfinished-commands). Totals across the other nine pairs were nearly tied (0.01% lower with cops). Excluding cache hits, cops used 4.75% fewer tokens.

[Both rounds and cache prices](benchmarks/maintenance/README.md#results) · [Tokens by request](benchmarks/maintenance/README.md#tokens-per-request)

</details>

For a simple read or edit, [keep the built-in tool](prompts/cops-rules.md). Looking up a shortcut can add a call without saving one.

<details>
<summary>When did cops use more tokens? A four-agent test and two Codex comparisons</summary>

[Ajju tested four agents](https://github.com/1337isnot1337/cops/issues/16) on a python-dotenv feature. Each agent added type conversions, a CLI command and tests. All 16 submissions passed 51 hidden checks. Each row compares two runs per setup on [an earlier build](https://github.com/1337isnot1337/cops/tree/9830471).

| Agent | Total tokens without cops | With cops | Change |
| --- | ---: | ---: | ---: |
| Claude Code | 1,255,671 | 1,498,424 | +19.3% |
| Codex | 463,304 | 545,869 | +17.8% |
| Grok Build | 1,250,454 | 1,526,414 | +22.1% |
| Antigravity | 447,611 | 650,314 | +45.3% |

Grok looked up commands 27 times across its two cops runs. In the second, it also used 25 built-in file reads. The [reported rules file](benchmarks/workloads.md#how-much-do-the-instructions-add) was missing from that revision, so we couldn’t verify the exact instructions.

We repeated [the type conversion task in 16 fresh Codex sessions](benchmarks/maintenance/profile.md#repeat-the-first-dotenv-request). With the four-line rule and tools, Codex made 28 shell calls against 16 for stock. It used **53.5% more tokens** and **31.3% more excluding cache hits**. All 16 solutions passed our tests. We didn’t have Ajju’s hidden checks.

In [six longer tasks](benchmarks/workloads.md#live-comparisons) where Codex edited files directly, tool calls rose from 88 to 113 and cops used **31% more tokens**. Both setups passed all six tasks.

</details>

To [compare your own runs](docs/reference.md#compare-token-usage), give both setups the same task and tests. Include retries. Ask your agent to run `56 -d before.jsonl :: after.jsonl` on local logs. [Supported formats](docs/reference.md#usage-by-log-format) include Codex and Claude Code logs, Gemini CLI JSON and Antigravity CLI streams.

<details>
<summary>Earlier comparisons with shell shortcuts and compact pytest</summary>

### 24.1% less uncached input, 2.5% fewer tokens overall

Codex ran each task with and without cops on Linux using GPT-6.2 Sol. Token use fell in [6 of 9 pairs](benchmarks/sustained-results.md#nine-paired-comparisons).

<div align="center">

| Task | Feature | Uncached input | Total tokens |
| :--- | :--- | ---: | ---: |
| [Click · Atomic file writes](benchmarks/sustained-results.md#single-brief-repository-changes) | Shell shortcuts | +55.8% | **−34.1%** |
| [python-dotenv · Batch rename](benchmarks/sustained-results.md#single-brief-repository-changes) | Shell shortcuts | −2.9% | **−27.3%** |
| [python-dotenv · Migration and CI](benchmarks/sustained-results.md#three-stage-upstream-release-workflow) | Shell shortcuts | −37.3% | **+12.0%** |
| [python-dotenv · Migration and CI](benchmarks/PYTEST_FEEDBACK.md#three-stage-feature-implementation-from-a-clean-checkout) | Compact pytest | −52.6% | **−2.5%** |
| [wheel · Unpack, pack and retag](benchmarks/wheel_ordinary/README.md#observed-results) | Compact pytest | −28.4% | **−2.2%** |
| [packaging · Dependency audit](benchmarks/packaging_ordinary/README.md#four-completed-agent-runs) | Compact pytest | −2.0% | **+7.5%** |
| **All 18 sessions** | | **−24.1%** | **−2.5%** |

<sub><a href="benchmarks/sustained-results.md#nine-paired-comparisons">11.07M tokens across both groups</a>, including warm-up and cached input.</sub>

</div>

<details>
<summary>Token changes for 9 individual release tasks</summary>

The totals above already include these steps. Each task links to the prompt Codex received.

| Project | Task | Shell shortcuts | Compact pytest |
| :--- | :--- | ---: | ---: |
| python-dotenv | [Rename keys in bulk](benchmarks/dotenv_lifecycle/1-rename.txt) | +22.9% | −1.5% |
| python-dotenv | [Preview a migration](benchmarks/dotenv_lifecycle/2-review.txt) | −20.3% | −3.5% |
| python-dotenv | [Check a release manifest in CI](benchmarks/dotenv_lifecycle/3-integration.txt) | +24.0% | −2.7% |
| wheel | [Unpack nested files](benchmarks/wheel_tuple/1.txt) | — | +22.5% |
| wheel | [Pack a distribution](benchmarks/wheel_tuple/2.txt) | — | −2.5% |
| wheel | [Update compatibility tags](benchmarks/wheel_tuple/3.txt) | — | −15.9% |
| packaging | [Match dependencies to CI targets](benchmarks/packaging_ordinary/1.txt) | — | +67.8% |
| packaging | [Audit a requirements file](benchmarks/packaging_ordinary/2.txt) | — | +14.8% |
| packaging | [Export the audit as JSON](benchmarks/packaging_ordinary/3.txt) | — | −17.7% |

[Shell token counts](benchmarks/sustained-results.md#three-stage-upstream-release-workflow) · [Pytest token counts](benchmarks/sustained-results.md#nine-release-tasks-with-compact-pytest)

</details>

### Longer coding tasks

In 25 paired coding tasks, both agents got the same source excerpts. Asking one to batch independent reads and group edits cut tool calls from 381 to 312. It used **18.6% fewer tokens overall** and **8.1% fewer excluding cache hits**. Both groups passed all 25 original acceptance checks. Only one submission with the instruction and four without it passed every follow-up case for their project.

https://github.com/1337isnot1337/cops/blob/main/benchmarks/reference_context/CODING.md

In [six paired Astra runs](benchmarks/workloads.md#returning-the-edit-in-one-response), both agents returned a patch and the caller ran the tests. Supplying indexed source up front avoided 13 tool calls and saved **54.2% of total tokens**. Cached input accounted for all the savings. Uncached input plus output rose **20.3%**, and the runs took **16.5% longer**.

Extra context can cost more when the agent reads the same files again. In [a separate comparison](benchmarks/workloads.md#matched-comparisons-on-three-projects) with equal call counts, cops used **2.9% more tokens**. For a fresh task, [preview a checked patch request](docs/checked-tasks.md) and include only the missing source. The [portable Python CLI](docs/portable.md) runs without a compiler.

</details>

<a name="agent-setup"></a>
## Set up

Paste this into Claude Code, Codex, or Antigravity CLI.

```text
Install https://github.com/1337isnot1337/cops using llms.txt.
Enable compact search and pytest output.
Use cops by default in all my projects and future sessions when it saves a call or shortens output.
Save that preference in my global instructions.
```

<p align="center">
  <sub>
    <a name="one-token-commands-for-agents" href="docs/reference.md#one-token-commands-for-agents">Command reference</a> ·
    <a name="agent-mail" href="docs/reference.md#agent-mail">Agent Mail</a> ·
    <a href="https://github.com/1337isnot1337/cops/releases/download/v0.17.0/cops-portable.zip">Portable Python ZIP</a> ·
    <a name="native-source-reads-for-agents" href="https://github.com/1337isnot1337/cops/releases/download/v0.17.0/cops-read-linux-x86_64">Linux x86-64 source reader</a> ·
    <a href="https://github.com/1337isnot1337/cops/releases/download/v0.17.0/cops_pytest_agent-0.17.0-py3-none-any.whl">pytest wheel</a> (v0.17.0)
  </sub>
</p>

## Recorded terminal calls

Search results share a file path across nearby hits. When tests fail with the same error, the agent gets the count, [up to eight names](benchmarks/PYTEST_FEEDBACK.md#which-tests-failed-together) and the error. The full pytest log stays on disk.

Across 511 searches and file listings in seven projects, `g` built from source used **47.6% fewer tokens than ripgrep** for the commands and replies. Every reply expanded back to the original bytes. Compared with the previous COPS build, that saved 109,559 tokens (2.2%). Of the 511 calls, 166 got shorter and 345 stayed the same.

<details>
<summary>Search costs by command and project</summary>

Filename and count searches went from 209,669 tokens with ripgrep to 125,570 with `g`. Numbered searches, with and without context, went from 8,925,516 to 4,659,935. The larger projects contributed more to the totals.

https://github.com/1337isnot1337/cops/blob/main/benchmarks/performance_pair/REPLAY.md

</details>

<details>
<summary>What the agent sees in a search</summary>

We searched [python-dotenv](https://github.com/theskumar/python-dotenv/blob/d6c0b9638349a7dd605d60ee555ff60421c1a594/src/dotenv/main.py#L275-L282) for `usecwd` with two lines of context on either side. The command and reply took 78 tokens with ripgrep and 54 with the current source build of cops.

```text
$ rg -C2 'usecwd: bool' src
src/dotenv/main.py-    filename: str = '.env',
src/dotenv/main.py-    raise_error_if_not_found: bool = False,
src/dotenv/main.py:    usecwd: bool = False,
src/dotenv/main.py-) -> str:
src/dotenv/main.py-    """
```

```text
$ g -C2 'usecwd: bool' src
@@5 src/dotenv/main.py
    filename: str = '.env',
    raise_error_if_not_found: bool = False,
:    usecwd: bool = False,
) -> str:
    """
```

The header counts five lines. The colon marks the match. [All 72 searches in the replay](benchmarks/CONTEXT_OUTPUT.md#surrounding-lines-without-line-numbers) expanded back to the original bytes.

</details>

Each replay counts the command and the text the agent gets back. On three passing pytest runs, compact output cut the total from **3,626 tokens to 84**. Packaging accounted for 97% of the plain output by byte count. On three runs with bugs, compact pytest kept all six distinct failure locations in **557 tokens**, down from 2,500.

The [command comparisons](benchmarks/command-previews.md) cover function changes, log previews and test output. Across 24 modules, [counting several terms and showing one example of each](benchmarks/command-previews.md#several-literals) used 18% fewer tokens than a shell loop with ripgrep. For one name with one hit, ripgrep cost less.

<div align="center">

| Token change | Recorded work | Sample |
| ---: | :--- | ---: |
| **−97.7%** | [Run passing tests with compact pytest](benchmarks/pytest_output/README.md) | 3 runs, 27,681 passed |
| **−77.7%** | [Show failing tests with compact pytest](benchmarks/pytest_output/README.md#what-survives-a-failure) | 3 runs, 9 failures |
| **−27.4%** | [Search code with surrounding lines](benchmarks/CONTEXT_OUTPUT_REPLAY.md) | 515 searches |
| **−22.4%** | [List files in a repository](benchmarks/rg_file_lists/README.md) | 93 lists |
| **−10.2%** | [Read large sections of python-dotenv](benchmarks/source-refs.md) | 18 reads |
| **−5.7%** | [Inspect directory contents and permissions](benchmarks/ls_prefix/README.md#captured-shell-displays) | 483 listings |
| **−4.3%** | [Read line ranges in TOMLKit](benchmarks/source-ranges.md#replaying-delivered-source-reads) | 115 reads |
| **−2.4%** | [Send shell output back to Codex](benchmarks/code_mode_wrappers/frames.md#historical-cost) | 12,091 calls |

</div>

## License

You can use, modify and share COPS for noncommercial purposes under [PolyForm Noncommercial 1.0.0](LICENSE.md). See [NOTICE](NOTICE) for attribution and the scope of the grant.

## GitHub Sponsors

<!-- SPONSORS:START -->
<p align="center">
  <a href="https://variadic.sh">
    <img src="https://avatars.githubusercontent.com/u/348547174?v=4&amp;s=128" width="64" alt="Variadic" /><br />
    <strong>Variadic</strong>
  </a>
</p>

### Supporters

- [@YouKnowChatta](https://github.com/YouKnowChatta)

### Backers

<p align="center">
  <a href="https://github.com/ZachSchlosser" title="@ZachSchlosser"><img src="https://avatars.githubusercontent.com/u/12852571?u=8cfb10ccd52842bba705462f873668c4acdaebd3&amp;v=4&amp;s=72" width="36" height="36" alt="@ZachSchlosser" /></a>
</p>
<!-- SPONSORS:END -->

<p align="center">
  <a href="https://github.com/sponsors/1337isnot1337">
    <img src="https://img.shields.io/badge/Sponsor_on_GitHub-compute_%26_research-805e74?style=flat-square&amp;logo=githubsponsors&amp;logoColor=white&amp;labelColor=514150" alt="Sponsor @1337isnot1337 on GitHub" />
  </a>
</p>
