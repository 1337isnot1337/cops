# Collecting two active test results in one request

The first packaging COPS session used 36 model responses to the stock session's 30. Across all four sessions, one interval qualified for collecting two outstanding checks together. The two processes were already running. Both finished before the next new command began, with no intervening edit. The paid cost attributable to this choice remains unknown. [Original study](../packaging_ordinary/README.md) · [Aggregate evidence](results.json)

## What the agent could know

In milestone 1, COPS started the full suite during request 6 and the focused suite during request 8. At the end of request 8 both process IDs existed and neither had exited. The full suite finished 1.410 seconds later, in request interval 9. The focused suite finished 4.668 seconds after the same boundary, before a fresh verification command started in interval 10. Waiting on either handle supplied no input to the other. The second interval also launched new work and must be retained.

| First COPS session | Cached input | Uncached input | Output | Total measured tokens |
| --- | ---: | ---: | ---: | ---: |
| Stage 1, interval 9 | 17,536 | 207 | 56 | 17,799 |
| Stage 1, interval 10 | 17,536 | 857 | 60 | 18,453 |

The ephemeral client recorded command starts, completions and provider usage. It did not record the literal poll calls, their requested wait times, or whether a model would choose to combine them. These historical tokens are observations. The number saved by a different paid trajectory is unknown.

When an agent needs *both* terminal results and already has both independent noninteractive handles, it can send one Code Mode call. The output array preserves handle order. Each successful wait returns its full result. A rejected wait returns its own error text. If a wait yields a still-running handle, preserve its partial output and resume that handle when needed.

```js
text(await Promise.all([12345,67890].map(session_id=>tools.write_stdin({session_id,chars:"",yield_time_ms:10000}).catch(String))))
```

For those example IDs and timeout, the complete combined input costs 36 o200k tokens versus 46 for two independent full-result cells. The cl100k counts are 35 versus 44. In the fixed two-result example, adding the JSON array costs one output token in both encodings. Transport metadata and model deliberation are outside this comparison. The existing wheel study tested a longer wait for a *single* active command. The empty-poll study required repeated idle polls of the *same* handle. [Wheel wait study](../wheel_request_review/README.md) · [Empty-poll study](../completion_polling/README.md)

## Boundaries on grouping

The stage counts for stock and COPS in Pair 1 were 9/16, 7/9 and 14/11. Read-only commands in adjacent intervals can still depend on the previous result.

| COPS stage and intervals | Observed total tokens | Evidence and whole-request credit |
| --- | ---: | --- |
| 1 · 1–3 | 10,661 / 10,908 / 12,926 | The first listing supplied exact paths. The entire documentation file and the first 30 lines of the corresponding test file were independently readable after that. The third interval also read an implementation range and full configuration following a configuration search. Zero whole requests. |
| 1 · 6–8 | 16,082 / 16,772 / 17,686 | Missing Sphinx support prompted a different doctest command. One focused test path first appeared in interval 8. Zero. |
| 1 · 10–11 | 18,453 / 18,765 | Two plain pytest verification runs overlapped. The focused plain run emitted progress before the broad plain run redirected stdout to a new file. The redirection decision could depend on that output. Zero. |
| 1 · 12–15 | 18,927 / 19,372 / 19,468 / 19,632 | Progress tails contained different percentages and the final tail showed completion. Interval 13 supplied no recorded launch, terminal result or literal poll call. Zero. |
| 2 · 5–6 | 23,997 / 24,210 | Width checking reported line 117, length 90. The next interval inspected the numbered test source and a live pytest log. Zero. |
| 3 · 1–2 | 26,366 / 27,935 | The later read added a configuration path absent from earlier recorded commands and outputs, plus a new implementation range. Zero. |
| 3 · 5–6 | 31,427 / 31,939 | The documentation example could run after the agent authored it. The same follow-up also read the running suite's log. Zero. |
| 3 · 8–10 | 33,489 / 33,855 / 34,167 | Coverage and the full suite already ran concurrently. Interval 9 also read about 28% progress and checked the checkout. Interval 10 read the final result. Zero. |

The existing native reader can retrieve the two independently known fragments with `r docs/markers.rst tests/test_markers.py 1 30`. At the pristine pinned checkout it returned all 4,559 original bytes. This spelling costs one more shell-command token than the two original read fragments in either tokenizer. A missing first operand exits 1 before the reader reaches the second. The original compound shell commands included other operations and statuses. The study gives this substitution no token or request benefit. [Native reader study](../SOURCE_READS.md)

## Reproduce

The source-read comparison uses Python with `tiktoken` and the native reader built by `make build/cops-read`. The receipt audit uses the Python standard library.

Use the original first COPS milestone snapshot, the prepared packaging COPS runtime, and the pristine upstream checkout for the read control. The replay uses a temporary empty Codex profile, the real client and a loopback scripted Responses server. It copies the source into a separate workspace for each mode. Both modes launch the same two ordinary pytest commands with the same shell permissions and collect both actual terminal receipts. The scripted server's token fields are placeholders.

```sh
python benchmarks/packaging_rounds/audit.py "$submissions"
python benchmarks/packaging_rounds/source_reads.py "$prepared/pristine" build/cops-read
python benchmarks/packaging_rounds/replay.py --snapshot "$submissions/1-cops/milestone-1" --runtime "$prepared/runtime/cops" --out "$new_private_dir"
```

The compact joint wait took four scripted requests, including finish, versus five for separate waits. Both collected the same 26,924 and 7,514 node sets and returned exits 0/0, the six warnings and a full-log pointer. Failure controls returned distinct exits 7/4 in handle order. A separate real-client control rejected an intentionally invalid handle while preserving its sibling’s exit 7. The recorded local wall times were 84.94 and 78.53 seconds for the successful pair and 2.45 and 2.35 seconds for the controls, separate then joint. Host load varied and each mode ran once.

Two earlier single-wait smoke attempts at 30 and 60 seconds returned a still-running shell. The final protocol used 90 seconds in both modes and retained any intermediate output. A bounded wait can expire. The caller owns its timeout and must inspect the returned handle. No installed command, global instruction or permission setting changed.
