# Stock pytest and installed COPS on a three-stage wheel release

Four independent coding sessions performed the same unpack, pack and retag
milestones on wheel 0.45.1. Each included public APIs, CLI changes, documentation
and regression tests. The checkout included three seeded defects. Its upstream
pytest configuration, including `-rsfE`, was byte-for-byte original. Both groups
used the identical [stage briefs and independent grading criteria](../wheel_tuple/README.md).

The stock group had ordinary pytest and no COPS package, commands or environment
switch. The COPS group used the pytest reporter built from commit
`b9b20faeb4e5dff79726ab12af4ad25f50a2b479`, installed from its wheel using pip
and enabled with `COPS_PYTEST=1`. The model got its normal shell and edit tools,
no special commands, no onboarding and no suggestion to use `-q`. Both groups
used `PYTHONPATH=/work/src` to import their checkout. A neutral observation
plugin counted actual pytest invocations in both groups.

Before using the provider, normal piped pytest, quiet pytest, a failing CLI
subprocess, project-requested skip details and explicit skip reporting were
checked in each runtime. Only COPS auto-discovered the installed pytest11 entry
point. Skip reasons and exit statuses were preserved in both groups. A real
client pointed at a local mock produced identical first-request contents and
tool schemas after excluding message IDs. The genuine provider can still report
slightly different first-request token counts across independent sessions.

## Reproduction

Use the wheel sdist and requirements from the [wheel trial](../wheel_tuple/README.md).
Also install pip and setuptools in the local benchmark environment for building
the optional, pinned COPS wheel. The COPS build and install run offline in a
private directory. The enrolled harness commit was `6885175`; the merged harness
also supports existing COPS experiments. Host-level provider credentials stay
in the original login location. Keep raw events and submitted trees private.

```sh
python benchmarks/wheel_ordinary.py prepare --fixture "$FIXTURE" --archive "$ARCHIVE"
python benchmarks/wheel_ordinary.py plan --fixture "$FIXTURE" --out "$OUT"
python benchmarks/wheel_ordinary_probe.py --root "$OUT" --fixture "$FIXTURE" --original "$ORIGINAL" --out "$PROBES"
python benchmarks/wheel_ordinary_schema.py --root "$OUT" --fixture "$FIXTURE" --out "$SCHEMA"
python benchmarks/wheel_ordinary.py check --fixture "$FIXTURE" --out "$OUT"
taskset -c 0-3 python benchmarks/wheel_ordinary.py run --fixture "$FIXTURE" --out "$OUT"
python benchmarks/wheel_ordinary_report.py --root "$OUT" --original "$ORIGINAL" --grades "$OUT/grades" --out "$OUT/report.json"
python benchmarks/wheel_ordinary_outputs.py --root "$OUT" --canary "$PROBES/summary.json" --schema "$SCHEMA/summary.json" --out results.json
```

The four sessions were enrolled before the first provider call in shell/COPS,
COPS/shell order and ran serially under a persistent service. Release success
requires passing all three saved milestones. The denominator counts all enrolled
provider input, including cached tokens, plus output, per correct release.
Command output sizes use the local `o200k_base` tokenizer. A shell item containing
pytest can also contain adjacent commands. Each milestone was graded against
upstream library tests with original project configuration, immutable CLI
regressions, and independently generated wheels. The checker also checked
for changed tests and runnable examples.
