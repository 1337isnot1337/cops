# What 32 repeated shell calls cost on the wire

In a source-reading loop, the named frame saved **10,775 tokens** by call 32. On 32 one-line file counts it cost **3,592 extra**. These numbers sum a tokenization of the actual client request fields and generated tool calls under a fixed trajectory. Each framed session sent its guide again in every subsequent request. All three sessions also sent earlier tool calls and results again. [Aggregate receipts](chain_results.json)

Fresh Linux Codex 0.173.0 clients used a local scripted provider, an empty credential store and identical shell permissions. Each session made 32 real shell calls on the first 32 eligible implementation files in Git order at the pinned revision. One task counted lines with `wc -l`. The other read each file’s first 32 lines with `head -32`. Each result matched the expected source bytes and exit status. The stock session emitted the full tool object. The two treatment sessions received the original `9` or `9 p` guide once in the initial user message and registered it while issuing the first command. No extra discovery step was charged. [Source pin](https://github.com/1337isnot1337/cops/tree/4d8ad4f4e45316210498abcdb9a6a767ada5814d) · [Client control](frame_chain.py) The shorter guides have a separate paired measurement. [Onboarding comparison](onboarding.md)

| Shell calls completed | File counts, named | File counts, positional | Source reads, named | Source reads, positional |
| ---: | ---: | ---: | ---: | ---: |
| 1 | −275 | −648 | −244 | −617 |
| 4 | −680 | −1,530 | −433 | −1,283 |
| 8 | −1,192 | −2,496 | −281 | −1,585 |
| 16 | −2,120 | −3,708 | +1,286 | −302 |
| 32 | −3,592 | −3,252 | **+10,775** | **+11,115** |

Positive numbers mean fewer tokens than stock. Each prefix includes the initial request, the request receiving the last specified result and each generated shell call once. The normalized full-request totals for 32 file counts were 500,309 stock, 503,901 named and 503,561 positional. For 32 source reads they were 669,800, 659,025 and 658,685. The delivered guide alone appeared in 33 requests, costing 2,871 literal tokens for named headers or 6,402 for positional headers.

The table uses `o200k_base` on compact JSON of the client’s model input fields. Session-specific message IDs, result IDs, chunk IDs and elapsed times were normalized symmetrically. Generated JS was counted once, then counted as input each time the client sent it back. A cumulative hash matched across all three arms at every reported prefix after replacing the guide, validated call and validated result with common values. The raw wire totals are also in the receipt.

Counting the changing text directly gives a second estimate. This prices the guide, JavaScript and delivered result text at each appearance without charging their JSON transport escapes. It gives 16,079 and 17,546 fewer tokens for the two source-reading arms, and 2,739 and 1,221 extra on the counts. Both measures agree on the direction for all four 32-call comparisons. Neither measure includes provider-specific billing or adaptive decisions. Elapsed time per 33-request local session was 10.1–10.9 seconds; actual model inference was absent.

## Reproduce

Use the source checkout with the pinned Git object, a Linux standalone Codex release, bubblewrap, Git and Python with `tiktoken`. The script accepts `count` or `read` and `stock`, `frame` or `positional`. Request bodies stay in the temporary fixture. Each run prints only aggregate counts, hashes and elapsed time.

```sh
python benchmarks/code_mode_wrappers/frame_chain.py /path/to/release read frame
```
