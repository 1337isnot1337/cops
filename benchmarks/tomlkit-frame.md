# What a smaller shell result bought in four fresh coding sessions

All four agents passed the same first TOMLKit milestone. Returning shell metadata and stdout on separate lines reduced visible tool text by **1,127 tokens (7.8%)** across the two treatment runs. The provider counted **18,276 more tokens (5.6%)** and the agents took **20.6 seconds longer** to reach that checkpoint. Both treatment agents registered and used the helper in their first shell call. [Per-attempt receipt and grades](results/tomlkit-frame-live.json)

| First milestone | Provider tokens | Model responses | Shell starts | Visible tool text¹ | Seconds |
| --- | ---: | ---: | ---: | ---: | ---: |
| Pair 1 ordinary | 142,524 | 9 | 7 | 7,396 | 58.2 |
| Pair 1 COPS | 202,500 | 12 | 12 | 7,063 | 89.5 |
| Pair 2 COPS | 141,493 | 9 | 10 | 6,168 | 68.0 |
| Pair 2 ordinary | 183,193 | 11 | 8 | 6,962 | 78.7 |

¹ Measured once per actual model-visible tool return using `o200k_base`, including the outer status and edit replies. Provider totals include input on every request, cached input and generated output.

**Why the token counts diverged.** In pair 1, the treatment used three more responses and paid a higher average per response. Its 333-token reduction in returned text accompanied a 59,976-token increase overall. In pair 2 the treatment used two fewer responses and paid a lower average per response, saving 41,700 overall. Pooled across the matched checkpoints, input grew by 17,980 tokens, including 4,736 additional cached input tokens. Generated output grew by 296. These receipts show how the difference accumulates. Two independent pairs cannot establish whether the guide caused the agents to choose different actions.

## Three-stage attempts

Each session used the same three maintenance briefs, one continuing conversation, and a fresh checkout at the same TOMLKit revision. The only intervention was the original 87-token named COPS guide in the first treatment brief. Each attempt stopped after crossing the registered one-million-token observation limit. The last observed provider response can overshoot. Every attempt is included. [Preregistered protocol and acceptance panels](frame_tomlkit/README.md) · [Exact enrollment source](https://github.com/1337isnot1337/cops/tree/9d38e8b4fd4df8bc25e3e547e72630bc9e424d41/benchmarks/frame_tomlkit)

| Attempt | Observed tokens | Model responses | Shell starts | Seconds | Last milestone reached |
| --- | ---: | ---: | ---: | ---: | --- |
| 1 ordinary | 1,051,579 | 31 | 26 | 364.1 | 2, unfinished |
| 1 COPS | 1,040,162 | 31 | 31 | 326.3 | 2, unfinished |
| 2 COPS | 1,015,049 | 30 | 38 | 343.0 | 3, unfinished |
| 2 ordinary | 1,021,962 | 31 | 27 | 392.1 | 2, unfinished |

**Tokens per correct three-stage task is undefined in both arms.** Each first milestone passed 1,422 upstream tests, 12 pinned regressions and two independent cases. The second COPS attempt also submitted milestone two. It passed the baseline, four independent cases and 13 of 14 pinned regressions. The remaining regression required the upstream byte order of two table sections. An isolated replay recovered the same decoded TOML and section contents. All five submitted checkpoints received full independent blind credit for their authored tests.

Ordinary tooling used 2,073,541 observed tokens in 756.1 seconds across its two capped attempts. Framing used 2,055,211 in 669.3 seconds. Uncached input plus generated output rose from 118,085 to 151,083. The cap and different milestones reached limit what these totals say about time or cost for equivalent work.

## Measuring the encoding on identical output

Both treatment agents used the helper. Their 50 outer returns carrying recognized frames contained 69 individual framed shell results. Reconstructing those same results as ordinary full JSON objects priced them at 81,948 tokens versus 72,906 framed, saving **9,042 (11.0%)** on one exposure. For 63 components an independent terminal record also matched output and exit status. Ordinary agents frequently returned only stdout. Such calls already omit the metadata, so they fall outside the full-object comparison.

The guide remains an on-demand lookup. A later, shorter version saved 428 normalized request tokens on a controlled 32-call fixed sequence. The four enrolled agents here used the original guide. [Onboarding comparison](code_mode_wrappers/onboarding.md)
