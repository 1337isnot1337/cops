# TOMLKit shell result framing study

This prospective four-attempt study asks whether an optional Code Mode recipe reduces total provider tokens for a correct three-stage coding task. Each fresh agent receives the same TOMLKit maintenance briefs on the same continuing thread. The two treatment sessions receive the 87-token guide once, appended to the first brief. The guide offers the literal COPS helper. Agents can choose any ordinary shell or patch operations. A client may replay that first guide on every later request. The provider’s cumulative usage includes those replays and any registration or lookup.

## Registration and outcomes

The serial order is plain, frame, frame, plain. Both arms run the same standalone Codex package, ordinary tool schemas, low effort, four CPU cores, static filesystem permissions, upstream-supported pytest 7.4.4 and per-attempt fresh worktree and home. The treatment is the only prompt difference. There is one enrolled attempt per position, with no replacements. Each milestone has a 600-second model-turn deadline. The supervisor stops an attempt when distinct cumulative usage receipts reach 64 or observed input plus output reaches 1,000,000. Receipt limits apply after responses arrive. Token overshoot, startup, partial responses and cleanup time are reported where observable. A termination before a receipt can leave the final partial charge unknown.

Primary correctness requires passing the frozen mechanical panels at all three checkpoints. Each stage runs all 1,422 pristine upstream tests, all official regressions through that milestone (12, 14 and 15), and independent public-behavior cases (2, 4 and 6). Only the submitted production package is mounted into trusted tests. Blinded authored-test coverage is a separate assessment. Its rubric, briefs and source digest freeze before enrollment. Unfinished attempts contribute their observed costs. Missing grades and usage remain explicit. Per-arm pooled tokens per correct task divide **all** enrolled costs by the number of fully correct tasks when costs and grades are available.

Report all four attempts individually, both pair differences, elapsed times, cumulative input/cached input/output, provider response counts, actual shell starts and outer tool calls. Report whether each agent used at least 36 shell calls as a descriptive workload check. Every enrolled attempt remains in its assigned arm regardless of command count or recipe use. Record first-class shell starts separately from JS tool wrappers and calls that batch multiple shell commands. The private raw app-server receipts permit counting lexical occurrences of the exact recommended setup, recognisable helper calls, and returns with a recognizable frame. They cannot determine the semantic intent of arbitrary generated JavaScript. Two pairs support an exploratory comparison only.

## Inputs and private execution

Prepare a new private output directory from local full upstream checkouts and the four published wheels listed in `wheels.json`. Each repository commit and tree and every wheel digest is verified. Candidate Git history contains one synthetic baseline commit, including its pinned conformance data. The three official fix objects, upstream object stores, remotes and host checkout are unavailable to the agent. The grader and references live outside the candidate shell. The original authors and licenses remain in both upstream projects. [TOMLKit source](https://github.com/python-poetry/tomlkit/tree/29c31d2d08f6e6070345e07c8e0a0b9bb8a2ed85) · [TOML conformance corpus](https://github.com/BurntSushi/toml-test/tree/08ed8697864548b3cdb4b8decbf496bef47e1c82).

```sh
python fixture.py --source "$TOMLKIT" --conformance "$SUITE" --wheels "$WHEELS" --out "$PREPARED"
python wire.py --prepared "$PREPARED" --release "$CODEX_RELEASE" frame
python study.py freeze --prepared "$PREPARED" --trial "$TRIAL"
python study.py check --prepared "$PREPARED" --trial "$TRIAL"
```

The loopback control accepts `plain`, `frame`, `cap-requests` and `cap-tokens`. It uses an empty temporary credential store and an isolated network. The live controller uses the original same-host credential directory at its canonical path with refresh support. No credential is copied into the study. The agent shell has no path to the store and no external network route. The runner checks both command namespaces and equivalent controller launch settings at freeze. The synthetic baseline is rebuilt and checked before each attempt. A trial’s private `host.json` pins the chosen original store directory identity and client path. Keep that file, the blinded key, raw events, patches and authored submissions private.

Upon enrollment authorization, run `taskset -c 0-3 python study.py run --prepared "$PREPARED" --trial "$TRIAL" --arm "$NEXT"` once per registered position. One exclusive lock enforces serial order. Each enrolled position retains its own start receipt, raw events and terminal status. Stored `rawResponse/completed`, `rawResponseItem/completed` and usage updates enable an independent review of the wrapper, inner shell and full conversation costs.

```sh
python grade.py --prepared "$PREPARED" --submission "$TRIAL/submissions/$ARM/milestone-$STAGE" --stage "$STAGE" --expected-digest "$SHA" --out "$GRADES/$ARM/milestone-$STAGE"
python review.py export --prepared "$PREPARED" --trial "$TRIAL" --keys "$TRIAL/key.json" --arm "$ARM" --stage "$STAGE" --out "$BLINDED"
python report.py --trial "$TRIAL" --grades "$GRADES"
```

Assign the reviewer only the anonymized export. It contains the source/test/docs files, their relative-path changes, the brief and conservative summaries of direct final-stage pytest invocations. Resolve test-support files outside the conventional source tree privately if needed. Withhold grades, logs, arm metadata, timestamps and the linking key until the review is sealed. [Authored-test rubric](RUBRIC.md)
