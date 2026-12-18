# Can an agent fix a real C and Python regression?

Start both workers from an isolated Git snapshot of `c7257a2a1f12c52906614543d7f112c5605efb40`
(tree `5b7c76a05d3818aadf432469a60fe4f3ff8cee4a`). Exclude later history,
the caller's COPS installation, the oracle and other submissions. The
[brief](brief.txt) and [hints](hints.txt) are identical for both groups.
Render initial prompts on the caller's side from the current checkout.

```sh
python benchmarks/count_workflow.py "$FIXTURE" shell
python benchmarks/count_workflow.py "$FIXTURE" cops
```

The shell worker reads and edits the fixture. COPS selects five files by
symbol and line range and requests a patch from a read-only worker. For
both groups, run the same checks after submission and allow one repair
on rejection or failed checks. Charge all attempts, including the cost of
providing evidence. Reverse the group order for the second pair.

## Check each submission

Build in a fresh sandbox without network or credentials. Keep the original
tests and build configuration read-only. Reject unrelated changes. Run the
original and authored tests separately using Python 3.14, ripgrep 16, a C17
toolchain, Jansson and pytest. Both must collect tests and pass.

```sh
export PYTHONDONTWRITEBYTECODE=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
make -j1 build/cops
build/cops --native-ids | tr ' ' '\n' | grep -qx 10
python3 -B -m pytest -q -p no:cacheprovider --tb=short tests/test_match_context.py
python3 -B -m pytest -q -p no:cacheprovider --tb=short tests/test_directory_totals.py
```

## Independent grade

Require a real assertion failure from the new tests on the clean original,
with no setup or collection errors. Check the guide and search changes.
Separately run `python3 -IB "$ORACLE" "$CHECKOUT"` with absolute paths to
[oracle.py](oracle.py) and the built submission in an isolated Linux
environment. Do not send these outcomes to the workers.

The oracle counts bytes from the actual ripgrep process, even if its
consumer stops reading. A synthetic ambiguous summary checks recovery.
Both entry points must pass the 17 cases, including two transfer bounds.
An incomplete run is an error. Check the oracle itself against the starting
tree and the historical repair `a3ee7710578c836fea96f6ffcaf33d4baa054270`.
In the [reference measurements](../results/directory-oracle.json) the
starting tree failed only the transfer bounds. The repair passed all 34
checks. These byte counts describe the child process pipe. Network traffic is outside this measurement.
