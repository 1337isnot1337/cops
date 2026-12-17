# Compact full shell results

Run `9` or `c frame` for the current 77-token Codex Code Mode guide. The historical replay below measures its original 87-token onboarding text. Both register the same encoder. [Measured guide change](onboarding.md) An agent registers a literal function in an unused Code Mode slot and reuses it for ordinary shell calls. Keep the original argument object, including intentional limits. The first line of a complete reply holds every metadata field as JSON. The text after its first newline is the exact shell output, including trailing newlines. A running process keeps its session ID, and a completed process keeps its exit code. [Native and portable guide source](../../src/cops_frame.py)

For example, once the recipe has been registered in slot `x`, a subsequent cell can use

```js
await eval(load("x"))({cmd:"git status --short"})
```

The evaluated value is the fixed function the agent registered. Shell output is data. Registering and invoking the function in the same cell avoids a separate model step. A separate lookup to learn the recipe can add a provider step.

## Historical cost

The baseline is concise JavaScript for one full result, including explicit JSON serialization where the original call requested it. Costs sum the JavaScript input field and the emitted result text. Both forms use the same shell arguments. The stored form pays setup on its first eligible call in each session. If the storage key already appears in a session, or a dynamic key could conflict, that session uses the baseline. Tool protocol, provider serialization, cache billing and future model decisions are outside these counts. [Replay implementation](frame.py) · [Aggregate receipts](frame_results.json)

| Marker-screened replay | Calls | Concise input + result | Framed input + result | Saved, o200k | Saved, cl100k |
| --- | ---: | ---: | ---: | ---: | ---: |
| Development | 2,849 | 1,953,880 | 1,929,413 | 24,467 | 23,545 |
| File-disjoint holdout | 12,091 | 10,194,045 | 9,945,116 | **248,929** | **240,941** |

Of 13,300 completed full-result wrappers on the holdout, 11 lacked a verifiable rendered object. Another 1,198 included a truncation marker or mentioned truncation in the returned text. Their alternative outputs cannot be priced from the surviving record alone. A permissive replay of all 13,289 parseable objects produced 337,270 fewer o200k tokens. Parsing succeeds even for some corrupted or shortened returns. The table excludes that ambiguous group. For 7,382 retained replies a unique completed command independently confirmed the exit code and output. Those calls contributed 231,744 of the 248,929 tokens in the strict replay. The remaining calls include ongoing processes. [Client boundary controls](frame_wire.json)

The holdout had 10,200 cheaper calls, 274 more expensive calls and 1,617 ties, including 1,616 calls in sessions with storage conflicts. Charging the complete 87-token guide once to each of the 384 participating sessions leaves 215,521 tokens saved. The original cold lookup using `text((await tools.exec_command({cmd:"9"})).output)` cost 101 tokens for the input plus guide text. Charging that to the same 384 sessions leaves **210,145** before any extra provider-step cost. Repeating the guide in all 88,046 verified provider receipts would instead *add* 7,411,073 tokens. This recipe is available on demand.

## What the model actually receives

Real Linux Codex 0.172.0 and 0.173.0 clients sent synthetic shell results to a local scripted endpoint with empty profiles. The ordinary and framed representations reused the same shell result object. The receiver inspected the actual provider request. [Probe](frame_probe.py) · [15-case receipt](frame_wire.json)

A separate 32-call control priced each prior call, result and guide every time the client sent it. Source reads saved tokens. One-line counts cost more in both framed arms. [Cumulative input cost](chain.md)

| Shell output in the quoted-line fixture | Ordinary full result | Metadata plus raw output |
| --- | --- | --- |
| 33,600 bytes, default outer limit | Complete, 18,033 o200k tokens | Complete, 15,630 |
| 39,480 bytes, default outer limit | Clipped, 18,194 | Complete, 18,362 |
| 67,200 bytes, default outer limit | Clipped | Clipped |
| Large live output, eight-token outer limit | Session ID lost | Session ID lost |

At 39,480 bytes the extra 168 tokens bought the missing output. At a raised outer limit, ordinary JSON could still parse with a truncation marker inside stdout. Sending metadata and stdout in separate text blocks also allowed the client to combine and clip both blocks. A caller that needs a live job handle across a deliberately tiny output budget can retain the handle in Code Mode before emitting the result.

The isolated Node rendering control checked 21 round trips and propagation of a transport exception. In one 12-batch rotating run, serializing and materializing 4 KiB took a median of 29.7 µs for the ordinary object and 8.0 µs for the frame. At 64 KiB the medians were 392.9 and 81.1 µs. Empty output took 4.7 and 4.9 µs. These timings cover rendering in the fixture. They exclude the shell process and model latency.

## Reproduce

The replay uses the same Codex manifest, Python `tiktoken`, Node and Acorn setup as the surrounding study. The client probe uses bubblewrap and an installed standalone Codex release. The `9` lookup needs only the built COPS CLI.

```sh
python benchmarks/code_mode_wrappers/frame.py --check
python benchmarks/code_mode_wrappers/frame.py manifest.jsonl
python benchmarks/code_mode_wrappers/frame_probe.py /path/to/installed/release
```
