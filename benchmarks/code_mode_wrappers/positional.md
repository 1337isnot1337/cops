# Positional headers for repeated full shell results

Run `9 p` or `c frame p` for the current 163-token positional guide. The historical replay below uses the original 194-token guide for the same encoder. [Measured guide change](onboarding.md) Bare `9` or `c frame` gives the named recipe. Codex Code Mode can put the four fields of a common shell receipt in a JSON array and return the captured shell output literally after the first newline. This changes the rendering of an existing `tools.exec_command` call. The invocation, shell arguments, and shell process stay the same. The optional recipe uses a caller-owned, previously unused Code Mode slot for one thread. A single full result can use the ordinary `text(await tools.exec_command(ARGS))` form. [Exact positional recipe](positional.tip) · [Named comparison](frame.py)

A completed shell with exit code 7 could return the first example. An unfinished shell could return the second. In both cases, everything after the header's LF is the shell's returned output string, including any consecutive newlines, brackets, or apparent metadata.

```text
["ac81",0.002,7,4]
check failed
```

```text
[["2d70",1.001,183,3]]
started
```

The slots are `chunk_id`, `wall_time_seconds`, `exit_code` or `session_id`, and `original_token_count`, in that order. The nested array always denotes the presence of `session_id`, even if its value is null. A different order, missing or additional fields, or both status keys produce a named JSON object on the first line. A missing or non-string `output` returns the original JSON object in one block. Received fields such as `truncated`, `signal`, and `timeout` survive. A thrown tool error passes through. [Encoder and decoder](positional.js)

Register only the fixed recipe from a trusted copy in an unused `x` slot. Subsequent calls use `await eval(load("x"))(ARGS)` with the original argument object. The evaluation loads the caller's registered function. Shell output is always data. Keep the ordinary invocation if code already uses the slot or its ownership is uncertain. No installation or automatic prompt is required. [Exact setup and invocation](positional.tip)

## Measuring the difference

The paired replay compares positional and named headers on the same completed, single-result Code Mode calls. Both return a single text block. It counts the complete JavaScript input and rendered result body under each spelling, and charges registration on the first eligible call per thread. A colliding or dynamically chosen slot keeps the original call in both arms. Ordinary stdout-only calls are outside this comparison. The shared outer completion message and transport envelopes are held constant. Provider accounting, changes in the model's next action, and the way a client budgets output are outside the measurement. [Replay](positional.py) · [Corpus qualification](measure.py)

The primary subset drops the whole call if either returned text block contains a recognizable truncation or persistence marker. Even a parseable JSON record can contain a client-inserted omission inside its output. Literal code or prose mentioning truncation can also exclude a complete reply. This retrospective filter uses the recorded result. A caller choosing a format before execution cannot rely on it to predict clipping. It cannot establish whether the original process or the client silently shortened a result. Reconstruction covers the complete **returned object** under the Code Mode string contract. An outer output cap can replace a header, shorten the body, or change how much original text each presentation delivers. Decoding cannot recover data removed by a client. The secondary aggregate in the results file measures all parseable captured text, including marked replies.

| Marker-excluded cohort | Matched / full inputs | Activated calls / threads | Named vs concise full result, o200k | Additional saving, o200k | Additional saving, cl100k |
| --- | ---: | ---: | ---: | ---: | ---: |
| Dev | 2,849 / 3,215 | 2,695 / 62 | 24,467 | 30,393 | 30,458 |
| Holdout | 12,091 / 13,300 | 10,475 / 337 | 248,929 | 106,215 | 106,438 |

The last two columns charge the extra 71 registration tokens and a 36-token schema explanation once per activated thread. The named comparison charges its own registration and assumes the caller knows the recipe. The holdout excluded 1,198 parseable results with markers. Another 11 inputs lacked a qualifying captured result. Of the marker-free matches, 1,616 stayed on the original form because the slot could be occupied. Every matched record had one of the two array-compatible schemas. The development corpus determined the field order before holdout. Both encoders are local token estimates.

**Break-even.** The marker-excluded holdout saved 142,274 o200k result tokens before registration, about 13.6 per activated call. Among 337 activated threads, the cumulative advantage after registration and the 36-token explanation first became positive for 143 threads on call 8 and 42 more on call 9. Another 152 threads ended before payback. On a synthetic `pwd` call, inlining the positional function costs 65 more input tokens than inlining the named function on either encoder. Paying that cost for each call exceeds the average header saving.

