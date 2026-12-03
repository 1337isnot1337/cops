# Ordinary pytest configuration controls

The PyPA wheel 0.45.1 sdist requests skip, failure and error details through `-rsfE`. The v0.8.0 auto reporter preserves this project choice. Its compact mode requires an eligible pipe, effective verbosity exactly −1, and the default extra-report selection. A project with these particular options bypasses compact mode even when a caller supplies `-q`.

The three numbers in each cell are complete output tokens for passing upstream metadata tests, a deliberately introduced subprocess failure and a marked skip. Tests ran under pytest 9.2.0 on a fresh copy of the sdist, with its original pytest configuration. The failure is a benchmark mutation. The sdist does not contain it.

| Agent environment or tool | `python -m pytest` | Caller also supplies `-q` |
| --- | ---: | ---: |
| Original project, v0.8.0 installed and enabled | 93 / 222 / 124 | 15 / 142 / 43 |
| `PYTEST_ADDOPTS=--no-header` | 37 / 166 / 68 | 15 / 142 / 43 |
| `PYTEST_ADDOPTS=-q` | 15 / 142 / 43 | 6 / 133 / 34 |
| `PYTEST_ADDOPTS='-q -rfE'`, v0.8.0 enabled | 3 / 70 / 3 | 6 / 133 / 6 |
| `PYTEST_ADDOPTS=-rfE`, v0.8.0 enabled | 93 / 222 / 96 | 3 / 71 / 3 |
| Existing COPS operation `26` | 22 / 71 / 21 | 22 / 70 / 22 |

A fleet that wants quieter ordinary calls while retaining explicit skip reasons can set `--no-header`; already-quiet calls keep their original behavior. Adding `-o console_output_style=classic` produced 32 / 162 / 64 for ordinary calls and 10 / 138 / 39 for quiet calls in a separate fixture run. A fixed `-q` produces the ordinary quiet report and preserves the requested skip reason. When an agent also supplies `-q`, the effective double-quiet setting removes the numeric outcome line in this fixture.

Overriding project report selection with `-rfE` suppresses the requested skip reason. With one effective `-q`, this override let the released reporter display the true child exception and source frame. Operation `26` already displays this child diagnosis under the original project configuration and preserves the skip reason in its saved full log. A separate log read has its own cost. Plain quiet pytest was smaller than `26` for the passing case.

## Observed usage

The local 90-day census covered 605 main Codex session files, 76 main Claude files, and 250 worker files. Four main Codex sessions contained the 42 identified direct pytest invocations. Forty-one passed `-q` and one passed `-qq`. The two nonquiet worker invocations requested only the pytest version. No recognized invocation explicitly supplied `-rsfE`. Among the 18 isolated uncapped-looking complete reports, the 13 successes had a median of 15 tokens and the five failures had a median of 233. The five failure reports accounted for 2,147 of 2,532 returned tokens. The Claude population yielded no recognized direct pytest calls.

A separate scan for default pytest progress and terminal footer patterns found 35 quiet and one ordinary-looking report in 98,825 retained main Codex shell items. It found none in the scanned worker Codex outputs or 11,857 Claude Bash outputs. Shell text rarely reveals options inherited from a repository. This narrow sample cannot establish the population frequency of `-rsfE` or a general savings rate from changing project reporting.

## Reproduction

Build the native executable from v0.8.0. Use pytest 9.2.0, the wheel test dependencies and the public wheel trial's `benchmarks/wheel_tuple/stage_1_case.py`. Native operation `26` resolves its pytest interpreter through `python3` on PATH; use that interpreter for the plain arm as well. The control script verifies both the sdist and stage-test digests. Temporary paths and elapsed-time text vary between runs.

```sh
python benchmarks/pytest_config_controls.py wheel-0.45.1.tar.gz stage_1_case.py build/cops
```

The [receipt](results/pytest-config-controls.json) includes the effective settings, activations, diagnostics, census counts and token distributions. Historical shell arguments and output stay private.
