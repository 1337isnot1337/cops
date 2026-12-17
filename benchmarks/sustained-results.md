# Sustained coding-agent tasks

These comparisons ask whether reducing command text saves tokens across a whole assignment after the agent has practiced the tools. The unit of comparison is two fresh instances of the same model working from identical files. No prompt specifies a minimum number of tool calls or shell commands. This matters because batching is one of the behaviors being measured.

In the longest comparison, two trained agents carried a real python-dotenv change through a release, migration review and CI integration. Both passed all three milestones. The shell control used 852,839 scored provider tokens in 419.55 seconds. The cops agent used 957,274 in 386.10 seconds. Two separate single-brief repository tasks gave the opposite token result. Each experiment is one matched pair, and the full release repeats the first python-dotenv brief.

[Full release workflow](#three-stage-upstream-release-workflow) · [Single-brief repository changes](#single-brief-repository-changes)

## Full sessions on Click and python-dotenv

The [README](../README.md) counts all three upstream tasks in the cops v0.4.0 source-reading study. Each pair used the same starting files and task description in fresh Codex CLI 0.173.0 sessions on Linux x86-64. GPT-6.2 Sol ran at low reasoning effort. Both agents practiced reading source first, one with ordinary shell tools and one with cops. All six submissions passed their task checks.

Each cell adds the practice turn to the task itself. These are provider input and output tokens, including cached input on each request.

| Task | Ordinary shell | With cops | Difference |
| --- | ---: | ---: | ---: |
| [Click 8.2.1 atomic file writes](results/sustained-oss.json) | 21,394 + 541,479 = 562,873 | 21,480 + 349,327 = 370,807 | −192,066 |
| [python-dotenv 1.0.1 batch rename](results/sustained-oss.json) | 21,395 + 273,227 = 294,622 | 21,482 + 192,670 = 214,152 | −80,470 |
| [python-dotenv 1.0.1 three-stage release](results/dotenv-lifecycle.json) | 21,391 + 852,839 = 874,230 | 21,505 + 957,274 = 978,779 | +104,549 |
| **All three tasks** | **1,731,725** | **1,563,738** | **−167,987 (−9.7%)** |

The release starts the rename again in a new session, then adds a migration planner and a CI check. The agent using cops made three extra model requests during the CI step. That step accounts for 94,737 of the 104,549 extra tokens on the release.

The [optional-use comparison](RUNTIME_COMPARISON.md) measured what happened when agents chose their own tools. None used cops during the scored work.

## Pytest on three upstream projects

In these separate studies, Codex used the ordinary shell for three successive maintenance requests per session. Each project had two runs with stock pytest and two with the cops reporter enabled. All 12 sessions used GPT-6.2 Sol at low reasoning effort on Linux. The agents received no instructions about the reporter.

| Maintenance task | Stock pytest | With reporter | Token change |
| --- | ---: | ---: | ---: |
| [python-dotenv · rename, preview and CI checks](PYTEST_FEEDBACK.md#three-stage-feature-implementation-from-a-clean-checkout) | 1,636,349 | 1,595,276 | −2.51% |
| [wheel · unpack, pack and retag](wheel_ordinary/README.md#observed-results) | 1,016,343 | 993,887 | −2.21% |
| [packaging · CI dependency audit](packaging_ordinary/README.md#four-completed-agent-runs) | 1,219,453 | 1,311,150 | +7.52% |

Codex used 7,772,458 input and output tokens across the 12 sessions, including cached input. On packaging, the agents saw shorter test reports but used 92,288 more cached input tokens. One python-dotenv submission hit a grading timeout and passed on recheck. The [python-dotenv records](results/pytest-unhinted-lifecycle.json) include both grades.

[wheel records](wheel_ordinary/results.json) · [packaging records](packaging_ordinary/trial.json)

## Three-stage workflows

The first two treatment agents below successfully used their assigned cops operations in practice and were asked to use those operations on real reads during the task. Controls practiced ordinary shell equivalents. Practice and all three scored milestones took place in the same conversation. All twelve scored milestones across the four agents passed.

| Task, one matched pair each | Tool calls, control → cops | Shell command positions, control → cops | Actual scored cops invocations | Scored provider tokens, control → cops | Scored seconds, control → cops |
| --- | ---: | ---: | ---: | ---: | ---: |
| Triage eight services across three incident updates. Track current runs, failures and recovery, and write three handoff reports. | 8 → 5 | 41 → 16 | 60 | 154,632 → 109,606 | 57.00 → 54.50 |
| Repair an inventory CLI, add historical revision selection, then implement grouped output while preserving the earlier behavior. | 11 → 15 | 28 → 38 | 26 | 212,033 → 218,762 | 76.48 → 79.77 |

Training-inclusive tokens were 176,034 → 131,102 for the incident and 233,426 → 240,239 for inventory. A shell loop can invoke a command repeatedly inside one tool call. The 60 dispatches on incident triage were independently counted at the cops executable wrapper. A shell command position is a written command in the Bash syntax, counted once even inside a loop. Tool calls also include edits. These three measures are not additive.

An earlier optional-use run of these same scenarios had two seeds per scenario. All eight agents passed practice. The four treatment agents used zero cops commands during scoring. Their scored totals were 612,196 tokens and 248.84 seconds versus 537,025 and 230.30 for control. Both arms passed nine of twelve milestones under the original grader. On one incident seed, both agents wrote the correct contents in the wave directories instead of the expected root directory.

## Single-brief repository changes

Each pair begins with a short source-reading exercise on a throwaway file. The treatment practices IDs 11, 19 and 111. The control practices equivalent sed and ripgrep reads. The runner copies identical repository contents in the same working directory and gives both arms the same substantive brief. It asks both to use the practiced reads where they fit and permits any ordinary editing, testing or batching. There is one scored user prompt for the entire change. The model is gpt-6.2-sol at low effort, Codex CLI 0.173.0, with the public cops v0.4.0 runtime. The [three-stage results](WARM_RESULTS.md) retain their original pinned runtime.

| Task | Model requests, control → cops | Tool calls, control → cops | Bash command positions, control → cops | Scored cops dispatches | Scored provider tokens, control → cops | Scored seconds, control → cops |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| python-dotenv batch rename | 13 → 10 | 15 → 11 | 30 → 31 | 10 | 273,227 → 192,670 | 159.06 → 136.40 |
| Click conditional atomic output | 18 → 13 | 27 → 12 | 50 → 55 | 19 | 541,479 → 349,327 | 248.53 → 217.85 |

The python-dotenv task starts from upstream v1.0.1 at d6c0b9638349a7dd605d60ee555ff60421c1a594. It asks for a lossless atomic batch rename across the public Python API and CLI, regression tests and user documentation. The workspace includes an offline test dependency so the two agents can run upstream tests. A separate grader checks 38 feature cases and 149 upstream compatibility cases using source from each submission. The unchanged checkout failed all 38 feature cases and passed all 149 compatibility cases. An independent private reference and both agent submissions passed both sets. Including practice, this pair used 294,622 → 214,152 tokens. The control generated 6,637 output tokens and the treatment generated 5,795. Both wrote tests that failed on the original code and passed on their changes.

The Click task uses the upstream Click 8.2.1 source distribution. It asks for opt-in atomic file output that skips replacement when bytes are identical, with consistent commit and rollback behavior in direct, eager and lazy use. The change spans the public API, CLI parameter handling, file lifecycle, tests and documentation.

Both Click submissions passed all 11 hidden behavioral tests and the same 739 upstream tests. The upstream suite also had 21 skips and one expected failure in each arm. The control added 28 passing test cases, of which 19 failed on the original release. The treatment added 27, of which 15 failed on the original release. Both updated the public guide.

The Click pair used 562,873 → 370,807 tokens including practice. Scored uncached input went from 25,158 to 45,062, while cached input went from 506,624 to 295,424. The control used twelve file-edit tool calls and fifteen shell calls. The treatment made its edits through the shell. The observed difference includes both agents’ choices of editing method. [Numerical records for both single-brief pairs](results/sustained-oss.json)

## Three-stage upstream release workflow

A fresh pair starts again from python-dotenv v1.0.1, with the same source-reading practice and v0.4.0 CLI used in the single-brief comparison. This time each agent stays in the same conversation and repository through three maintainer requests. First it implements atomic renaming. It then adds a read-only planner that reports the physical source line of each proposed change. The final request uses that planner to check a multi-file release manifest in CI, including partial errors and distinct exit statuses. Both agents receive the same next request only when they have finished the previous one. The single-brief and lifecycle pairs are independent.

| Scored milestone | Tool calls, control → cops | Bash commands, control → cops | Provider requests, control → cops | Provider tokens, control → cops | Seconds, control → cops |
| --- | ---: | ---: | ---: | ---: | ---: |
| Implement the rename | 13 → 16 | 27 → 27 | 10 → 13 | 238,434 → 292,918 | 181.74 → 160.14 |
| Add the migration planner | 7 → 7 | 12 → 11 | 6 → 5 | 220,285 → 175,499 | 103.25 → 82.25 |
| Integrate the CI check | 12 → 11 | 18 → 15 | 8 → 11 | 394,120 → 488,857 | 134.56 → 143.71 |
| **Total** | **32 → 34** | **57 → 53** | **24 → 29** | **852,839 → 957,274** | **419.55 → 386.10** |

The treatment executed 27 numeric commands while scoring. With practice included, the control used 874,230 tokens, and the cops agent used 978,779. Scored cached input was 758,784 → 888,192, uncached input 76,675 → 54,864, and output 17,380 → 14,218. The final integration stage alone accounted for 94,737 of the 104,435 extra tokens. It took three additional model requests over the accumulated implementation history. [Phase-level provider and command counts](results/dotenv-lifecycle.json)

![Cumulative provider tokens and active seconds across practice and the three release milestones](results/sustained-lifecycle.svg)

At each milestone a snapshot is retained. The independent checks expand from 38 rename cases to 52 rename and planner cases, then to 72 cases including the CI integration. Both agents passed every applicable feature check at each saved milestone and all 149 upstream compatibility checks at every stage. [Frozen briefs and grading protocol](dotenv_lifecycle/README.md)

## Measurement

Provider totals are input plus output across model requests. Cached input counts once in each request where the provider reports it. The numbers include the model instructions, tool definitions, history and command outputs. Scored time measures the single sustained model turn or the sum of scored turns in the three-stage workflows, excluding preparation, practice and external grading. A fresh session for each arm, matched fixtures and reversed order across the two repository tasks reduce some sources of variation. Each pair remains one model trajectory per arm.

In a credential-free loopback replay of the clean Codex CLI, the first control request serialized to 11,421 tokens with the local o200k_base tokenizer. Tool definitions occupied about 4,753 tokens and one developer instruction message about 5,647. After a short shell command, the second serialized request contained 11,672 tokens. This estimates the scale of repeated context in this CLI configuration. The live benchmark tables use the provider’s own usage counters. For example, the Click treatment’s first scored request had 11,154 input tokens. Its final request had 36,250 input tokens, including 35,200 cached. Across all 13 requests it generated 8,841 output tokens. The rest of its 349,327 total was input processed across requests.

For the earlier short comparisons, including the exact scope of the token accounting, see the [published fresh-agent benchmarks](https://github.com/1337isnot1337/cops/blob/v0.4.0/benchmarks/LIVE_RESULTS.md).
