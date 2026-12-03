# Ordinary pytest on 17 wheel development commands

On the original wheel 0.45.1 project configuration, the wider reporter reduced pytest output from **3,079 to 284 tokens**. The same 17 invocations cost **1,700 tokens** with the wider reporter when every failed compact report was followed by a full-log read. The previous reporter printed the complete terminal output on this configuration. [Per-command receipt and timings](results.json)

| Historical run | Commands | v0.8.0 output | Candidate output | Saved with no log reads | Saved with one log read per compact failure | v0.8.0 seconds | Candidate seconds |
|---|---:|---:|---:|---:|---:|---:|---:|
| 1-base | 4 | 611 | 12 | 599 | 599 | 35.13 | 32.84 |
| 1-tuple | 4 | 998 | 71 | 927 | 482 | 36.03 | 32.94 |
| 2-tuple | 5 | 563 | 130 | 433 | **−108** | 35.91 | 35.70 |
| 2-base | 4 | 907 | 71 | 836 | 406 | 35.03 | 32.77 |
| **Total tokens** | **17** | **3,079** | **284** | **2,795** | **1,379** | | |

The `2-tuple` run encountered the same defect twice. Reading both complete logs alongside their compact explanations cost 108 more tokens than receiving the full terminal output initially. Every candidate failure displayed the source location, exception type and `strip` call responsible for the failure.

## What was replayed

The sealed sample contains all 17 completed pytest commands issued by four agents developing wheel across three stages each. Its first shell command started at 08:23:01 UTC on December 3, 2026. The last completed at 08:38:17 UTC. Each enrollment ended at its third completed stage. No subsequent commands, practice tasks or additional agent requests contribute to these results. The four historical run labels identify the source of the commands. Both reporter revisions ran every command in every arm.

Twelve commands omitted `-q`. For example, an agent ran `PYTHONPATH=/work/src python -m pytest tests/cli/test_unpack.py tests/test_release_stage1.py` from `/work`. With upstream configuration it returned `4 passed` and exit 0 under the wider reporter. It selected exactly the same four node IDs as the historical invocation.

The enrolled study originally removed wheel’s project default `-rsfE` and added `pythonpath = ["src"]`. The replay tested this configuration and a separate variant using the exact upstream `pyproject.toml`. Both configurations ran on the same reconstructed agent-authored source, tests and shell commands. One command archived `HEAD`, started a temporary checkout and ran tests there. For the upstream variant of that command, only the configuration file in the disposable Git commit changed. The archived checkout consequently used the requested configuration too.

| Enrolled configuration | Compact commands | Stdout tokens | Tokens including one retrieval per failed compact report |
|---|---:|---:|---:|
| v0.8.0 | 5 | 2,649 | 3,193 |
| Wider reporter | 17 | 286 | 1,704 |

Tokenization used `o200k_base`. The pytest command strings were identical across the two revisions. Log retrieval adds the encoded `cat` invocation and all returned bytes, including the actual temporary path. The model could choose to recover fewer logs or issue different follow-up commands. Random path suffixes and pytest's printed duration can change a fresh count by a few tokens. These measurements cover local command output and recovery. They do not measure provider tokens per successful agent task.

The timing columns show median summed shell wall time over three additional repetitions of the upstream-config workload. Both revisions used the same CPU for each arm. Four arms ran concurrently on separate physical cores. Order alternated within each pair and reversed on the next repetition. Each subprocess started from an independent copy of the same pre-command snapshot. Wall time includes sandbox startup, the recorded shell command, collection, test execution and output. Log retrieval, copying and hashing were outside the timed interval. Host load varied across rounds. All individual times are available in the receipt.

## What was verified

The 68 output replays matched every historical exit code, failure count and SHA-256 digest of the sorted test node IDs. For all 34 paired comparisons, the complete logs agreed on the exact failed node IDs and final outcome counts. The four failure invocations each failed the same two parametrizations in both revisions. Every advertised failure log was actually retrieved. A rerun checks these outcomes directly from the invocation, observer and terminal log. The aggregate check independently recomputes the table using the receipt's per-command values. [Verifier](verify.py)

Reconstruction starts at the frozen fixture hash, injects each stage’s test at its original boundary, applies all 64 completed recorded edits, and executes the original shell commands in order. It preserves `/work`, inline environment assignments, archive commands and cleanup. The hashes of all 12 saved milestone trees matched the historical records. All 12 reproduced the complete source/test file bytes and modes. Nine reproduced every file. The other three differed only in GCC’s generated link-time-optimization object, whose section names include a build-specific identifier. The replay restored that one file from its archived milestone before continuing. The pre-command digests exclude that object, `.git`, bytecode and pytest’s cache. The sandbox contains the temporary checkout, the system Python installation, explicitly mounted reporter modules, and an empty `.agents` directory matching the recorded shell. No provider or account access is required. [Protected replay](protected.py)

## Verify from a public checkout

The arithmetic and consistency check needs only Python.

```sh
python benchmarks/wheel_pytest_replay/verify.py
```

The executable public control uses the pinned wheel source distribution, Linux `bwrap` with overlay support, `git`, `/usr/bin/python3` with pytest and packaging, and `tiktoken` in the verifier's Python. Run it in a checkout containing the two recorded Git revisions. It checks a real metadata test and four upstream packing tests with a deterministic one-line defect. Both run with original wheel configuration and no `-q`. It checks test selection, failed node IDs and outcome counts across the reporters. This small control can be reproduced without the agents' submitted code or transcripts.

```sh
python -m pip download --no-deps --no-binary=:all: wheel==0.45.1
python benchmarks/wheel_pytest_replay/verify.py --sdist wheel-0.45.1.tar.gz
```

On the recorded host, three repeats gave medians of 79 → 3 output tokens and 321.3 → 321.8 ms for the passing control. The failing control used 324 → 62 output tokens and 341.0 → 320.0 ms. Its full log took 324 more output tokens plus 14 for `cat`.

Owners of the protected study inputs can reproduce all 17 original invocations locally. The verifier checks the frozen plan, transcripts, original modules, stage tests, file manifests and checkpoints. `STUDY` is the original results directory with its runtime and submissions. `FIXTURE` is the enrolled worktree including its original `.git`. Matching historical node IDs and generated file layout requires the recorded Linux system Python 3.14.10 and pytest 9.2.0 environment. The public repository distributes the aggregate and digests. The original transcripts and submitted trees stay with their owner.

```sh
python benchmarks/wheel_pytest_replay/protected.py --study STUDY --fixture FIXTURE --sdist wheel-0.45.1.tar.gz
```

Use `--arm 2-tuple` to check the recovery-sensitive case alone. `--timings` runs three paired timing repetitions with upstream configuration. To match the published four-arm schedule, start one process per arm on a separate physical core with the same affinity for both revisions.
