# Coding-agent interaction and latency benchmarks

For measured provider usage, elapsed time, correctness and command adoption in fresh coding-agent sessions, see the [paired live results](LIVE_RESULTS.md).

## Scripted tokens per correct task

Seven deterministic workflows execute real shell commands against local fixtures. Each arm gets its own short instructions, task prompt and shell schema. The cold traceback workflow starts from the v0.2.1 ID inventory or a keyword query. The known-command control gets its ID in both arms. The range baseline already batches its two reads in one shell call. For sparse lines and run counts the baselines use `sed` and `uniq -c`.

Each workflow derives a final answer from the observed tool results. The grader checks that answer against an independent fixture value. **Visible** counts the serialized schema, instructions, messages, tool calls, exits, stdout, stderr and final answer once. **Uncached** estimates the cost of resending the entire visible history at every assistant turn. Both include lookup and recovery calls. The denominator is the number of correct tasks, and failed attempts stay in the numerator.

| Encoding | Correct, old / new | Visible tokens per correct task, old → new | Uncached estimate per correct task, old → new |
| --- | --- | ---: | ---: |
| o200k_base | 7/7 · 7/7 | 401.0 → 284.4 | 680.3 → 542.7 |
| cl100k_base | 7/7 · 7/7 | 394.6 → 278.9 | 668.0 → 531.6 |

| Task | Previous route | New route | Visible tokens, o200k_base |
| --- | --- | --- | ---: |
| Watch option choices | Full help for ID 502 | Signature for ID 502 | 446 → 220 |
| Unknown traceback operation | List the ID map, then use the matched ID | Search by keyword, then use the matched ID | 761 → 254 |
| Exception and recorded source | Locate the frame, then search the log | Read both in one call | 312 → 211 |
| Two windows of a repetitive log | Two ranges in one shell call | One folded range query | 384 → 248 |
| Three sparse singleton lines | One sed invocation | Folded read with coordinates | 201 → 209 |
| Counts across 45 runs | One uniq invocation | Two pages of numbered runs | 536 → 680 |
| Known file size | Direct ID | Same ID | 167 → 169 |

The two-token difference in the control comes from the primers. Coordinate and pagination overhead can make folding more expensive. Use `uniq -c` for counts alone and a direct line selector for sparse values. The percentages describe this fixture mix. Model task-selection accuracy and provider billing require separate measurements.

### Reproduce or score agent trials

Use Python with `tiktoken`, Git and ripgrep. From the checkout, run:

```sh
git worktree add --detach ../cops-baseline v0.2.1
python3 benchmarks/interactions.py --baseline ../cops-baseline --save traces.jsonl
python3 benchmarks/interactions.py --score traces.jsonl
```

To run a coding model against the same tasks, use `--fixtures DIR` to create inputs and print the prompts. Start an independent session per task and variant. Keep the system instructions, any map taught to the model, all lookups, retries and failed attempts. Store one JSON object per attempt with `task`, `variant`, `tools` and `messages`. The final assistant message contains the answer in the format requested by the prompt. Pass the JSONL file to `--score` for exact-answer grading. The scorer reads the trace without executing its commands. The deterministic scores above come from the built-in trajectories.

## Agent Mail

`python benchmarks/mail.py --checkout .` installs the compiled numeric links in a temporary directory, executes them against a loopback Agent Mail fixture, and checks their results, request counts, and read receipts, message delivery and reservation effects. Nine scripted workflows use the same task prompts and final answers. The direct MCP baseline uses short, unqualified tool names and decoded payloads. The wrapped baseline uses the longer MCP tool names and content envelopes. The CLI count includes the shell tool request, response and exit status. Provider-specific schemas and billing metadata are excluded.

| Encoding | Direct MCP, warm / cold | Wrapped MCP, warm / cold | Numeric CLI, warm / cold |
| --- | ---: | ---: | ---: |
| o200k_base | 2,852 / 3,185 | 4,009 / 4,342 | 1,346 / 1,814 |
| cl100k_base | 2,858 / 3,191 | 3,982 / 4,315 | 1,335 / 1,803 |

Warm totals assume the interfaces are known. Cold totals count the primer afresh for each task. The CLI primer costs 53 tokens and includes all nine IDs. The direct primer costs 38 tokens. Each fixture has a preconfigured identity. Showing the synthetic binding in context costs another 36 or 35 tokens once per session, respectively. The smallest win is an isolated cold empty-inbox check on cl100k_base, 138 → 137 tokens. A multi-step coordination task on o200k_base went from 1,060 to 440 warm tokens. All nine tasks passed in each arm. These are fixed command trajectories.

## C process latency

`make && python3 benchmarks/startup.py` runs the same installed commands in fresh processes, checks stdout, stderr and exit status, and reports median and p95 elapsed time. It alternates the implementations, discards two warmups and times 25 runs per implementation and command. Fixtures and binaries are warm in the OS cache. The measurements include Git subprocesses for Git probes.

| Operation | Python median ms | C median ms | Python / C p95 ms |
| --- | ---: | ---: | ---: |
| Discover the traceback command | 115.14 | 2.59 | 159.01 / 3.06 |
| File byte size | 124.99 | 2.61 | 188.99 / 3.38 |
| Three lines of a file | 107.92 | 2.32 | 196.61 / 3.13 |
| Fold 4,000 repeated log lines and the final result | 131.24 | 2.53 | 172.04 / 3.01 |
| Exception and recorded source line | 118.59 | 2.62 | 148.36 / 3.02 |
| Select a JSON field | 109.46 | 2.37 | 138.93 / 2.70 |
| SHA-256 | 90.50 | 2.85 | 104.88 / 3.91 |
| Current Git branch | 85.49 | 3.65 | 98.94 / 4.10 |
| Git root | 85.10 | 3.53 | 99.54 / 3.89 |
| Process working directory | 95.60 | 2.08 | 164.31 / 2.81 |

These are local Linux x86-64 results with GCC 16.2, `-O2`, Python 3.14, Jansson and OpenSSL. Re-run on the target host for its performance. Remote APIs, long-running watches and model latency have different costs.

The v0.4.0 build also runs content search (10) and filename search (21) in C. A separate 25-run sample using the same harness produced the following times. Each invocation checked output and exit status against the Python implementation.

| Operation | Python median / p95 ms | C median / p95 ms |
| --- | ---: | ---: |
| Match a single line in a 4,001-line log (`10 done log`) | 92.23 / 106.73 | 4.41 / 5.40 |
| Find a matching filename (`21 'report[.]json$' data`) | 91.70 / 123.80 | 6.60 / 7.74 |

## Design references

The compact signatures and on-demand detail draw on [toolgz signature rendering](https://github.com/dperussina/toolgz/blob/d0c31ee3b76d50c487d7f1f1837193b9a02e6eb4/src/render/index.ts), [mcp-compressor schema lookup](https://github.com/atlassian-labs/mcp-compressor/blob/225a61212c3a951a41ebbc4973f6e64e34616151/python/mcp-compressor/mcp_compressor/core.py) and [mcpc tool discovery](https://github.com/apify/mcpc/blob/b243cf9364189f04e05658eb524753eab724e170/src/cli/commands/tools.ts). Numbered, recoverable log folding draws on [RTK's log compression](https://github.com/rtk-ai/rtk/blob/c089965bb45fab320403b5f560969d92b22b4f65/src/cmds/system/log_cmd.rs). If citing the cops measurements, credit Cinna Davis and link to [the author's website](https://itsdavis.com/) and [the benchmark source](https://github.com/1337isnot1337/cops/tree/v0.3.0/benchmarks).
