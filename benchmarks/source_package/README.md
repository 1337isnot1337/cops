# Optional source reader on a three-stage release

This exploratory pair compares a fresh ordinary shell to a fresh agent offered the grouped source reader. Both agents maintain the same python-dotenv 1.0.1 checkout over three requests in one conversation. Both receive the same opt-in v0.6.0 pytest reporter. Only the offered-reader arm gets the `r` executable, a private empty history and one optional sentence in the first request. The sentence adds 32 tokens to that request under `o200k_base`. Each agent chooses its own commands.

The primary metric is total provider input plus output per three-stage release passing every held-out milestone. Cached input is part of total input. The trial retains incomplete attempts and reports both cost and correctness separately when an arm fails. Seed 20261203 selects offered reader first and plain shell second. The exact prompts, order, fixture, candidate binary, reporter modules, harness, independent grader hashes and per-turn deadline were registered before either session. [Registered plan](plan.json)

## Observed pair

Both releases passed all 609 held-out checks. The agent offered the reader completed the work with ordinary commands throughout. Its private source history stayed empty, and the trace contains zero reader commands or returned references. The first provider request contained 10,785 input tokens in the offered-reader arm and 10,752 in the control. [Aggregate results](results.json)

| Metric | Ordinary shell | Reader offered |
| --- | ---: | ---: |
| Provider input + output per correct release | 844,190 | 642,666 |
| Cached input | 770,944 | 584,960 |
| Uncached input | 56,422 | 41,655 |
| Output | 16,824 | 16,051 |
| Active model and tool seconds | 385.02 | 370.61 |
| Process wall seconds | 386.5 | 372.0 |
| Provider requests | 29 | 24 |
| Tool calls | 35 | 31 |
| Shell calls / written commands | 22 / 53 | 12 / 34 |
| Stage checks | 187/187, 201/201, 221/221 | 187/187, 201/201, 221/221 |

The offered-reader run used 201,524 fewer provider tokens (23.87%) and finished 14.41 active seconds sooner (3.74%). Reader output compression contributed zero tokens in this pair. Stage three accounts for 178,569 tokens of the difference. Its ordinary-shell agent made ten provider requests and the offered-reader agent made six. Choices elsewhere in the two conversations changed how often earlier context entered requests. Both releases also passed checks of their documented CLI examples and all newly contributed tests on their own implementations (60 in the ordinary arm and 51 in the offered arm).

## Reproduction

The original provider sessions used harness revision `a58ab97`. A new trial records the hashes of the runner and grader used for that trial. [Original enrollment source](https://github.com/1337isnot1337/cops/tree/a58ab97/benchmarks/source_package)

Use the previously documented pristine fixture and independent grader dependencies. The enrollment uses Linux, Bubblewrap, a working Codex device login on its own host and a built reader with the registered SHA-256. Private histories, traces and submitted work stay outside the repository. [Fixture preparation and grader setup](../dotenv_lifecycle/README.md) · [Registered Linux x86-64 binary](https://github.com/1337isnot1337/cops/releases/download/v0.7.0/cops-read-linux-x86_64)

```bash
args=(--candidate /path/to/v0.6.0 --reader /path/to/frozen/cops-read
      --fixture /path/to/prepared-dotenv --out /path/to/new-private-results)
python3 benchmarks/source_package.py plan "${args[@]}"
python3 benchmarks/source_package.py check "${args[@]}"
python3 benchmarks/source_package.py preflight "${args[@]}"
```

Run each arm in a separate persistent user service with the same device login, executable and CPU affinity. Wait for each service to finish. Specify the paths for this host in the service environment. Only the app-server sees the login. The isolated model shell sees the coding fixture, ordinary tools and its assigned treatment.

```bash
for arm in 1-auto 1-plain; do
  systemd-run --user --wait --collect -p Type=exec -p UMask=0077 \
    -p 'CPUAffinity=0 1 2 3' --setenv="CODEX_HOME=$CODEX_HOME" \
    --setenv="COPS_BENCH_CODEX=$COPS_BENCH_CODEX" \
    /usr/bin/python3 -u "$PWD/benchmarks/source_package.py" run --arm "$arm" "${args[@]}"
done
```

The runner saves a snapshot and usage deltas at each milestone. It flushes raw events as they arrive and synchronizes usage receipts to disk. The runner verifies input digests before enrollment. It refuses to overwrite an existing attempt. For grading, use Python with `tree-sitter`, `tree-sitter-bash` and `tiktoken`. Run after both arms at ordinary process priority. The verifier checks 187, 201 and 221 cases on the three saved snapshots.

```bash
python3 benchmarks/report_source_refs.py --out /path/to/new-private-results \
    --upstream /path/to/pristine-upstream --deps /path/to/grade-dependencies \
    --python-prefix /path/to/grading-python
python3 benchmarks/source_package/export.py /path/to/new-private-results new-aggregate.json
```

Provider receipts measure actual interaction costs, including the first-turn guide. Marker expansion estimates measure the visible text of saved tool outputs using `o200k_base`. Report those metrics separately. One pair cannot establish an average saving across tasks or models.
