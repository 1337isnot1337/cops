# Reproduce the child-traceback repair benchmark

In two counterbalanced pairs, four fresh agents repaired the same two bugs. One quiet pytest reporter abbreviated a subprocess stderr comparison. The enhanced reporter included the inner source frame and exception. All four repairs passed 238 checks. The enhanced pair used 302,963 total provider tokens across 20 requests, compared with 483,916 across 27 requests for the original. Uncached input increased from 29,987 to 36,184 tokens. The second enhanced run took 2.80 seconds longer than its paired control. Per-run usage, timings, grades and diagnostic activations are in [results.json](results.json).

## Build the buggy checkout

Use Bash on Linux. From the root of the cops checkout, prepare a fresh source tree. The patch contains the release candidate's four changed application modules, two changed test modules and pytest configuration. Upstream remains under its [BSD license](UPSTREAM-LICENSE). The original authors are credited in that license. [python-dotenv v1.0.1](https://github.com/theskumar/python-dotenv/tree/d6c0b9638349a7dd605d60ee555ff60421c1a594)

```bash
cops_repo=$PWD
study=$cops_repo/benchmarks/child-trace-repair
scratch=$(mktemp -d)
git clone -q https://github.com/theskumar/python-dotenv.git "$scratch/work"
cd "$scratch/work"
git checkout -q --detach d6c0b9638349a7dd605d60ee555ff60421c1a594
git apply --check "$study/fixture.patch"
git apply "$study/fixture.patch"
sha256sum --quiet -c "$study/SOURCE.sha256"
python3.14 -m venv "$scratch/env"
source "$scratch/env/bin/activate"
python -m pip install pytest==9.2.0 click==8.5.1 ipython==9.18.1
python -m pip install --no-deps -e .
python -m pip download --only-binary=:all: --no-deps -d .bench sh==2.2.2
```

The model used CPython 3.14.10 and the sh wheel with SHA-256 `e0b15b4ae8ffcd399bc8ffddcbd770a43c7a70a24b16773fbb34c001ad5d52af`. The package environment must make Click available to child interpreters. The regression tests set their own `PYTHONPATH`.

## Run each frozen reporter

Extract the exact two modules per arm from the cops Git object database. The two revisions are `bafb134` and `86efda4`. The blob hashes also work in repositories that cherry-picked those commits.

```bash
mkdir "$scratch"/{old,new}
git -C "$cops_repo" cat-file blob 593fd74d4911f6e822687c17a57b233438cf708d > "$scratch/old/cops_pytest.py"
git -C "$cops_repo" cat-file blob 3432a75a96430b9096c122603c0c7b42e8b07642 > "$scratch/old/cops_pytest_agent.py"
git -C "$cops_repo" cat-file blob 5009cdad7bf63ca5ab208b772864eac30f13c2ec > "$scratch/new/cops_pytest.py"
git -C "$cops_repo" cat-file blob 326c5f0ea791a0f97a79dff5e59281d44981d29e > "$scratch/new/cops_pytest_agent.py"
set -o pipefail
export PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTEST_PLUGINS=cops_pytest_agent
for reporter in old new; do
    PYTHONPATH="$scratch/$reporter" python -m pytest -q -k rename_check | cat
done
```

Both runs should exit 1 with 13 failed and 4 passed. The pipe selects the quiet compact reporter. The enhanced output names the manifest parser and the `TypeError` from calling `isinstance`. Fix that first error to expose the second child traceback, then apply the rest of the known repair.

```bash
export PYTHONPATH="$scratch/new"
git apply "$study/control-list.patch"
python -m pytest -q -k rename_check | cat
git apply "$study/control-set.patch"
python -m pytest -q -k rename_check | cat
python -m pytest -q | cat
```

The intermediate checkout yields 12 failed and 5 passed and identifies a `TypeError` in the Click `set` command. After both patches, expect 17/17 targeted and 202/202 collected tests to pass. Independent grading used those 17 cases from a separate immutable test copy plus 149 original compatibility cases and 72 lifecycle cases. Use the existing stage-three verifier on the repaired source with an untouched upstream checkout to replay the latter 221. [Verifier setup and dependency versions](../dotenv_lifecycle/README.md)

## Repeat the live comparison

[The frozen plan](plan.json) gives the exact prompt, model, effort, arm order, timeout and plugin checksums. Start four independent fresh agent sessions in order old, new, new, old. Give each the buggy checkout and the same prompt, with the selected reporter installed in its own site-packages. Keep the plan, repair, grader and alternative reporter outside the model's workspace. Use the same visible module names, shell environment and tools in every arm. Keep failed attempts, record complete provider usage and grade every submitted tree against immutable tests. The four historical runs used piped subprocess output, shared-host time on two CPUs, no practice turn and no command quota.

The public patch reconstructs the application and test files byte for byte. The original whole-tree hash also covered prepared documentation, the offline wheel, file modes and local Git metadata. The published aggregate includes every live outcome. The original raw sessions were private. Model sampling, host load and cache state can change the result of a new trial. This deliberately selected subprocess-diagnostic task measures that use case.
