# Stock pytest and installed COPS on a three-stage wheel release

Four independent coding sessions performed the same unpack, pack and retag
milestones on wheel 0.45.1. Each included public APIs, CLI changes, documentation
and regression tests. The checkout included three seeded defects. Its upstream
pytest configuration, including `-rsfE`, was byte-for-byte original. Both groups
used the identical [stage briefs and independent grading criteria](../wheel_tuple/README.md).

The stock group had ordinary pytest and no COPS package, commands or environment
switch. The COPS group used the pytest reporter built from commit
`b9b20faeb4e5dff79726ab12af4ad25f50a2b479`, installed from its wheel using pip
and enabled with `COPS_PYTEST=1`. The model got its normal shell and edit tools,
no special commands, no onboarding and no suggestion to use `-q`. Both groups
used `PYTHONPATH=/work/src` to import their checkout. A neutral observation
plugin counted actual pytest invocations in both groups.

Before using the provider, normal piped pytest, quiet pytest, a failing CLI
subprocess, project-requested skip details and explicit skip reporting were
checked in each runtime. Only COPS auto-discovered the installed pytest11 entry
point. Skip reasons and exit statuses were preserved in both groups. A real
client pointed at a local mock produced identical first-request contents and
tool schemas after excluding message IDs. The genuine provider can still report
slightly different first-request token counts across independent sessions.

## Observed results

**COPS used 2.21% fewer total provider tokens per correct release** across
these two pairs. The first pair saved 10.35% and the second used 7.28% more.
Mean wall time was 227.95 seconds on stock pytest and 231.51 seconds with
COPS. All four agents passed all three milestones. The final grade for each
included 15 independent behavior cases, three immutable CLI regressions and
33 original library tests. All four attempts have complete usage receipts.

![Provider tokens and wall time for the two pairs. COPS used fewer tokens and finished sooner in pair one. Both measures rose in pair two.](pairs.svg)

| Enrolled session | Provider tokens | Cached input | Uncached input | Output | Requests | Written commands | Seconds |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 stock | 546,989 | 484,224 | 53,822 | 8,943 | 24 | 65 | 229.15 |
| 1 COPS | 490,384 | 446,848 | 35,130 | 8,406 | 21 | 45 | 221.77 |
| 2 COPS | 503,503 | 454,656 | 39,796 | 9,051 | 22 | 42 | 241.25 |
| 2 stock | 469,354 | 409,600 | 50,851 | 8,903 | 20 | 47 | 226.75 |

| Pooled across two complete releases each | Stock pytest | Installed COPS |
| --- | ---: | ---: |
| Provider tokens per correct release | 508,171.5 | 496,943.5 |
| Total provider tokens | 1,016,343 | 993,887 |
| Uncached input | 104,673 | 74,926 |
| Cached input | 893,824 | 901,504 |
| Output | 17,846 | 17,457 |
| Provider requests | 44 | 43 |
| Tool calls / shell calls / written commands | 62 / 36 / 112 | 74 / 39 / 87 |
| Pytest shell output, local tokens | 3,312 | 205 |
| All shell output, local tokens | 28,324 | 27,193 |

Each arm ran pytest ten times. COPS compacted all ten outputs, including six
with ordinary default verbosity and four with `-q`. Each group had one repeated
test selection. Four stock selections and three COPS selections returned failures.
There were zero full-log recoveries. The test output seen by agents shrank 93.81%.
Selections and outcomes varied according to each agent's work.

The 29,747-token saving in uncached input was partly offset by 7,680 additional
cached input tokens. COPS saved 389 output tokens. The first request measured
10,639 tokens on both sides of pair one and 10,640 on both sides of pair two.
With two pairs and opposite signs, the pooled number describes this workload;
it cannot establish the long-run size or direction of an end-to-end effect.
[Per-stage provider, test and grade receipts](results.json)

### Where the requests went

In pair two, both additional COPS requests occurred during unpacking. One received the result of a 4.8-second test without starting a new command or edit. A no-provider replay with the real client changed the initial wait from one second to ten and eliminated one request while returning the same tests and failures. [Request-by-request audit](../wheel_request_review/README.md)

Replaying the exact commands under both reporters gives different estimates depending on how long the tool output stays in the conversation. Counting each smaller result once saves 2,976 tokens on the stock trajectories or 1,614 on the COPS trajectories. Counting it at every later model request gives 34,289 or 16,534 respectively. The provider receipts establish the observed 22,456-token saving across both pairs. [Retention assumptions and command receipts](../wheel_payload/README.md)

Reads of source or tests accounted for 47,043 of 55,517 shell-output tokens, including other outputs in the same calls. Replaying those commands with the existing source reader saved 5,702 command-and-output tokens. Retrieving every omitted span instead cost 249 extra. None of the agents invoked the reader during the task. [Read and recovery measurements](../WHEEL_SOURCE_READS.md)

## Reproduction

Use the wheel sdist and requirements from the [wheel trial](../wheel_tuple/README.md).
Also install pip and setuptools in the local benchmark environment for building
the optional, pinned COPS wheel. The COPS build and install run offline in a
private directory. The enrolled harness commit was `6885175`; the merged harness
also supports existing COPS experiments. Host-level provider credentials stay
in the original login location. Keep raw events and submitted trees private.

```sh
python benchmarks/wheel_ordinary.py prepare --fixture "$FIXTURE" --archive "$ARCHIVE"
python benchmarks/wheel_ordinary.py plan --fixture "$FIXTURE" --out "$OUT"
python benchmarks/wheel_ordinary_probe.py --root "$OUT" --fixture "$FIXTURE" --original "$ORIGINAL" --out "$PROBES"
python benchmarks/wheel_ordinary_schema.py --root "$OUT" --fixture "$FIXTURE" --out "$SCHEMA"
python benchmarks/wheel_ordinary.py check --fixture "$FIXTURE" --out "$OUT"
taskset -c 0-3 python benchmarks/wheel_ordinary.py run --fixture "$FIXTURE" --out "$OUT"
python benchmarks/wheel_ordinary_report.py --root "$OUT" --original "$ORIGINAL" --grades "$OUT/grades" --out "$OUT/report.json"
python benchmarks/wheel_ordinary_outputs.py --root "$OUT" --canary "$PROBES/summary.json" --schema "$SCHEMA/summary.json" --out results.json
```

The four sessions were enrolled before the first provider call in shell/COPS,
COPS/shell order and ran serially under a persistent service. Release success
requires passing all three saved milestones. Tokens per correct release divide all enrolled provider input (including cached
tokens) and output by the count of complete releases passing every milestone.
Command output sizes use the local `o200k_base` tokenizer. A shell item containing
pytest can also contain adjacent commands. Each milestone was graded against
upstream library tests with original project configuration, immutable CLI
regressions, and independently generated wheels. The checker also checked
for changed tests and runnable examples.
