# Does asking Codex to run pytest directly help?

We tried two short instructions in 16 fresh Codex sessions. With the [usual rule](https://github.com/1337isnot1337/cops/blob/750fa62d3ff1eb6037b5d9352a786828f46c29d8/prompts/cops-rules.md), the compact pytest reporter started in five of eight sessions. With the version below it started in all eight. All 16 patches passed the original tests and the independent checks for the opening request.

```text
Keep simple reads and edits. Skip cops lookups.
29 -r0 A,B DIR batches definitions. 114 -C0 F:2-6 G:7-9 reads.
Run pytest directly. 53 CMD for noisy builds.
```

Both versions take 49 tokens in o200k_base and cl100k_base. The second one drops “built-in” and one occurrence of “batches” to make room for the pytest instruction. We left the usual rule in place.

| Eight sessions each | Usual rule | Revised rule | Change |
| --- | ---: | ---: | ---: |
| Total tokens | 387,524 | 327,524 | −15.48% |
| Excluding cache hits | 38,906 | 50,370 | +29.47% |
| Cache hits | 348,618 | 277,154 | −20.50% |
| Plain input | 28,883 | 41,050 | +42.13% |
| Output | 10,023 | 9,320 | −7.01% |
| Tool calls | 31 | 26 | −16.13% |
| Seconds | 293.872 | 264.010 | −10.16% |

If a cache hit costs 2.5% of a plain input token and output costs five times as much, the revised rule costs **7.83% more** in these runs. At a 5% cache price the increase is **5.27%**. These are [example prices](../workloads.md#cache-read-break-even).

## The first model call

Two Click sessions with the revised rule had zero cache hits on the first call, one in each round. The other 14 sessions had 7,296 hits each on that call. The first calls account for more than the entire increase in tokens excluding cache hits. The runs don't tell us why those two calls missed.

| Tokens excluding cache hits | Usual | Revised |
| --- | ---: | ---: |
| First model call in each session | 6,986 | 21,555 |
| All later calls | 31,920 | 28,815 |

Keeping the entire session, [python-dotenv](dotenv.txt) used 27.07% fewer tokens overall and 9.76% fewer excluding cache hits. [Click](click.txt) used 0.86% fewer overall and 103.65% more excluding cache hits. Each project had only four sessions per rule.

## What ran

These are separate from the [five-request trials](README.md). We used just the first request in each file, on the same releases with GPT-6.3 Astra, low effort, Codex CLI 0.179.0 and the original launcher. Both groups had the cops commands and the pytest plugin. Redirecting pytest to a regular file preserves the full log. Each session ran pytest once. The `compact` field counts reporter activations. A reporter that starts can still return the full output. We counted every session, including those in which the agent ignored the shortcuts.

The first round ran python-dotenv then Click. The order for each was usual, revised, revised, usual. The second round reversed the project order and swapped the rules. Each session started from a fresh checkout. The independent grader ran the upstream tests and only the opening checks (`-k test_1_`). We checked the [session counts](rule-results.jsonl) against the individual usage updates and the local `556 -d` reader.

To check the totals from this directory with jq, run

```sh
jq -s 'group_by(.variant)[] | {
  rule: .[0].variant,
  total: map(.input + .output) | add,
  excluding: map(.input - .cached + .output) | add,
  first: map(.first_input - .first_cached + .first_output) | add,
  compact: map(.compact) | add
}' rule-results.jsonl
```
