# Empty polls in agent coding sessions

Among 89,260 held-out Codex provider responses, 459 pairs of consecutive requests polled the same live shell session after the first poll returned empty. Only 24 pairs, across 13 sessions, had a confirmed noninteractive test, build, check or COPS job and no other observed shell process in flight. A 10-second wait at the first poll would have covered one silent successful completion. A 30-second wait covered that same completion and could have combined three additional pairs of silent polls while their processes continued running.

| Held-out measure | Top-level sessions | Spawned workers |
| --- | ---: | ---: |
| Sessions / distinct provider responses | 525 / 78,501 | 108 / 10,759 |
| Adjacent empty-then-same-poll pairs | 424 | 35 |
| Confirmed noninteractive, no observed concurrency, any command family | 209 | 24 |
| Confirmed build, test, check or COPS job pairs | 20 | 4 |
| Successful silent completion within 10s / 30s | 1 / 1 | 0 / 0 |
| Additional disjoint, fully silent intermediate pairs within 30s | 2 | 1 |
| Successful completions within 30s whose second poll delivered output | 7 | 2 |

The four qualifying second requests at 30 seconds used **397,339 reported provider tokens**, comprising 395,264 cached input, 1,363 uncached input, and 712 output. The completion alone accounted for 151,296 cached input, 279 uncached input and 45 output. Changing a wait also changes the context and timing of subsequent decisions. These recorded receipts quantify exposure. A new task could realize a different saving.

**The caller controls the wait.** The one direct COPS command was an ordinary job watch. The client requested 1,000ms for its first poll, waited about 5,001ms, then requested 20,000ms. The job finished 11.425 seconds after the first poll started. The second poll delivered output, placing it among the nine output-bearing completions outside the silent result. COPS already waits internally for the requested job state until its deadline. The agent can choose a longer existing shell yield when it expects a build to take longer. [Deterministic client check on an earlier wheel repair](../wheel_request_review/README.md)

## How the pairs were identified

We fixed the screen before counting and used two historical session manifests. None contained any of the four earlier wheel trial thread IDs. The development set had 80 top-level sessions and 13,729 distinct provider responses. Its two adjacent pairs lacked confirmed launch provenance.

Both held-out responses in a pair had to contain one empty-input poll and its matching return, on the same numeric shell session, thread and turn, with a distinct provider response ID and monotonic usage matching the provider's recorded usage. The first result had to identify a running process and contain exactly zero output. We excluded steering, compaction, failed probes, other actions, and ambiguous wrappers. The provider's owning thread ID resolved five candidate pairs in 55 worker files with copied parent metadata. An independent full-record check of the 47 distinct responses making up the 24 identified build and job pairs verified a single tool call, one result, and a matching usage record in each.

We matched launch arguments and the process interval to establish noninteractive operation. Three pairs involved confirmed interactive PTYs and 66 lacked sufficient launch provenance. Another observed shell process overlapped 164 pairs; these exclusions can overlap. Work on unrelated threads or external services can remain invisible. We counted a completion only when the second poll exited successfully with no output and the process completion timestamp preceded the proposed deadline by at least 50ms. Both waits had to be explicit and the actual first wait had to be shorter than the proposed one. A still-running merge required both empty results to finish within that deadline. Each counted merge used distinct responses. The nine output-bearing completions remain recorded separately because returning new output can be productive.

The study used existing records and made no provider calls. Public artifacts contain aggregate counts only. Verify the shipped arithmetic with `python benchmarks/completion_polling/check.py`. [Panel counts, exclusions and usage](results.json)
