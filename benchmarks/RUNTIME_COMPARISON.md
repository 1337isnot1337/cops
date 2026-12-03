# Runtime and onboarding comparison

Four fresh agent sessions implemented the same three-stage change in a pinned python-dotenv repository. Each agent added an atomic batch rename to the API and CLI, implemented a source-line preview, and added a multi-file CI check. A conversation carried its code and context across all stages. Each row represents one session. [Task and offline grader](dotenv_lifecycle/README.md)

## Live model sessions

| Configuration | Provider tokens including practice | Active seconds including practice | Scored provider tokens | Scored seconds | Scored model requests | Tool calls | Shell commands written | Scored cops calls | Milestones passing |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Ordinary shell | 700,928 | 361.9 | 679,448 | 355.8 | 22 | 41 | 49 | 0 | 3/3 |
| v0.4.0 available | 1,120,476 | 435.6 | 1,098,997 | 430.2 | 29 | 42 | 47 | 0 | 3/3 |
| Candidate available | 880,785 | 330.7 | 859,305 | 325.4 | 28 | 36 | 42 | 0 | 3/3 |
| Candidate after 26/27 practice | 1,062,527 | 338.6 | 1,030,288 | 330.0 | 29 | 31 | 72 | 0 | 3/3 |

Provider tokens sum input and output over every request. Cached input is included each time the provider reports it. The time totals sum model turns and their tools. Grading ran separately. A recorded shell command position can be part of a batched shell call.

| Scored token component | Cached input | Uncached input | Output |
| --- | ---: | ---: | ---: |
| Ordinary shell | 597,504 | 66,158 | 15,786 |
| v0.4.0 available | 1,001,344 | 79,285 | 18,368 |
| Candidate available | 793,600 | 51,857 | 13,848 |
| Candidate after 26/27 practice | 935,040 | 80,896 | 14,352 |

The unpracticed candidate incurred 179,857 more scored provider tokens than ordinary shell. Cached input grew by 196,096, while uncached input fell by 14,301 and output fell by 1,938. It made 28 model requests versus 22.

The candidate used fewer tokens per request in every stage. Using stage-specific candidate averages, the six extra requests account for 230,272 tokens, offset by 50,415 saved on request size. This decomposition is arithmetic on observed trajectories. First-scored input was 11,201 tokens for shell and 11,160 for the candidate. The four filesystem permissions added by the old treatment and the short initial hint provide little explanation for a deficit this large. [Recompute the decomposition](request_costs.py)

| Stage | Requests, shell → candidate | Mean tokens per request, shell → candidate | Token difference |
| --- | ---: | ---: | ---: |
| API and CLI | 11 → 11 | 22,717 → 20,217 | −27,506 |
| Source-line preview | 5 → 7 | 34,179 → 30,621 | +43,448 |
| Multi-file CI | 6 → 10 | 43,110 → 42,258 | +163,915 |

The final stage accounted for 91% of the net token difference. All three agents with cops available implemented manifest parsing in `dotenv.cli`, which already defines Click commands called `list` and `set`. The unpracticed candidate invoked those commands while trying to use Python's built-ins. Its first suite reported 13 failures. After the first fix the suite reported 12, and the next fix passed. The practiced agent also took two fixes. The ordinary-shell agent put parsing in `dotenv.main` and passed its first CI suite. These runs varied in implementation and debugging work even though all ultimately passed. The experiment does not establish that installing cops caused the difference in code choices.

The initial pair ran v0.4.0 then candidate 537a776. Both agents practiced the same three older source operations on a throwaway file. Their first scored prompt supplied an optional, version-appropriate hint. Neither agent used cops after practice. The ordinary-shell extension ran third, with equivalent shell practice, the identical release briefs, and an ordinary-shell hint. The different model trajectories make attribution to the CLI impossible in these three sessions.

The exploratory fourth session was registered after observing zero scored usage in the first pair. It received the same candidate hint and practiced a definition lookup and a passing pytest run instead of the older inventory exercise. It successfully ran both operations during practice. It also chose ordinary tools throughout scored work. The runs used gpt-6.2-sol at low effort, seed 5301 and a 900-second budget per scored stage. They ran serially on a shared Linux host. The final release also includes a later symbol-startup optimization. [Per-stage measurements, independent tests and added regressions](results/runtime-lifecycle.json)

All twelve snapshots passed their independent checks. The grading suites have 187, 201, and 221 checks respectively, including the original 149 compatibility tests at every stage. The public runner supports reversing the arm order and refuses to overwrite an earlier run. [Reproduction instructions](dotenv_lifecycle/README.md)

The agents ran ordinary pytest 22 times during scored work. All 22 used `-q`, and 14 also used `--tb=short`. The 17 passing runs returned 6,445 recorded output tokens, of which 221 were the final status lines. Five failures returned 35,313 tokens. These counts describe the app-server recording. Tool-output truncation can reduce what the model actually received. For source inspection, 30 of 36 source-reading shell calls already batched multiple reads. [Aggregated shell observations](results/runtime-lifecycle.json)

## When the commands are used

A fixed replay retrieved the same source definitions and ran the same test selections on two retained project snapshots. The old route reused one definition inventory per file and received exact line bounds. The new route grouped known names in a single lookup. Both routes paid to recover an oversized function.

| Workload | Shell commands, old → new | Command and output tokens, old → new | Process seconds, old → new |
| --- | ---: | ---: | ---: |
| Definition bodies | 56 → 24 | 15,809 → 13,305 | 0.54 → 2.23 |
| Pytest counts and representative failures | 8 → 8 | 10,811 → 837 | 9.07 → 9.17 |
| Combined | **64 → 32** | **26,620 → 14,142** | **9.61 → 11.41** |

The replay counts the scripts and returned text with `o200k_base`. A separate check required every line of the failing run. Reading both saved logs increased the combined cost from 10,556 tokens with direct pytest to 11,229 with the wrapper. Use direct pytest for that requirement. For a known line range, three `sed` queries returned four verified definitions in 676 tokens. ID 27 took 677. Discovering the bounds first with ID 111 and then using ID 11 took 1,287. [Replay counts](results/runtime-replay.json) · [Individual command measurements](results/runtime-operation-costs.json)

## Native startup

Across 120 paired fresh launches per operation and version, loading OpenSSL on the first hash operation reduced median latency for IDs 8, 11 and 123 from 2.47–2.51 ms to 1.17–1.18 ms. ID 111 went from 5.91 to 4.50 ms. Hashing 49 bytes went from 4.04 to 4.16 ms, and 16 MiB from 20.51 to 20.65 ms. Stdout, stderr and exit status matched in all measured pairs. In a subsequent 12-sample interleaved check, bypassing general Python CLI initialization reduced one plain ID 27 lookup from 81.6 to 42.5 ms. Source parsing still uses CPython. [Medians and p95s](results/runtime-operation-costs.json) · [Native startup comparator](startup.py)
