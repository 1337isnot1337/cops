<p align="center">
  <a href="docs/assets/cops-dark.svg#gh-dark-mode-only"><img src="docs/assets/cops-dark.svg" width="234" alt="cops"></a>
  <a href="docs/assets/cops-light.svg#gh-light-mode-only"><img src="docs/assets/cops-light.svg" width="234" alt="cops"></a>
</p>

<p align="center"><strong>Save tokens in Claude Code and Codex across all your projects.</strong></p>

<p align="center">
  <a href="https://github.com/1337isnot1337/cops/releases/latest"><img src="https://img.shields.io/github/v/release/1337isnot1337/cops?style=flat-square&amp;color=2878d7" alt="Latest release"></a>
  <a href="docs/portable.md"><img src="https://img.shields.io/badge/Python-3.11%2B-2878d7?style=flat-square" alt="Python 3.11 or newer"></a>
</p>

**cops** gives your agent [137 shell commands](SHORTCUTS.md) for reading code, checking Git and running tests. Each command name costs one token.

Search results show the file path once per block of matches. If eight tests fail with the same error, your agent sees one example and a count. The full report stays on disk.

## 67.4% fewer tokens across ten paired coding runs

We gave Codex the same issue twice on each of five projects, including Click, a Python library for building command-line tools. In each pair, one agent found the code and edited files with shell tools. The other got [source selected by cops](docs/checked-tasks.md) and returned a patch. We ran the tests for both. All 20 submissions passed independent checks.

| GPT-6.3 Astra on Linux | Shell | cops |
| :--- | ---: | ---: |
| Total tokens, including retries | 2,611,353 | 850,412 |
| Tokens excluding cache hits | 394,937 | 353,932 |
| Completed `exec` calls | 78 | 16 |

Cached input accounted for 97.7% of the tokens saved. Excluding cache hits, cops saved **10.4%**. The model produced 33.2% more output tokens and the runs took **17.3% longer**.

[See all the results](benchmarks/workloads.md#complete-workflow-comparison), including the original 18-pair study. One shell run failed because we left a file out of the test environment. We fixed it and recorded the ten-pair comparison before those ten pairs started.

For a new task, [preview the selection](docs/checked-tasks.md#preview-first) with `52 --summary` before sending code. If your agent already has the task, [`52 -x`](docs/checked-tasks.md#when-the-agent-already-has-the-task) reads the relevant code without repeating the instructions.

To [compare your own runs](docs/reference.md#compare-token-usage), ask your agent to run `56 before.jsonl :: after.jsonl` on local Codex or Claude Code logs. It shows the change with and without cache hits.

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

In [six paired Astra runs](benchmarks/workloads.md#returning-the-edit-in-one-response), both agents returned a patch and the caller ran the tests. Supplying indexed source up front avoided 13 tool calls and saved **54.2% of total tokens**. Cached input accounted for all the savings. Uncached input plus output rose **20.3%**, and the runs took **16.5% longer**.

Extra context can cost more when the agent reads the same files again. In [a separate comparison](benchmarks/workloads.md#matched-comparisons-on-three-projects) with equal call counts, cops used **2.9% more tokens**. For a fresh task, [preview a checked patch request](docs/checked-tasks.md) and include only the missing source. The [portable Python CLI](docs/portable.md) runs without a compiler.

</details>

<a name="agent-setup"></a>
## Set it up once

On Windows or macOS, use the [portable Python setup](docs/portable.md). On Linux, paste this into Claude Code or Codex.

```text
Install https://github.com/1337isnot1337/cops using llms.txt.
Enable compact search and pytest output.
Use cops by default in all my projects and future sessions.
Save that preference in your global instructions.
```

<p align="center">
  <sub>
    <a name="one-token-commands-for-agents" href="docs/reference.md#one-token-commands-for-agents">Command reference</a> ·
    <a name="agent-mail" href="docs/reference.md#agent-mail">Agent Mail</a> ·
    <a href="https://github.com/1337isnot1337/cops/releases/download/v0.15.0/cops-portable.zip">Portable Python ZIP</a> ·
    <a name="native-source-reads-for-agents" href="https://github.com/1337isnot1337/cops/releases/download/v0.15.0/cops-read-linux-x86_64">Linux x86-64 source reader</a> ·
    <a href="https://github.com/1337isnot1337/cops/releases/download/v0.15.0/cops_pytest_agent-0.15.0-py3-none-any.whl">pytest wheel</a> (v0.15.0)
  </sub>
</p>

## Recorded terminal calls

Each replay counts the command and the text the agent gets back.

The [command comparisons](benchmarks/command-previews.md) cover function changes, log previews and test output. Across 24 modules, [counting several terms and showing one example of each](benchmarks/command-previews.md#several-literals) used 18% fewer tokens than a shell loop with ripgrep. For one name with one hit, ripgrep cost less.

<div align="center">

| Token change | Recorded work | Sample |
| ---: | :--- | ---: |
| **−27.4%** | [Search code with surrounding lines](benchmarks/CONTEXT_OUTPUT_REPLAY.md) | 515 searches |
| **−22.4%** | [List files in a repository](benchmarks/rg_file_lists/README.md) | 93 lists |
| **−10.2%** | [Read large sections of python-dotenv](benchmarks/source-refs.md) | 18 reads |
| **−5.7%** | [Inspect directory contents and permissions](benchmarks/ls_prefix/README.md#captured-shell-displays) | 483 listings |
| **−4.3%** | [Read line ranges in TOMLKit](benchmarks/source-ranges.md#replaying-delivered-source-reads) | 115 reads |
| **−2.4%** | [Send shell output back to Codex](benchmarks/code_mode_wrappers/frames.md#historical-cost) | 12,091 calls |

</div>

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
<!-- SPONSORS:END -->

<p align="center">
  <a href="https://github.com/sponsors/1337isnot1337">
    <img src="https://img.shields.io/badge/Sponsor_on_GitHub-compute_%26_research-805e74?style=flat-square&amp;logo=githubsponsors&amp;logoColor=white&amp;labelColor=514150" alt="Sponsor @1337isnot1337 on GitHub" />
  </a>
</p>
