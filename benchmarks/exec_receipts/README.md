# Formatting Codex shell results in code mode

**The shorter shell result lost 5,504 tokens in an eight-session fixed-request replay.** Moving stdout outside JSON reduced repeated result text by 14,236 tokens. The longer JavaScript and a 39-token guide cost 19,740 across the same 214 requests. Two sessions came out ahead. This is an offline estimate with the original sequence of commands and requests held fixed. [Request replay](requests.json)

## Two forms with the same shell call

For small replies, background launches, or a requested chunk ID, the ordinary form is shorter to write.

```js
text(await tools.exec_command(args))
```

For expected quote-heavy or multiline output, an agent can print one text block containing a JSON metadata line followed by the original output. Substitute the original argument expression for `args` in either form.

```js
const{chunk_id,output,...r}=await tools.exec_command(args);text(JSON.stringify(r)+"\n"+output)
```

The only omitted field is `chunk_id`. The receipt preserves the exact wall time, exit code or live session ID, original token count, and every other metadata field. Split at the **first LF**, parse the prefix as JSON, and take the entire suffix as stdout/stderr from the tool. Leading newlines, CRLF, quotes, NULs, Unicode, JSON-shaped lines, and trailing whitespace all survive. Shell failures and exceptions still use the original tool path. The separate outer code-mode status and duration remain present.

