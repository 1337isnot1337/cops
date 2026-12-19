# What changes the cost of an agent task?

The earlier agent with cops available spent 859,305 provider tokens during the scored work. Ordinary shell spent 679,448. Both passed all three milestones. The equipped agent used zero cops commands during scoring. Its average request was smaller in each stage, but it made 28 requests to the shell agent’s 22. Replaying a large conversation for six additional requests outweighed the smaller prompts. [Original runs and request-cost decomposition](RUNTIME_COMPARISON.md)

The CI stage accounted for 163,915 of the 179,857 excess tokens. Three equipped agents wrote a manifest parser in a module where Click commands named `list` and `set` shadowed Python builtins. Across the original study, these collisions explained all five failing pytest commands. The ordinary-shell agent placed the parser in another module and passed on its first CI test run. The agents wrote different implementations, so this comparison alone cannot attribute the gap to the tool.

## Changing what the agent sees in ordinary pytest

The optional reporter handles ordinary and quiet piped pytest commands. A passing run returns counts. On failure it can expose the underlying child process exception when pytest abbreviates an assertion against stderr. It includes the source location, a bounded selection of failing tests and a path to the complete report. Enabling it in the agent’s pytest environment adds no instructions to the model. [Installation and bypass](../docs/reference.md#compact-feedback-for-ordinary-pytest-commands)

Four fresh agents performed a three-stage wheel release using the original upstream pytest configuration. All passed all milestones. With the installed reporter, ten test outputs used 205 tokens against stock pytest’s 3,312. Across two pairs, total provider tokens per completed release fell 2.21% and mean wall time rose 1.56%. The token difference reversed direction in the second pair. [Paired times, usage and grading receipts](wheel_ordinary/README.md)

Two experiments used fresh `gpt-6.2-sol` sessions at low reasoning effort. Their measurement is total provider input plus output across every request, including cached input, regardless of the final grade. Elapsed time covers the agent and its tools. The independent graders ran afterward. The live samples are small, the host was shared and the runs cover one upstream repository.

### What Claude Code sends after pytest

We ran pytest 9.2.0 through Claude Code 2.1.353’s Bash tool on Linux. An isolated local server requested one Bash call and recorded the reply Claude Code sent back. Each cell is one run. The first request had identical instructions, tools and messages across the three setups in each row.

| Test result | No plugin | Installed, disabled | `COPS_PYTEST=1` |
| --- | ---: | ---: | ---: |
| 128 passed | 179 bytes | 179 bytes | 10 bytes |
| 3 failed, 128 passed | 3,349 bytes | 3,349 bytes | 836 bytes |
| python-dotenv, 152 passed and 34 warnings | 1,684 bytes | 1,684 bytes | 53 bytes |

The first two rows used `pytest -q`. The passing case parametrized `assert x >= 0` over `range(128)`. The second case added three `RuntimeError` failures on the same line with `"prefix" * 100` followed by `TIMEOUT`, `TIMEOUT` and `DENIED`. The compact report kept exit code 1, both suffixes and the count of two matching failures. With the plugin disabled, the replies matched stock pytest after removing timings.

For the third row we ran [Ajju’s test command](https://github.com/1337isnot1337/cops/issues/16), `PYTHONPATH=src python -m pytest -q`, on [unmodified python-dotenv 1.0.1](https://github.com/theskumar/python-dotenv/tree/d6c0b9638349a7dd605d60ee555ff60421c1a594). The 53 bytes include the warning count and the path to the full report. We did not repeat the coding task or the hidden tests.

We counted UTF-8 bytes of the second request’s `tool_result` content up to the CLI’s appended system reminder, including the exit code and any log path. The server returned scripted responses and synthetic usage. This checks what the client sends back. It cannot tell us how often a model would reopen the log or what the task would cost. [Compare real CLI results](../docs/reference.md#compare-token-usage)

### Finding a broken import

Five test files imported the same broken module. The [previous reporter](https://github.com/1337isnot1337/cops/tree/4c5dda6) repeated the syntax error five times without showing which line to fix. With the same command, the [source checkout](../docs/reference.md#compact-feedback-for-ordinary-pytest-commands) shows all five files and points to `src/dotenv/convert.py:2`.

| Fault introduced in python-dotenv 1.0.1 | Previous reply | Current reply | Location shown now |
| --- | ---: | ---: | --- |
| Invalid assignment in a condition | 143 | 62 | `convert.py:2` |
| Import from a missing module | 118 | 57 | `convert.py:1` |
| Missing export | 178 | 70 | `__init__.py:1` |
| A function raises `ValueError` on import | 50 | 50 | `convert.py:2` |

The counts cover piped stdout in `o200k_base` tokens, with the random log name replaced by `/tmp/cops-pytest-example`. All eight runs returned 2. The saved reports matched stock pytest after removing elapsed times. We measured no model requests.

To repeat, start from [this revision](https://github.com/theskumar/python-dotenv/tree/d6c0b9638349a7dd605d60ee555ff60421c1a594) in `/work`. Prepend `from .convert import as_bool` to `src/dotenv/__init__.py`. Use each block below in turn as the entire contents of `src/dotenv/convert.py`. Run `PYTHONPATH=src python -m pytest -q` with the reporter enabled. We used Python 3.14, pytest 9.2.0, Click 8.5.1, sh 2.4.0 and IPython 9.18.1 on Linux.

```python
def as_bool(value):
    if value = 1:
        return True
```

```python
from .missing import as_bool
```

```python
def as_int(value): pass
```

```python
def broken():
    raise ValueError("expected type")

broken()
```

### Repair the same broken code

Four agents started at the same failing release candidate. Both conditions used automatic pytest output. The intervention was whether the compact failure exposed the child exception and application source frame. Both reporters had the same visible module names, and all four agents saw the same repair request. We reversed run order in pair two.

| Pair | Original tokens | With exception | Requests, original → enhanced | Seconds, original → enhanced | Checks per agent |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 | 232,935 | 157,003 | 13 → 10 | 74.34 → 49.93 | 238/238 |
| 2 | 250,981 | 145,960 | 14 → 10 | 61.41 → 64.21 | 238/238 |

Across the four runs, tokens per successful repair fell **37.4%** (241,958 → 151,482). The enhanced reporter exposed the child error in all four failing invocations. The original exposed it in zero. Both enhanced agents still had to fix two errors in sequence. Cached input fell from 451,456 to 264,960, generated output fell from 2,473 to 1,819, and uncached input rose from 29,987 to 36,184. The second enhanced run took 2.80 seconds longer. This selected repair tests the diagnostic that motivated the change. [Frozen plan, sources, independent checks and reproduction](child-trace-repair/README.md) · [All four receipts](child-trace-repair/results.json)

### Three-stage feature implementation from a clean checkout

Two more counterbalanced pairs implemented an atomic key rename, added a preview and built a multi-file CI checker. Each agent worked in one fresh conversation through all three assignments. Neither arm received a tool list, training turn or pytest hint. Model, task text and tools matched within each pair. Only the automatic arm loaded the original compact reporter. The child-exception change above came later. [Task, runner and grading procedure](dotenv_lifecycle/README.md)

| Pair | Ordinary shell tokens | Automatic tokens | Requests, shell → automatic | Commands written, shell → automatic | Seconds, shell → automatic |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 | 871,596 | 855,126 | 28 → 30 | 47 → 44 | 411.56 → 398.34 |
| 2 | 764,753 | 740,150 | 26 → 27 | 48 → 57 | 371.03 → 366.64 |

Total provider tokens per assigned task fell **2.51%** (818,175 → 797,638). Mean time fell **2.25%** (391.29 → 382.49 seconds). All 11 ordinary pytest test runs in the enabled arms emitted compact output. The controls used ordinary output on all eight. All passed and emitted warnings. Recorded pytest stdout averaged an estimated 380 tokens per control invocation (3,039 across eight) and 22 per automatic invocation (240 across eleven). The automatic agents made three additional model requests in aggregate. Uncached input fell from 152,313 to 72,247, cached input rose from 1,450,496 to 1,490,816, and output fell from 33,540 to 32,213. The agents also chose different shell calls and edits. The raw usage difference cannot be assigned entirely to pytest.

The original independent grades counted two successful shell tasks and one successful automatic task. One six-second CLI subprocess timed out on the final milestone of the first automatic run. Charging every attempt to its condition yielded **818,175 vs 1,595,276 tokens per successful task** on that panel. The same archived submission passed all 221 final-stage checks on an isolated diagnostic recheck. A second panel regraded all 12 saved stages with the same six-second subprocess limit, ordinary scheduling and access to all 12 CPUs. All four agents passed all 609 checks on their three submissions. That panel gave **818,175 vs 797,638 tokens per successful task**. Both panels and the initial timeout are retained. [Initial and uniform grades, model usage and command observations](results/pytest-unhinted-lifecycle.json)

## Cost of the returned text

On Click 8.2.1, a quiet upstream test suite with 739 passes, 21 skips and one expected failure returned 106 tokens with ordinary pytest and 12 with the initial automatic reporter. Across three alternating runs, median elapsed time was 6.08 and 6.17 seconds respectively.

A passing subtest case exposed a regression. Ordinary pytest returned 22 tokens and the initial reporter returned 33. The corrected reporter returned 9 with the same counts. On a 17-failure case, ordinary pytest returned 5,868 tokens. The corrected reporter returned 556, showing five distinct diagnoses across four named tests and an owner-only log. The earlier reporter spent 373 tokens showing one repeated diagnosis.

In a separate replay of the two actual manifest bugs, the final renderer printed one copy of each shared child traceback and referenced it from the other test locations. Compared with the enhanced reporter used in the live repair study, output fell from 380 to 242 tokens on the first bug and from 328 to 239 on the second. The command added the same 18 tokens in both conditions. All runs preserved the failures, counts and recoverable report. These are `o200k_base` command-output measurements. The live studies used provider receipts. [Replay results and sample counts](results/pytest-output-replay.json)

## Remaining source-read cost

Across the four cold sessions, 18 recorded shell results longer than 2,000 bytes came from commands containing `cat`, `sed` or `rg`. Of 177,205 returned bytes, 16,985 repeated multi-line blocks already seen in an earlier milestone of the same session. The audit required at least eight consecutive equal lines, 256 bytes and four substantive lines. Each later byte was counted at most once.

An offline replay kept fresh lines and replaced repeated spans with prior output line references. The selected outputs fell from 43,250 to 39,658 estimated `o200k_base` tokens (8.3%). One 175-line read fell from 1,568 to 710. The replay uses recorded shell output, which may exceed what the provider delivered after truncation. It excludes the cost of retrieving a referenced block and any resulting model requests. A live trial has yet to establish the cost or correctness of this approach.

## A three-stage wheel release with counted exposure

Four fresh agents completed unpack, pack and retag maintenance releases on wheel 0.45.1. Each release took 41–50 shell commands. The v0.7.1 sessions used 453,761 provider tokens per correct release and the status-and-stderr tuple candidate used 540,679.5. Five extra model requests accounted for much of the difference in context traffic. The two groups returned 27,933 and 28,137 shell-output tokens, respectively. Twelve of 17 pytest invocations omitted `-q`. The five compact invocations produced zero new tuple diagnoses, so the 19.16% provider-token difference cannot be attributed to this feature. The configured study and an unmodified-upstream negative control are documented alongside each stage’s grade and usage. [Study, time and token breakdown](wheel_tuple/README.md)

## Which tests failed together?

[Mykyta Pavlenko asked](https://x.com/mktpavlenko/status/2134025295967740204) how an agent could tell which eight tests failed when it saw one error. The source checkout now shows the names alongside the count. Here, eight functions in `test_cli.py` call the same failing helper.

```text
8x test_cli.py::test_create test_update test_remove test_list test_write test_rename test_check test_reload test_cli.py:2 ValueError: missing mode
8 failed
log /tmp/cops-pytest-example
```

The last line gives the log path. Groups show up to eight distinct names and spend up to 160 extra characters on them. An ellipsis marks omitted names. For repeated parameters of one test, the row can say `test_alpha[0] [1] [2]`. The count includes repeated failures with the same name.

| Reply cost, o200k_base | [Before](https://github.com/1337isnot1337/cops/tree/0fc373f) | Before plus a log lookup | With names |
| --- | ---: | ---: | ---: |
| Eight tests calling one helper | 32 | 161 | 47 |
| Eight parameter IDs and a separate error | 50 | 207 | 71 |

If the agent only needs the error, the names cost 15 or 21 more tokens. If it needs every failed test in these examples, it can skip `rg '^(FAILED|ERROR) ' LOG`. The middle column counts that command and its output. All columns include the final log line, with the random path replaced by `/tmp/cops-pytest-example`. The initial pytest command was identical. These are visible tokens, excluding later model requests.

To reproduce the first row, run `python -m pytest -q test_cli.py` through the reporter with `def check():` on line 1 and `    raise ValueError("missing mode")` on line 2. Each test above calls `check()`. For the second, use `test_params.py` with these four lines.

```python
import pytest
@pytest.mark.parametrize("n",range(8))
def test_alpha(n): raise ValueError("first")
def test_beta(): raise RuntimeError("second")
```

The [replay below](#seeing-different-failures-in-one-test-run) also ran three times per reporter with pytest 9.2.0. Compared with `0fc373f`, the passing Click reply stayed at 3 tokens. The broken Click reply grew from 247 to 299. The two broken dotenv replies grew from 87 to 111 and from 75 to 106. All 39 failure summary lines matched between reporters on each replay.

## Seeing different failures in one test run

Version 0.7.1 groups text diagnostics with the same failure phase and displayed exception and location. A child-process traceback supplies its own location. Up to five distinct diagnostics fit in the report. A count gives the number of reports represented by each example. This can reveal a second bug before the agent has fixed the first. The structured `526` operation still returns individual failed reports.

Each cell below is the median of five executions. The same quiet pytest command ran with the v0.7.0 and v0.7.1 reporters in alternating order. Token counts use o200k_base and normalize just the randomly generated log path. All emitted pytest failure-summary lines in the full logs matched across every pair. [Raw counts for both tokenizers, measured wall time and recovery costs](results/pytest-failure-groups.json)

| Fixture | Output tokens, old → new | Wall time, old → new | What the agent could see |
| --- | ---: | ---: | --- |
| Click 8.2.1, untouched numeric range tests | 3 → 3 | 347 → 345 ms | All 14 passed |
| Click, two seeded numeric regressions | 209 → 202 | 549 → 556 ms | The old report showed only integer failures. The new report also located the float error. |
| python-dotenv, shadowed `list` | 226 → 87 | 2,048 → 2,073 ms | Same child exception, with repeated failing checks counted |
| python-dotenv, shadowed `set` | 222 → 75 | 2,095 → 2,069 ms | Same child exception, with repeated failing checks counted |

An agent that needs every failed parameter can run `rg '^(FAILED|ERROR) ' LOG`. On the broken Click case, that extra command and its stdout cost 377 tokens with either reporter, before any additional model request. Grouping replaces some individual test names in the initial output with counts. These measurements cover the test invocations and do not estimate provider tokens per successful repair.

Reproduce with a Click 8.2.1 source distribution, the [reconstructed dotenv checkout and pytest environment](child-trace-repair/README.md), ripgrep, and a driver interpreter with tiktoken. Extract the two reporter modules from the previous tag, then pass the fixture directories to the replay.

```sh
old=$(mktemp -d)
for f in cops_pytest.py cops_pytest_agent.py; do git show "v0.7.0:$f" > "$old/$f"; done
python benchmarks/pytest_failure_groups.py --baseline "$old" --candidate src \
  --click /path/to/click-8.2.1 --dotenv /path/to/buggy-dotenv --python /path/to/pytest-env/bin/python
```
