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