**Acquisition in the original CLI.** The recorded output-only lookup, `text((await tools.exec_command({cmd:"9 p"})).output)`, cost 15 JavaScript input tokens and 194 returned guide tokens on either encoder. Bare `9` cost 14 + 87. The portable CLI and native links returned identical recipe bytes. The table charges lookup only where indicated and registration on first use in both arms. Both assignments use the same 337 activated holdout threads. An agent can find the positional option through `8 positional` for 22 extra tokens, or find the existing numeric ID for a known command through `c id frame` for 18. A symmetric ID lookup cancels in the paired difference.

| Cold lookups per activated thread | Named lookup cost | Positional lookup cost | Net additional o200k saving | Net additional cl100k saving |
| --- | ---: | ---: | ---: | ---: |
| `9` and `9 p` | 101 | 209 | 81,951 | 82,174 |
| Named recipe already known, `9 p` | 0 | 209 | 47,914 | 48,137 |
| Named known, `8 positional` then `9 p` | 0 | 231 | 40,500 | 40,723 |
| Earlier repository-file lookup in both arms | 110 | 217 | 82,288 | 82,511 |

A repository-root `cat benchmarks/code_mode_wrappers/positional.tip` costs 217 tokens. The numeric lookup saves eight tokens for that acquisition. Its named counterpart saves nine against the earlier Python `--tip` lookup. The textual `c frame p` and `c frame` cost 210 and 102 tokens respectively. Each extra lookup is a tool call and may require a further model step. Measured token totals here count the JavaScript and emitted body. Teaching the 36-token legend on every activated call instead of once would cost **258,753 extra o200k tokens** at the recorded call count. The receipt-frequency sensitivity in the aggregate file multiplies that same legend by every validated usage receipt in the cohort. Neither sensitivity reconstructs provider prompt retention, cache reuse, or compaction.

**Recovery.** A program holding a complete framed string can decode it locally without another tool call. If an agent asks for the original JSON object in a later Code Mode call, pricing the decoder, the complete quoted frame, and the re-emitted full JSON gives the following o200k totals. Both arms use the exact recorded messages as data. Extra message framing and model reasoning are unpriced.

| Explicit decodes in each activated thread | Named recovery cost | Positional recovery cost | Net positional saving after the 36-token legend |
| --- | ---: | ---: | ---: |
| None | 0 | 0 | 106,215 |
| First result | 570,950 | 585,328 | 91,837 |
| Every result | 10,025,011 | 10,473,263 | -342,037 |

If positional headers alone introduce one extra full-object request per activated thread, the net is **-479,113**. Simply reading the exit code or session ID in place incurs no such charge. The explicit recovery counts are hypothetical demand scenarios priced on real returned strings. They do not establish how frequently a model would need a decode.

**Input sensitivity and timing.** Including all 13,289 parseable holdout records produces a captured-text estimate of 119,469 additional o200k tokens after one legend per activated thread. Those marked captures can represent unequal amounts of source output in competing presentations. On a local Node.js 20.20.2 control, median named/positional rendering took 2.58/2.28 µs for short stdout and 6.46/5.97 µs for 8 KiB. The latter decoded in 2.77/2.29 µs. Each median covers ten retained blocks after warm-up with alternating method order. Timing includes a resolved asynchronous call and encoded byte counting for render, and parsing with output length inspection for decode. Shell execution, process startup, client scheduling, and provider latency are outside this timing. [All counts and timing controls](positional_results.json)

## Reproduce

To measure actual lookup inputs and outputs, run `python benchmarks/code_mode_wrappers/positional.py --lookups build/cops` after `make`, or pass `cops.py` for the portable CLI. The driver installs temporary numeric links and records the input and output token counts separately.

Run the portable control against synthetic objects with Node.js. It includes 136 round trips and an exception. The JavaScript checks JSON field fallback, unusual values, NUL, CRLF, leading and trailing newlines, literal delimiters, and a returned string containing an unpaired surrogate before transport. Each real-record comparison also decodes both rendered frames and compares the resulting objects with the original JSON data. A direct Code Mode smoke additionally observed an exit-zero result, a failure with exit code 7 and stderr text, and a running session whose returned ID successfully polled to completion.

```sh
node benchmarks/code_mode_wrappers/positional.js --check
```

For a local transcript manifest, install the requirements for the existing Code Mode replay, including Python with tiktoken and Node with Acorn 8. The driver only parses recorded calls and feeds recorded JSON **data** to a local stub. It emits anonymous aggregate counts. Pass `--captured` to include parseable results with recognizable truncation markers. The checked-in results contain aggregates from the frozen development and holdout inputs. Reproduction on a different corpus yields its own totals. [Manifest format and dependencies](README.md) · [Aggregate results](positional_results.json)

```sh
NODE_PATH="$deps/node_modules" python benchmarks/code_mode_wrappers/positional.py manifest.jsonl
```
