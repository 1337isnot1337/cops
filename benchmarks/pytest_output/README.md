# How much does an agent read after pytest?

On three passing runs, the command and its reply took **84 tokens with cops and 3,626 with plain pytest**. Packaging printed 33,071 of the 34,094 bytes in the plain reports. The dot for each passing test adds up when there are 26,921 of them.

We also ran one test file per project, first on clean code and then with one bug per project. Each row covers three pairs. We used identical commands and separate copies of the same code within each pair. All 18 invocations used `pytest -q`. No model took part.

| Command and output, o200k_base | Plain | Compact | Reduction |
| :--- | ---: | ---: | ---: |
| Passing selections, 27,681 passed | 3,626 | 84 | 97.7% |
| Three clean files, 216 passed | 103 | 57 | 44.7% |
| Same files with three bugs, 207 passed and 9 failed | 2,500 | 557 | 77.7% |

Both setups also reported 21 skips, one expected failure and six warnings in the first row. On these passing runs the last line of each plain report would have given the same counts in 98 bytes total. The compact reports used 99 bytes, including a path to the Packaging warning log.

## What survives a failure?

We compared the full compact reply to the end of each plain report. All the plain excerpts kept the failure counts. The last five lines missed one Packaging case and every source location. Ten lines kept all nine IDs and two locations.

| Output across three failing runs | Bytes | Output tokens | Exact test IDs | Distinct file and line pairs |
| :--- | ---: | ---: | ---: | ---: |
| Plain | 9,980 | 2,452 | 9 | 6 |
| Last line | 88 | 39 | 0 | 0 |
| Last 5 lines | 1,042 | 274 | 8 | 0 |
| Last 10 lines | 2,100 | 560 | 9 | 2 |
| Last 20 lines | 3,213 | 823 | 9 | 3 |
| Compact | 1,612 | 509 | 8 | 6 |

The compact replies kept all six failing function names and all six parameter labels. Four Packaging cases shared a function name. The reporter grouped two on one line. `test_canonicalize_name[Foo.Bar-foo-bar]` was followed by `[Foo.....Bar-foo-bar]`. That accounts for the ninth case without repeating its full ID.

All six invocations on changed code exited with status 1. Each compact reply ended with a path to the log. A caller that kept only the last line of that reply would have discarded the diagnosis. The counts exclude any later reads of the log, setup instructions, tool wrappers and conversation history.

## Run the same tests

We used Linux, Python 3.14 and [cops at 51457c2](https://github.com/1337isnot1337/cops/tree/51457c25c85d1bb761c17428783060dab3e0d21d). The first selection for wheel covered two files. Click and Packaging ran their test directories.

| Project | pytest | Passing selection | Single file |
| :--- | ---: | --- | --- |
| [Click](https://github.com/pallets/click/tree/fd183b2ced1cb5857784fe7fb22f4982f671f098) | 8.4.2 | `tests` | `tests/test_options.py` |
| [Packaging](https://github.com/pypa/packaging/tree/d8e3b31b734926ebbcaff654279f6855a73e052f) | 9.2.0 | `tests` | `tests/test_utils.py` |
| [wheel](https://github.com/pypa/wheel/tree/7855525de4093257e7bfb434877265e227356566) | 9.2.0 | `tests/test_wheelfile.py tests/test_metadata.py` | `tests/test_wheelfile.py` |

Use a fresh checkout for each invocation. For the changed files, make just the corresponding edit in the implementation.

* In Click’s `src/click/types.py`, change `if not self.case_sensitive:` to `if self.case_sensitive:` before the call to `casefold()`.
* In Packaging’s `src/packaging/utils.py`, remove `.lower()` from `_canonicalize_regex.sub("-", name).lower()`.
* In wheel’s `src/wheel/wheelfile.py`, replace the environment key `SOURCE_DATE_EPOCH` with `SOURCE_DATE`. Leave `SOURCE_DATE` unset.

Packaging used pretend 1.0.9. The [maintenance harness](https://github.com/1337isnot1337/cops/blob/51457c25c85d1bb761c17428783060dab3e0d21d/benchmarks/maintenance/run.py#L50-L62) prepared the plugins. The launcher mounted them at Python’s user site in a fresh Linux sandbox with a private temporary directory. To reproduce the capture, start at the pinned cops checkout with the project’s test dependencies installed and the user site enabled. Use a disposable environment for each run.

```bash
export PYTHONUSERBASE="$(mktemp -d)"
site=$(python -m site --user-site)
mkdir -p "$site" /tmp/.run-receipts
cp benchmarks/pytest_observer.py "$site/_run_observer.py"
export PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTEST_PLUGINS=_run_observer
unset PYTEST_ADDOPTS COPS_PYTEST
```

For the compact run only, add the reporter before switching to the project under test.

```bash
cp src/cops_pytest{,_agent,_optin}.py "$site/"
export PYTEST_PLUGINS=_run_observer,cops_pytest_optin COPS_PYTEST=1
```

Run the command from [measurements.json](measurements.json) in the project checkout. Merge stderr into a pipe capturing stdout, for example by appending `2>&1 | cat` in Bash with `set -o pipefail`. A direct file redirect bypasses the reporter. Check the observer’s receipt in `/tmp/.run-receipts` for the exit status, number of tests and whether compaction ran.

We counted each command without a newline and each complete reply separately using tiktoken 0.14.0. Durations, temporary filenames and object addresses can change on a rerun. We took the last 1, 5, 10 and 20 lines from each plain capture before adding the counts. An exact ID includes the file path, test name and any parameter label. A source location is a distinct failing test file and line number.

To verify the original commands and capture digests and recompute the tables from the recorded counts, run these commands in this directory.

```bash
echo '8381e1e405a5fd910b15997898ec1ebccdc03a6e6ca53757fd25dcfd58143813  measurements.json' | sha256sum -c -
jq -ef check.jq measurements.json
```

Each output array holds bytes, o200k_base tokens, cl100k_base tokens, exact IDs and locations, in that order. The command totals list plain then compact, with the same encoding order. The hashes identify the original captures. The public rows omit raw tracebacks, so the check cannot retokenize them.