Codex CLI 0.173.0 accepted `features.code_mode.enabled` in strict configuration and rejected `features.code_mode.prelude` and `features.code_mode.formatter`. The code-mode host CLI exposed transport and telemetry options. The benchmark exercises an optional expression in an existing agent-written call. It installs no hook, runtime wrapper or instructions. [Codex configuration reference](https://developers.openai.com/codex/config-reference/)

## What repeats across requests

The request replay selected all fresh, completed, top-level sessions in the recorded period with 8–40 distinct per-thread usage responses and at least three matched shell calls. It excluded resumed or mixed metadata, recorded compaction, incomplete histories and ambiguous event order. The software joins each shell call to exactly one response-usage record between the emitted tool call and its returned result. Eight sessions qualified with 49 matched calls. The actual request starts, full assembled model inputs and cache behavior were unavailable.

| Assumption for subsequent requests | Result input saved | Extra emitted JS | Extra repeated JS input | Guide input | Net saved | Sessions ahead |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| First subsequent request only | 1,051 | 882 | 882 | 8,346 | −9,059 | 0/8 |
| Every subsequent request | 14,236 | 882 | 10,512 | 8,346 | −5,504 | 2/8 |
| Every subsequent request, zero result credit above 4 KiB | 13,234 | 882 | 10,512 | 8,346 | −6,506 | 1/8 |

Each scenario charges the guide once per observed request, the new JS tokens once as model output, and the repeated JS on the same subsequent requests as the tool result. The 4 KiB sensitivity compares the larger of the two printed bodies plus the outer text header. It charges all JS costs even when a result receives zero savings credit. That cutoff is an analytical assumption. Exact history pruning can differ on each request. Under full retention these sessions could afford **13.28 guide tokens per request** before breaking even. Changing the return text could also change the agent's next decision. This exercise supplies no observed provider-token, billing or task-completion difference. [Request replay code](trajectory.py)

## The cost of a single call and result

The local scan covered retained records from three Codex profiles from 2026-12-01 00:00:00 UTC up to 2026-12-03 09:41:54 UTC, exclusive. It found 22,378 unique `functions.exec` inputs. Of these, 15,940 mentioned `tools.exec_command` and 7,600 contained the direct printing pattern. Acorn identified exact single-expression calls. The verifier matched 6,409 complete two-part recorded results in 128 sessions, excluded 1,047 other scripts, 140 other envelopes and four inputs it could not parse. It never executes recorded JavaScript or shell commands.

| o200k text tokens | Existing form | One-block form |
| --- | ---: | ---: |
| Complete JavaScript input | 2,794,492 | 2,909,837 |
| Returned text including outer code-mode header | 2,195,016 | 2,032,339 |
| Total counted once | 4,989,508 | 4,942,176 |

The 47,332-token local saving was 0.95%. The median call **cost five more**. Of 6,409 calls, 1,616 saved tokens, 101 tied and 4,692 cost more. Removing only `chunk_id` while continuing to serialize stdout inside JSON **cost 8,183 additional tokens**. The longer single-block form cost 18 extra input tokens on 6,392 calls and 17 on the other 17. A result must save more than that amount to win locally.

| Original stdout/stderr tokens | Calls | Calls ahead | Net saved before guidance |
| --- | ---: | ---: | ---: |
| 0 | 1,311 | 0 | −8,261 |
| 1–31 | 1,036 | 0 | −7,000 |
| 32–127 | 1,639 | 72 | −8,222 |
| 128–511 | 1,468 | 654 | 5,539 |
| 512–2,047 | 801 | 736 | 43,824 |
| 2,048+ | 154 | 154 | 21,452 |

Result length and JSON escaping both matter. In the public fixture four lines of `print("example")` broke even at 16 stdout tokens, and eight lines saved eight tokens at 32 stdout tokens. Plain, unquoted single-line text still lost nine tokens at 129 stdout tokens. Final output size is unknown when the agent writes the JavaScript.

Completed successes contributed 54,153 tokens of local savings across 4,564 calls. The 293 failures saved 1,917, while 1,552 running-process receipts cost 8,738 more. The 994 outputs containing a truncation marker accounted for 40,802 of the local savings. A genuine code-mode smoke confirmed exact output and timing, exit 7, an external timeout's exit 124, a live session ID with a successful subsequent poll, and the original token count and marker on a limited result. The outer runner can still yield a cell, time out or truncate its display. Those cases keep the client’s usual behavior, and other outer envelopes receive no savings credit here. Both measured forms have the same number of text content blocks. The tokenizer measures content, and provider framing or later history truncation can change the realized count. [Full aggregate](retained.json)

### Initial guide cost

The exact 39-token guide was `For shell calls that do not need a chunk ID, use` followed by the one-block expression in inline code and a period. The 41-token variant excluded a literal `yield_time_ms` at or below 1,000. Both strings are in the verifier.

| Local accounting, charging guidance once | Calls | Sessions receiving guidance | Net saved |
| --- | ---: | ---: | ---: |
| All matching calls | 6,409 | 128 participating | 42,340 |
| All matching calls | 6,409 | 146 active | 41,638 |
| Exclude explicit yields of ≤1 second | 4,658 | 125 participating | 49,704 |
| Exclude explicit yields of ≤1 second | 4,658 | 146 active | 48,843 |

The first policy repaid its one-time guide in 73 of 128 participating sessions. These rows count each source and result once. The request replay above charges their repeated appearances in subsequent model inputs.

## Reproduce

The public fixtures include a completed process, failure, timeout, live session, truncated result, extra metadata and delimiter-heavy output. Each candidate result is decoded and compared field-by-field, and its output is compared character-for-character. Node 20.20.2, Acorn 8.14.0 and tiktoken 0.14.0 produced the recorded counts.

From this directory, with Python, Node and npm available, run the fixture checks in a temporary environment.

```sh
python -m venv /tmp/cops-receipt-env
/tmp/cops-receipt-env/bin/python -m pip install tiktoken==0.14.0
npm install --prefix /tmp/cops-receipt-env --ignore-scripts acorn@8.14.0
/tmp/cops-receipt-env/bin/python replay.py --acorn /tmp/cops-receipt-env/node_modules/acorn > /tmp/cops-receipt-fixture.json
diff -u fixtures.json /tmp/cops-receipt-fixture.json
python test_trajectory.py
node format.cjs timing
```

For a private replay, append `--rollouts DIRECTORY [DIRECTORY ...]` to the Python verifier, with optional ISO UTC `--since` and exclusive `--until`. Run it again with `--request-replay` for the fixed-history analysis. Only aggregate numbers are printed. The published fixture is independently reproducible. Recreating the historical aggregate requires the original protected rollouts. [Fixture results](fixtures.json) [Verifier](replay.py)

In an alternating 21-round local microbenchmark, formatting and sizing the 24 public receipts took a median **1.05 µs each** in the original form and **0.65 µs each** in the compact form. Both timings omit shell process execution, V8 isolate startup, tool dispatch and model latency. Each round formatted 24,000 receipts after five warm-up rounds on one pinned CPU. [Timing record](timing.json)
