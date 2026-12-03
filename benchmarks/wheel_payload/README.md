# How much could replayed pytest output explain?

In the [four-session wheel trial](../wheel_ordinary/README.md), COPS used
**22,456 fewer measured provider tokens**. A fixed-command simulation puts
the potential input reduction at **34,289 local token appearances** on the
stock agents' trajectories and **16,534** on the COPS agents' trajectories.
These estimates are 153% and 74% of the measured difference. Neither percentage
identifies a causal share. The agents wrote different code and commands,
selected different tests, and used different numbers of requests.

| Pair | Measured provider saving with COPS | Full retention on the stock trajectory | Full retention on the COPS trajectory |
| --- | ---: | ---: | ---: |
| 1 | +56,605 | +21,419 | +3,486 |
| 2 | −34,149 | +12,870 | +13,048 |
| Pooled | **+22,456** | **+34,289** | **+16,534** |

The second pair illustrates the distinction. Changing just the pytest renderings
on either trajectory saves about 13,000 input-token appearances under full
retention. The actual COPS agent nevertheless used 34,149 more provider tokens.
Its first milestone used two more provider requests. In pair one, two fewer
third-milestone requests accounted arithmetically for almost all of that stage's
64,170-token saving.

## Coverage and timing

All 20 genuine pytest commands were executed in both environments on reconstructions
of the agents' exact source states. The surrounding shell commands and file
changes were replayed, including a shell script that rewrote source and
commands that exercised clean Git snapshots. Across the four sessions, no
paired stage had an identical pytest command string, and only one selected the
identical set of test node IDs. Comparing one agent's output directly with
another's would conflate the formatter with the test selection.

Each reconstruction matched the live exit code, selected node IDs, failed-test
count and original stdout after normalizing elapsed times and random temporary
paths. Raw recovery logs independently verified the failed node IDs across both
renderers, without inserting a recovery call into the agent history. All 12
saved source milestones matched. One nondeterministic compiler object differed
at the first milestone in each session of the second pair and was restored before
continuing. The per-command receipt includes the script and pre-call state hashes.

The trace contained 87 provider usage receipts. For each test result, the
[receipts](results.json) give its start and completion times relative to the
milestone, the count of usage receipts before each, and the next receipt's time
relative to completion. The full-retention estimate makes the complete body
available to requests *after* the first usage receipt following tool completion.
That receipt was emitted 1 to 3,718 milliseconds after completion. In a
synchronous call it belongs to the response that issued the tool; in a polled
call it can belong to a wait for the result. The app did not save the provider's
outbound request bodies, so these positions are an explicit availability model.
Actual usage totals and receipt counts come directly from the provider.

For each command, the simulation subtracts the compact body size from the stock
body size using `o200k_base`, preserving the actual body from the enrolled arm
and rendering the other format on the same checkout. It multiplies that
difference by the number of later requests in the same session. Each original
body matched all its observed streaming chunks when concatenated. Five commands
spanned a receipt before completion. Accounting for a possible earlier delivery
of partial stdout adds at most 1,499 local appearances on the stock trajectories
under this model, using observed prefixes at those boundaries. On COPS
trajectories the alternative raw prefixes have unknown timing; allowing the
whole alternate body at the one intervening receipt adds at most 431.

## Retention and truncation sensitivity

| Assumed handling of each test response | Stock trajectories | COPS trajectories |
| --- | ---: | ---: |
| Use the whole response once | 2,976 | 1,614 |
| Retain only within the emitting milestone | 8,101 | 3,018 |
| Retain across milestones, cap each body at 256 local tokens | 18,391 | 12,554 |
| Retain across milestones, cap each body at 512 local tokens | 28,129 | 16,534 |
| Retain the full body across milestones | **34,289** | **16,534** |

The largest observed test body was 1,072 local tokens. Input never decreased
within a session, peaked at 35,350 tokens against a 475,000-token window, and
the client recorded no compaction or shell-output truncation markers. Those
observations support checking the full-retention scenario. The private trace
does not reveal what each code-mode wrapper forwarded, tokenization at message
boundaries, the provider cache split under an alternative prompt, or how a
shorter result would change subsequent decisions. A wrapper could select just
part of a result. The values in the table are conditional scenarios, not
hard limits on billed provider tokens. Across three offline renderings, combining
the per-command observed size minima and maxima gives 34,252–34,323 and
16,521–16,560 full-retention appearances on the two trajectories.

## Stage-level comparison

Each cell shows `requests / measured provider tokens / simulated input saving`.
The last term counts the change to inputs *received* during the stage,
including output produced earlier in that same session.

| Enrolled trajectory | Unpack | Pack | Retag |
| --- | --- | --- | --- |
| 1 stock | 8 / 115,720 / 1,317 | 9 / 204,849 / 8,466 | 7 / 226,420 / 11,636 |
| 1 COPS | 8 / 129,309 / 618 | 8 / 198,825 / 1,722 | 5 / 162,250 / 1,146 |
| 2 COPS | 10 / 164,269 / 1,563 | 6 / 144,926 / 5,014 | 6 / 194,308 / 6,471 |
| 2 stock | 8 / 123,884 / 1,500 | 6 / 147,739 / 5,120 | 6 / 197,731 / 6,250 |

Holding the COPS mean tokens per request fixed within each matched milestone,
changed request counts account arithmetically for −56,899.3 provider tokens.
The changes in mean request size at stock request counts account for +34,443.3.
They sum to the measured −22,456. These are an accounting decomposition of two
sampled trajectories. Assigning either component entirely to pytest would require
the missing counterfactual agent behavior.

## Local reproduction

The published aggregate is safe to share. Reconstructing private candidate code
requires the original enrolled arm directories, fixture and recorded command
events. Use the installed reporter trial environment with Python, bubblewrap,
Git, pytest and tiktoken. Every historical command runs in a private filesystem
namespace with an isolated network. No model call or provider login is needed.

```sh
for panel in "$FIRST" "$SECOND" "$THIRD"; do
  for arm in 1-shell 1-cops 2-cops 2-shell; do
    python benchmarks/wheel_payload/replay.py --root "$STUDY" --fixture "$FIXTURE" --out "$panel" --arm "$arm"
  done
done
python benchmarks/wheel_payload/report.py --root "$STUDY" --panel "$THIRD" --repeat "$FIRST" --repeat "$SECOND" --out results.json
```
