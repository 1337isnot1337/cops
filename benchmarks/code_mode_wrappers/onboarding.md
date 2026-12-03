# Shorter onboarding for full shell receipts

The compact guide saved **428 normalized request tokens with named headers** and **1,579 with positional headers** over the original guide on 32 real Codex shell calls. Both guides produced the exact same shell result. These are measurements of a fixed tool sequence with a scripted loopback endpoint. Actual model adoption, task completion and provider billing remain unmeasured. [Source and optional guides](onboarding_recipes.py) · [Aggregate receipts](onboarding_results.json)

The compact guide uses the same JavaScript encoder as the original. It registers a literal async function with `String(...)` in an unused Code Mode slot and uses the same arguments for every call. The original recipe registers the quoted function source. Both retrieve the saved source from the caller-owned slot. The loopback provider supplies a fixed first call independently of shell output, including when the guide is fetched from the shell. A Node control confirmed the stored strings were identical for each encoder.

| Cost with o200k_base or cl100k_base | Named original | Named compact | Positional original | Positional compact |
| --- | ---: | ---: | ---: | ---: |
| Guide | 87 | 77 | 194 | 163 |
| Numeric lookup input + returned guide | 101 | 91 | 209 | 178 |
| First fixture shell call, including registration | 60 | 57 | 131 | 122 |
| Guide plus first shell call | 147 | 134 | 325 | 285 |

The numeric rows use `text((await tools.exec_command({cmd:"9"})).output)` or its `9 p` form. Both versions return their respective guide through the same isolated lookup fixture. The repository can print the candidate from `python benchmarks/code_mode_wrappers/onboarding_recipes.py frame`, or use `positional` as the argument. The repository path adds 11 named or 10 positional input tokens over the numeric form. Historical measurements and their `--tip` continue to use the frozen original. [Named replay](frame.py) · [Positional replay](positional.py)

## Fixed requests

The eight primary sessions used the pinned 32-file line-count workload. Four additional sessions repeated the comparison on reads of the first 32 lines per file. Each fresh client received the original or compact guide in the first user message (33 requests), or fetched it before starting (34 requests, line counts only). Both registered the guide in the cell with the first ordinary command. The request count is a property of the scheduled calls. The separate lookup adds one request even with the shorter guide. [Pinned workload and sandbox](frame_chain.py) · [Comparison driver](onboarding.py)

| Operations completed | 1 | 4 | 8 | 16 | 32 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Named guide, normalized tokens saved | 25 | 64 | 116 | 220 | 428 |
| Positional guide, normalized tokens saved | 91 | 235 | 427 | 811 | 1,579 |

Both encoders and both acquisition paths yielded the same savings at all five prefixes. The source-read confirmation matched every prefix. Each run checks the bodies and exit statuses against the pinned files. Normalization holds client-generated UUIDs, elapsed time and shell chunk IDs fixed. A rolling digest verifies every remaining non-treatment request field across each matched pair and prefix. Cost counts complete compact request fields and each generated JavaScript call once. Raw counts include varying UUIDs and timings; the result file retains both. The named raw result changed sign across repetitions. This limits practical conclusions from a change this small.

On o200k_base the 32-operation line-count run with the named guide in the initial message fell from 503,901 to 503,473 normalized tokens. With positional headers it fell from 503,561 to 501,982. The serialized guide field saves 9 named or 34 positional tokens on each of 33 appearances. The first call saves another 4 or 14 serialized tokens on 32 later appearances, plus 3 or 9 tokens when generated. With cold acquisition the guide first appears in the second request; it appears 33 times in all. Fetching either version separately instead of providing it at enrollment costs 16,286 additional o200k tokens named or 16,320 positional in this fixture. Those costs include another copy of the tool definitions and instructions. An unnecessary lookup or check can outweigh the shorter text.

## Reproduction

Use a standalone Linux Codex 0.173.0 release, bubblewrap, Python and tiktoken. The runner opens only an isolated loopback endpoint, checks the complete shell replies and discards raw request bodies when it exits. This example creates one of four line-count pairs. Run it with `frame` or `positional`, and `enrolled` or `cold`. The confirmation uses `read` with `enrolled`.

```sh
python benchmarks/code_mode_wrappers/onboarding.py "$release" count frame original enrolled > original.json
python benchmarks/code_mode_wrappers/onboarding.py "$release" count frame compact enrolled > compact.json
python benchmarks/code_mode_wrappers/onboarding.py --compare original.json compact.json
```

The checked-in receipt identifies the source digests and both tokenizer encodings. The shell fixture comes from revision `4d8ad4f`. The original guides are frozen at revision `7936c22`, including the named setup used by the historical transcript replay, the positional comparison, and the client trajectory. The low-level client boundary probe defaults to the same frozen encoder and accepts an explicitly selected literal with `--recipe`. Installed CLI lookups in `positional.py --lookups` intentionally measure the supplied executable, whose version matters. [Historical recipe source](onboarding_recipes.py) · [Client boundary probe](frame_probe.py)
