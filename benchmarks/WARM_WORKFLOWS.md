# Longer tasks after practice

This local experiment compares ordinary shell tools with access to cops after the agent demonstrates proficiency on different data. Each agent works in one ephemeral Codex thread from practice through three scored milestones. The two arms get the same practice question, task semantics, fixture bytes and scored prompts. The practice examples show ordinary shell commands in the control and the three corresponding cops operations in the treatment. Both can batch and script throughout.

## Design fixed before live runs

- Four matched pairs use seeds 4011 and 4012, each on both scenarios. The control runs first for incident 4011 and inventory 4012. The treatment runs first for the other two. All arms run serially with gpt-6.2-sol, low effort, and a 240-second limit per turn. The runtime is the public v0.3.0 build.
- Each practice answer must match the seeded data and include a successful shell call. Treatment qualification also checks successful execution of all three demonstrated commands. One further practice attempt is available after a failed first attempt. Report qualification failures among all assigned arms. After the practice gate, the driver replaces the throwaway files with the scored workspace. The agent keeps its conversation and chooses its own tools.
- The incident task follows eight synthetic services through three waves. It requires identifying the active runs among stale records, triaging failures, reconciling changes, and producing a handoff across all three waves. New observations arrive at each milestone. The grader compares every required JSON field and rechecks earlier reports.
- The inventory task starts with the published multi-export Python CLI repair. Subsequent requests add historical revision selection and SKU-level output. They compose with the original CLI options. The grader runs the implementation against hidden cases in an offline, read-only Bubblewrap sandbox and rechecks earlier behaviors.
- The primary comparison is the sum of scored-turn provider tokens and elapsed seconds, with correctness at each milestone and for each whole workflow. Time covers model requests and tool work. Report practice separately and add CLI startup and practice for the training-inclusive comparison. Fixture installation and hidden grading are outside the timers. Provider input includes cached input once. Per-turn counts use differences of thread cumulative totals. Raw events preserve every usage update.
- Report actual dispatch counts in each scored milestone even if zero. These synthetic workloads were selected to compare repeated operational inspection with a longer code maintenance task. Two seeds per workload measure these runs only.

## Reproduce

Use the Linux host, authenticated standalone Codex CLI 0.173.0 and Bubblewrap prerequisites in [AGENT_TRIALS.md](AGENT_TRIALS.md). The ordinary shell examples also use jq, ripgrep and coreutils. Point COPS_BENCH_SOURCE at a built v0.3.0 tree. The preflight uses a credential-free local fixture and checks both arms. It verifies that practice is in the next request, that shell and dispatch counts agree, and that each turn's usage excludes previously counted requests.

```bash
python3 benchmarks/check_warm_session.py
python3 benchmarks/warm_workflows.py --seeds 4011 4012 --out /path/to/new/private-result-directory
```

The driver freezes its plan and source digests before launching the first model. The new output directory contains numeric phase results and private transcripts. Never publish its raw contents.

## Exploratory comparison with a specified route

The first optional-use incident agent executed all three required cops commands correctly in practice, then selected other tools for the scored work. Before running seed 4013, we specified a second comparison with fresh controls. One matched pair runs on each of the same two workloads. Both arms get the same instruction to use the operations demonstrated in practice on substantive inputs during each scored milestone. Incident agents use the practiced route for active state and log reads. Inventory agents use it to locate definitions and inspect source. Both can batch the reads, script and use other tools for the rest of the work. The incident prompt explicitly requests output at the workspace root in both arms. Keep these two pairs separate from the four optional-use pairs.

```bash
python3 benchmarks/warm_workflows.py --practiced-route --seeds 4013 --out /path/to/new/private-routed-directory
```

The pilot revealed an ambiguity in the original incident prompt. Preserve the frozen root-path grading for all four optional arms. As a separate final-content check, accept an exact JSON match at either its original root path or its corresponding wave directory, provided only one of the two paths exists.
