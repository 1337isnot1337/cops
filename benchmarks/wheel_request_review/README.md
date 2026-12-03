# Where two extra wheel requests went

The second matched COPS release used 22 provider requests and 503,503 tokens.
Stock pytest used 20 requests and 469,354 tokens. Both passed all three independent
grades. **The full two-request excess occurred during unpacking.** Packing and
retagging each used six requests on both sides. [Original study](../wheel_ordinary/README.md)

| Milestone | Stock requests | COPS requests | COPS minus stock provider tokens |
| --- | ---: | ---: | ---: |
| Unpack | 8 | 10 | +40,385 |
| Pack | 6 | 6 | −2,813 |
| Retag | 6 | 6 | −3,423 |

Both agents spent the first three requests inspecting the checkout. The stock
agent first ran the broad CLI suite, inspected the failing pack tests, and then
combined a test edit, example, focused suite and clean-HEAD comparison in one
request interval. COPS first ran the four focused tests, launched the broader
suite in request 7, received its result in request 8, checked untouched HEAD in
request 9 and reported in request 10. The documentation and checkout-import
corrections in requests 4–6 changed the deliverable. The HEAD checks established
that the pack failures predated the unpack edits.

**Wait for short checks within the same tool call.** COPS request 8 spanned the
completion of a 4.8-second test and a progress message, with zero new shell
commands or edits. The first stock session had a similar completion-only interval
after a 3.0-second test. Those intervals carried 18,874 and 15,482 measured
provider tokens. An independent earlier wheel cohort had two more such intervals
at 3.2 and 2.9 seconds, one of which returned passing tests. Three other completions
in the current cohort shared a receipt with fresh commands or edits; counting
all outstanding commands as wasted requests would misclassify productive work.

A real Codex client using a local mock ran the same 49 tests, including the same
two failures, under each renderer. A one-second initial shell yield produced
three mock requests for launch, poll and finish. A ten-second yield produced two
for launch and finish. The tests took 5.56–5.72 seconds. A ten-second yield returns
as soon as the check finishes. For a short test whose result is needed next,
keeping it in the current tool call offers a concrete way to avoid a separate
model poll. The historical trace lacks the original shell-wait arguments and
fully rendered model requests. The mock verifies the mechanism; the historical
receipt sizes are not a measured saving from changing those calls.

**Combine known file discovery and reading.** In three current milestones, an
entire request only read one or two documentation or test files whose names had
just appeared in a directory listing or Git status. This occurred for pack in
both COPS sessions and for retag in the second stock session. One prior-cohort
retag milestone independently matched. These were useful reads. The opportunity
is to open the specifically relevant files in the same shell action that finds
them. The detector requires exclusively literal `cat` reads and names present
in the preceding output. It excludes adaptive follow-ups that also inspected new
implementation details. The observed request costs cannot establish how an
agent would select files, or how much context it would add, under a new interface.

**Two focused runs covered already-selected tests.** With unchanged source and
tests, the second COPS agent ran four focused tests and then 49 broader tests;
the first stock agent ran the broader 29 and then the focused four. Actual
collection confirmed that all four were in the respective broader selection.
When broad verification is already planned and its failed nodes are known, it
can establish the scoped result without a separate focused run. The first
stock agent already saw the ordinary list of failed nodes. A longer failure
summary alone would not address that repeated work. Other apparent repetitions
changed coverage. The second COPS retag rerun followed a new assertion protecting
an existing destination, and both clean-HEAD comparisons used different source.

**One genuine setup failure was fixture-specific.** Four broad unpack checks and
two intentional HEAD comparisons exposed the seeded pack defect. The seventh
failed pytest invocation instead hit setuptools while preparing the first stock
agent's next milestone. Its file-by-file cleanup had left six empty, generated
`.egg-info` directories. An isolated copy of the saved checkout reproduced the
exception. Removing only those six empty generated directories in a second
disposable copy restored the same test without changing source. No other
session reproduced this error. Three other nonzero shell statuses came from
a search for project instructions, an optional executable lookup and a Git
ignore probe. None produced a dedicated retry. These counts support distinguishing
missing optional matches from errors that need recovery.

## Reproduction

The [safe receipts](results.json) include cohort-level detection results,
historical event hashes, real-client mock sequences and disposable fixture
controls. The scripts use private historical inputs and never contact a model
provider. `$STUDY` and `$PRIOR` are the two enrolled study directories.
`$FIXTURE` is the frozen original source tree for the stock-versus-COPS study.

```sh
python benchmarks/wheel_request_review/mock_wait.py --root "$STUDY" --fixture "$STUDY/submissions/2-cops/milestone-1" --out "$MOCK"
python benchmarks/wheel_request_review/fixture_checks.py --root "$STUDY" --fixture "$FIXTURE" --out "$CHECKS"
python benchmarks/wheel_request_review/audit.py --ordinary "$STUDY" --prior "$PRIOR" --mock "$MOCK/summary.json" --fixture_checks "$CHECKS" --out results.json
```

A request interval ends at the next provider usage receipt. The classification
describes observable launches, edits, completions and output; the model's
unrecorded intentions and potentially concurrent work remain unknown.
