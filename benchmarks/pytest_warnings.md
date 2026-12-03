# One optional warning example

With the COPS pytest wheel installed, `COPS_PYTEST=warnings` includes the first warning headline on a successful piped run. The example is capped at 160 characters. The existing log path retrieves all warning reports, their source locations and additional lines. `COPS_PYTEST=1` keeps its shorter count and log path. Pytest's `--disable-warnings` suppresses the example in either mode.

In the packaging benchmark one agent received a count of six warnings, ran two of its passing test selections again with plugin autoload disabled, and read the last eight lines of its separately redirected stock output. That read showed a pytest deprecation warning about passing a non-Collection iterable to `parametrize`, the affected test and the elapsed summary. The other COPS agent completed the task with compact reporting throughout. Neither agent opened a COPS warning log. [Four fresh agents and their grades](packaging_ordinary/README.md)

## Replay of the actual test selections

We replayed the first agent's submitted stage-one source on a clean copy of the packaging 24.2 fixture. All three configurations selected the same test node IDs and passed. Tokens use o200k_base on command stdout. The shell invocation is identical across configurations when the environment sets the reporter mode.

| Selection | Stock pytest | COPS counts | COPS with warning example |
|---|---:|---:|---:|
| Focused suite, 7,514 passed | 755 | 4 | 4 |
| Full suite, 26,924 passed with six warnings | 3,457 | 21 | 43 |

The warning example returned the same category and first-line explanation visible in the stock report. Random temporary filenames account for two tokens of the observed 22-token difference. Holding the filename fixed, the headline cost 20 tokens. The model can still use the log for individual locations, additional warnings or the original elapsed-time summary. The replay measured the reporter output. It did not measure whether the extra information changes an agent's next decision.

The four packaging agents produced four eligible compact warning results. An always-on headline would add 80 tokens across the four tool results and about 1,080–1,200 repeated input tokens along the same request histories, depending on when the clients delivered the results. In a separate set of 36 completed earlier sessions, 44 eligible warning results came from the same dotenv fixture. None led to an observed warning-log read or a repeat of the same test selection before the next edit. The optional setting gives an operator control over that cost.
