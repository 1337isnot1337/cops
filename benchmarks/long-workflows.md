# Measuring the cost of a complete edit

The [schedule](long-workflows.json) fixes 18 pairs before any of these
workers start. The earlier [development trials](workloads.md) informed the
design. They used different instructions and are reported separately.
These are repeated measurements on known tasks, so they can show how well
the tools work here. They cannot predict a typical repository's savings.

## What counts as success?

Sum the provider's input tokens, including cached input, and output tokens
for **every** attempt in each group. Count all tool use, prepared source,
final patches and repairs. A worker receives at most two attempts. A
rejected patch consumes one attempt even if no test ran. There is no cost
cutoff and no replacement of a failed pair. Report cache, other input,
output, elapsed time and correctness separately.

The primary comparison is the ratio of the pooled totals. COPS must use
at most 60% of the shell group's tokens, with complete receipts, clean
exits and independent passes on both sides of every pair. A missing
receipt, incomplete study or incorrect patch prevents a pass. We will
also report each study's result, including the automatic selection study
where the caller supplies no list of paths. The pooled result weights
costly tasks more heavily. Billing can weight cached tokens differently.

## Which work differs?

The same version of Astra at high reasoning effort works in isolated
copies of each project. Both groups receive the same issue, path hints
if any, advice to batch their work, caller-run tests and Git checks.
Neither receives results from independent grading. The second pair in
each project reverses the order of the two groups.

* **Shell** uses ordinary tools to discover the source and edit in place.
* **COPS** prepares indexed source before the first request. The worker
  can read more and returns one complete text patch. The caller validates
  and applies it, then runs the same checks as for shell.

The comparison changes how the worker receives context **and** how it
edits. The [matched patch protocol](proposed.py) gives both sides a patch
interface in a separate experiment.

| Study | Pairs | Projects and inputs |
| --- | ---: | --- |
| `deployed` | 6 | [Three milestones together](deployed.py) on wheel, packaging and python-dotenv. Explicit path hints, selected files in full. |
| `click` | 2 | [Atomic output in Click](agent_click_task.py). Explicit hints, a guide and [11 definitions](selected_context.py). |
| `auto` | 8 | The same four projects with [automatic source selection](related.py) and no supplied path list. |
| `count` | 2 | [Directory totals in C and Python](directory_totals/README.md). Identical hints and a selection by name and line range. No later COPS install in either worker's view. |

Each plan digest covers the ordered arms, initial prompt sizes and SHA-256
hashes, starting Git trees and fingerprints of the local runner and
runtime. The plans are enrollment records. Preparation times in them
depend on the machine. Use the linked preview scripts to inspect the
prompts without starting an agent.

```sh
python benchmarks/efficiency_gate.py "$trials" --plan benchmarks/long-workflows.json
```

Use a directory containing each study's original `plan.json` and task
subdirectories in the [paired format](workloads.md#audit-a-run). The
gate checks the schedule, usage and independent grade markers. Verifying
what the tests actually cover still requires the independent checks.
