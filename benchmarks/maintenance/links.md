# The short rule and command links on python-dotenv

Codex had access to cops in four of eight fresh sessions. **It never ran a cops command.** The equipped group used 8.17% fewer tokens overall, but shortcut output explains none of the difference.

We used the [first request](dotenv.txt) from the maintenance study. It asks for three converters, public exports, a typed CLI command and tests. We adapted it from [issue #16](https://github.com/1337isnot1337/cops/issues/16). The reader’s 51 hidden tests were unavailable. All eight submissions passed the same 152 original tests and [our three independent checks](dotenv_check.py) for the opening request. Each session also ran its own tests once and passed, collecting 164 to 180 tests.

## Four pairs

The first column gives the order in which the sessions ran. Each percentage compares the group with the links to stock. Both setups used Codex CLI 0.179.0, GPT-6.3 Astra at low effort and the same python-dotenv 1.0.1 tree on Linux.

| Order | Stock tokens | With links | Change | Excluding cache hits | Shell calls, stock → links |
| --- | ---: | ---: | ---: | ---: | ---: |
| Stock first | 43,339 | 31,926 | −26.33% | +0.63% | 3 → 2 |
| Links first | 31,838 | 31,606 | −0.73% | −4.06% | 2 → 2 |
| Links first | 42,243 | 31,853 | −24.60% | −6.91% | 3 → 2 |
| Stock first | 31,878 | 41,717 | +30.86% | −2.41% | 2 → 3 |
| **All eight sessions** | **149,298** | **137,102** | **−8.17%** | **−3.24%** | **10 → 9** |

In each of the three pairs with different shell call counts, the session with the extra call used at least 9,800 more tokens. In the pair with two calls each, the totals differed by 232. Cache hits accounted for 11,382 of the 12,196 tokens saved across the four pairs. Removing hits leaves 25,139 tokens for stock and 24,325 with the links.

## What changed

The equipped sessions had the numbered shell commands on PATH and the [three-line rule](https://github.com/1337isnot1337/cops/blob/f116287b1e3dedbb3f189978ace6142a83f2a86a/prompts/cops-rules.md) appended to the request. The first model call had 8,013–8,014 input tokens for stock and 8,063–8,064 with the links. Every first call had 7,296 cache hits.

We used the [launcher with matching permissions](README.md#sandbox-overhead). Both setups kept the ordinary shell and built-in tools. Neither had compact search or the cops pytest reporter. An observer recorded test counts. The launcher counted actual command invocations, including ones inside scripts. We checked the [eight records](links.jsonl) against the usage updates, tool items and `556 -d` on each private event stream.

This is a short task on one release. In the [24 longer sessions](README.md#results), agents used cops most often for C++ builds.

## Repeat the comparison

Use the same [Codex client, python-dotenv clone and dependency directory](README.md#repeat-a-live-session). Build the current source with `make -s all build/cops-context`. From the repository root in Bash, run the offline check first. It verifies command availability and the original test suite in both setups.

```bash
export COPS_BENCH_SOURCE="$PWD"
python3 benchmarks/maintenance/links.py "$CASES"
```

The following loop uses model quota. Set `TRIAL` to a private directory outside the checkout. Keep the raw files local. The runner refuses to overwrite an existing session.

```bash
set -eu
umask 077
for n in 1 2 3 4 5 6 7 8; do
    python3 benchmarks/maintenance/links.py "$CASES" --output "$TRIAL" --ordinal "$n"
done
python3 cops.py 56 -d "$TRIAL"/{1,4,6,7}/events.jsonl :: "$TRIAL"/{2,3,5,8}/events.jsonl
```

To replay the published counts without an account, run

```sh
jq -s 'group_by(.policy)[] | {
  policy: .[0].policy,
  total: map(.input + .output) | add,
  excluding: map(.input - .cached + .output) | add,
  shell_calls: map(.shell_calls) | add,
  shortcuts: map(.dispatches) | add
}' benchmarks/maintenance/links.jsonl
```
