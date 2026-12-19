# Six Claude Code sessions on NetworkX

[XBTDMT asked](https://github.com/1337isnot1337/cops/issues/10) how much cheaper a task gets when Claude bills cache reads at a discount. We went back to six Claude Code sessions from December 8, 2026. With compact pytest alone, **16.2% fewer tokens translated to a 4.1% lower cost estimate**. In the first pair the estimate rose from $1.0283 to $1.0478. Most of the difference came from the second pair.

| Two sessions per setup | Total tokens | Excluding cache reads | Tool calls | CLI estimate | Time |
| --- | ---: | ---: | ---: | ---: | ---: |
| [Stock](stock.jsonl) | 4,332,142 | 274,231 | 74 | $2.1113 | 1,415.8 s |
| [Compact pytest](reporter.jsonl) | 3,631,875 | 269,946 | 65 | $2.0239 | 1,208.1 s |
| [Compact pytest and helper instructions](helpers.jsonl) | 3,497,199 | 231,532 | 65 | $1.7680 | 1,672.7 s |

The last setup used 19.3% fewer tokens than stock. Claude Code estimated a 16.3% lower cost and took 18.1% longer. Only the first session in that group used a numbered helper. It ran `27` twice. Two repeats on one task tell us little about the effect of the instructions.

## What ran

Each session started from the same [NetworkX tree](https://github.com/networkx/networkx/tree/ca5b71c1ae9cc146dc0f16b3e796769da6502f06). Claude Code 2.1.339 ran `claude-sonnet-5-5` at low effort with its ordinary tools available. It received five requests in sequence, resuming the session at each step. The work covered distance cutoffs in weighted, unweighted and generic shortest paths, A* edge cases, Floyd–Warshall paths, simple paths and a final `shortest_path_report` API.

The first round ran stock, reporter, then helpers. The second reversed the order. The two COPS setups used a development build labeled 0.12.0 with `COPS_PYTEST=detail` and `GIT_PROGRESS_DELAY=10`. The helper setup also put local commands on the path and introduced `28`, `27` and `r` in the first request. This predates the [current rule](../../prompts/cops-rules.md). The reporter compacted all 36 pytest invocations in the reporter group and all 32 in the helper group. Stock ran pytest 47 times.

| Round | Setup | Plain input | Cache reads | Cache writes | Output | Total | CLI estimate |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | Stock | 84 | 1,778,845 | 84,061 | 51,401 | 1,914,391 | $1.0283 |
| 1 | Reporter | 84 | 1,780,944 | 86,335 | 52,416 | 1,919,779 | $1.0478 |
| 1 | Helpers | 72 | 1,407,881 | 71,077 | 40,686 | 1,519,716 | $0.8321 |
| 2 | Helpers | 94 | 1,857,786 | 74,352 | 45,251 | 1,977,483 | $0.9359 |
| 2 | Reporter | 78 | 1,580,985 | 82,072 | 48,961 | 1,712,096 | $0.9762 |
| 2 | Stock | 96 | 2,279,066 | 88,500 | 50,089 | 2,417,751 | $1.0830 |

We checked all 30 saved snapshots against their original hashes after excluding generated Python and pytest caches. We then graded each final submission again offline. All six passed the same 13 behavioral checks. The starting tree passed none. All seven trees passed the same 733 tests from the upstream shortest-path suite and `test_simple_paths.py`. We mounted the original test files read-only so additions to a submission’s own tests could not change that count.

## When fewer tokens cost more

In round 2, moving from helpers to the reporter alone cut total tokens by 13.42%. Cache reads dropped by 276,801. Cache writes rose by 7,720 and generated output rose by 3,710. The CLI estimated a 4.30% increase in cost. Both patches passed the same checks.

To reproduce in Bash with jq, run this from the repository root.

```bash
d=benchmarks/claude-networkx
python3 cops.py 56 --usd -m0 \
  <(jq -c 'select(.session_id=="helpers-2")' "$d/helpers.jsonl") :: \
  <(jq -c 'select(.session_id=="reporter-2")' "$d/reporter.jsonl")
```

```text
0.9358846→0.9761525 USD +4.30%
fail 0% USD
```

The cost check exits 1 because the estimate went up. Replace `--usd` with `-d` to see the token breakdown. That check exits 0 because the total went down. The [comparison options](../../docs/reference.md#compare-token-usage) also support custom weights for other pricing.

## Replay the counts

The three files keep usage counters, cost estimates, turn counts and tool names. We removed prompts, code, arguments, replies and original identifiers. The session, tool and result IDs are local labels. We checked each session’s totals, tool calls, turns and costs against the original stream.

From the repository root, run

```sh
d=benchmarks/claude-networkx
python3 cops.py 56 -d "$d/stock.jsonl" :: "$d/reporter.jsonl"
python3 cops.py 56 -d "$d/stock.jsonl" :: "$d/helpers.jsonl"
```

The last lines show `USD -4.14%` and `USD -16.26%`. The [regression test](../../tests/test_portable_token_totals.py) checks the unrounded estimates. The CLI recorded one-hour cache writes and list-price estimates. A subscription bill can differ.

Both COPS setups used 65 calls. Run `python3 cops.py 556 -d "$d/reporter.jsonl" :: "$d/helpers.jsonl"` and compare `tool_counts` to see which tools Claude used.

| Setup | Bash | Read | Grep |
| --- | ---: | ---: | ---: |
| Stock | 66 | 6 | 2 |
| Compact pytest | 61 | 3 | 1 |
| Compact pytest and helper instructions | 64 | 1 | 0 |

The public logs omit command text, so `numeric_commands` is `null` in all three cases. We can count Bash calls here. We cannot tell how often Claude used a particular shortcut.

There are 32 results for 30 milestones. Round 1 helpers returned two results in milestone 5. Round 2 stock did the same in milestone 3. Keeping only the last result per milestone drops 677,713 tokens. Adding every cumulative `total_cost_usd` instead counts earlier charges again and gives $17.4884. Adding the [per-result model costs](../../docs/reference.md#compare-token-usage) gives $5.9032, which matches the sum of the six final session estimates.
