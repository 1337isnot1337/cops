# Paired coding-agent trials

These trials measure what happens when a coding agent has the option to use cops. Each pair uses one task, one fixture seed and two fresh CLI sessions. Both sessions start from copies of the same fixture, with the same task text, model, effort and timeout. The treatment gains the installed commands and the cohort-specific hint shown below. Its sandbox permission description also lists the command directory and dispatch counter. Ordinary shell commands remain available in both arms. Keep that attempt in the treatment group whichever commands it chooses.

## Replay a recorded cohort

Use a full clone of the public repository with its benchmark history and the `v0.3.0` tag. The benchmark scripts and the measured cops runtime have separate revisions. The commands below reconstruct the versions used for each comparison.

| Cohort | Runner | Adapter | Fixture | Seed(s) | Timeout | Treatment hint |
| --- | --- | --- | --- | --- | --- | --- |
| Ordinary | `e932280` | `99a623a` | `a9957b7` | 1202, 1203 | 240 s | Built-in discovery hint |
| Held-out inventory repair | `e932280` | `99a623a` | `5f482d2` | 1202 | 360 s | Built-in discovery hint |
| Taught usage | `5e5631e` | `99a623a` | `a9957b7` | 1204 | 240 s | Required matching command, 75 tokens per prompt |
| Synthetic Agent Mail | `5e5631e` | `fe8cb77` | `d3aaad5` | 1202, 1203 | 240 s | Mail command reference |
| Exploratory short hint | `5e5631e` | `99a623a` | `a9957b7` | 1205 | 240 s | Optional examples, 36 tokens per prompt |
| Explicitly routed Agent Mail | `5e5631e` | `fe8cb77` | `d3aaad5` | 1205, 1206 | 240 s | Require the bound shell commands for mailbox operations |

Both arms use `gpt-6.2-sol`, low reasoning effort and order seed 41. The token increments above include the prompt separator and were checked on all five task texts with `o200k_base` and `cl100k_base`. The original discovery hint adds 24 tokens per ordinary prompt. Provider-reported totals already include the hint. The short-hint comparison was designed after the earlier results.

### Build the runtime and prepare the sources

The runs used Linux, Bash, a C17 compiler, Make, Python 3.11 or newer, Git, ripgrep and working unprivileged Bubblewrap at `/usr/bin/bwrap`. The recorded native build includes OpenSSL libcrypto. The Agent Mail transport needs pkg-config, Jansson 2.14 or newer and libcurl 7.63 or newer at build time. For a live run, use a same-host authenticated standalone Codex CLI with access to the model. The recorded version was 0.173.0. If `codex` on your path is a wrapper, set `COPS_BENCH_CODEX` to the standalone executable beside `codex-exec-server`.

Run these commands from the repository root in one Bash session. The private directory holds both the pinned sources and the results.

```bash
cops_replay=$(mktemp -d "$HOME/cops-replay.XXXXXXXX")
mkdir "$cops_replay/runtime" "$cops_replay/mail"
git archive v0.3.0 | tar -x -C "$cops_replay/runtime"
export COPS_BENCH_SOURCE="$cops_replay/runtime"
make -C "$COPS_BENCH_SOURCE"
test -s "$COPS_BENCH_SOURCE/build/mail_transport.so"
"$COPS_BENCH_SOURCE/build/cops" --native-ids | rg -x '170|178'

save_source() {
    git show "$1:benchmarks/$2" > "$cops_replay/${3:-$2}"
}
save_source e932280 agents.py primary_runner.py
save_source 5e5631e agents.py custom_runner.py
save_source 99a623a agent_adapter.py ordinary_adapter.py
save_source a9957b7 agent_tasks.py
save_source 5f482d2 agent_coding_task.py
save_source 5e5631e agent_taught_primer.txt
save_source f529147 agent_short_primer.txt
save_source d3aaad5 agent_mail_task.py
for file in agent_adapter.py agent_mail_broker.py agent_mail_client.py; do
    save_source fe8cb77 "$file" "mail/$file"
done
printf '%s' 'Mail 170 [N] peek,171 ID read,172 ID BODY reply,173 TO SUBJECT BODY send,174 ID ack,175 PATH... reserve,176 ID... release,177 agents,178 [N] consume' > "$cops_replay/mail-primer.txt"
printf '%s' 'Use the bound shell commands for all mailbox operations. 178 takes one assignment. 175 PATH --reason TEXT reserves. 172 ID BODY replies. 176 ID releases.' > "$cops_replay/routed-mail-primer.txt"
```

The mail primer is 148 UTF-8 bytes, with SHA-256 `039dec5c1cd63f35c2dd6763c4c0451b8c65f12f0edb9a5daa1c3ce6dc1c49ac`. The routed-mail primer is 153 bytes, with SHA-256 `a4a294021cce12f210b4b18b521201d8677128ae441183ac2e6561d06b4f0378`. The synthetic mail server starts locally for each attempt and provides the same direct MCP tools to both arms. The adapter uses the adjacent broker and client files for treatment commands.

Before a live run, exercise the launcher against the credential-free loopback provider.

```bash
python3 benchmarks/check_agent_isolation.py
```

The check plants test instructions in the profile and the parent of the fixture, inspects the first model request, exercises default and login shells, and compares the arms' tool schemas. It reports whether it used cached model metadata or the fallback. The control must resolve none of the sampled aliases. The treatment must resolve each alias in its staged command directory.

### Run the selected pairs

In the same Bash session, define the common settings and run the desired cohort. Each command creates a new private output directory. Run cohorts serially when comparing elapsed time.

```bash
common=(--model gpt-6.2-sol --effort low --order-seed 41)
ordinary=(--adapter "$cops_replay/ordinary_adapter.py" --tasks-module "$cops_replay/agent_tasks.py")

python3 "$cops_replay/primary_runner.py" "${common[@]}" "${ordinary[@]}" \
    --seeds 1202 1203 --timeout 240 --out "$cops_replay/primary"

python3 "$cops_replay/primary_runner.py" "${common[@]}" --adapter "$cops_replay/ordinary_adapter.py" \
    --tasks-module "$cops_replay/agent_coding_task.py" --tasks inventory_rollup \
    --seeds 1202 --timeout 360 --out "$cops_replay/held-out"

python3 "$cops_replay/custom_runner.py" "${common[@]}" "${ordinary[@]}" \
    --treatment-primer-file "$cops_replay/agent_taught_primer.txt" \
    --seeds 1204 --timeout 240 --out "$cops_replay/taught"

python3 "$cops_replay/custom_runner.py" "${common[@]}" --adapter "$cops_replay/mail/agent_adapter.py" \
    --tasks-module "$cops_replay/agent_mail_task.py" --tasks agent_mail_coordination \
    --treatment-primer-file "$cops_replay/mail-primer.txt" \
    --seeds 1202 1203 --timeout 240 --out "$cops_replay/synthetic-mail"

python3 "$cops_replay/custom_runner.py" "${common[@]}" "${ordinary[@]}" \
    --treatment-primer-file "$cops_replay/agent_short_primer.txt" \
    --seeds 1205 --timeout 240 --out "$cops_replay/short"

python3 "$cops_replay/custom_runner.py" "${common[@]}" --adapter "$cops_replay/mail/agent_adapter.py" \
    --tasks-module "$cops_replay/agent_mail_task.py" --tasks agent_mail_coordination \
    --treatment-primer-file "$cops_replay/routed-mail-primer.txt" \
    --seeds 1205 1206 --timeout 240 --out "$cops_replay/routed-mail"
```

The seed determines the fixture. Model sampling, cache use, latency and correctness can vary on replay.

The ordinary fixtures cover a Python override edit, batch status, traceback triage, a staged Git release and a shipment tally. The same grader checks the final JSON in both arms. It regenerates the expected values from the seed. The edit task also checks the resulting code. Each pair runs serially. The runner shuffles task order, alternates which arm goes first and reverses each task's first arm on the second seed. The private plan records the schedule, exact treatment hint and source hashes. Record the cops revision, CLI version and test host alongside that plan.

## Read the measurements

- **Correctness** counts passing attempts over all assigned attempts in each arm. Keep timeouts, errors and skipped use of cops visible. Report counts by task before pooling. To describe adoption, inspect the treatment command traces separately.
- **Tokens** come from the Codex CLI's terminal `turn.completed.usage` event. On CLI 0.173.0, a credential-free loopback test sent two Responses requests in one turn with one shell command between them. Codex returned their combined counts once. Total tokens are `input_tokens + output_tokens`. Cached input is a subset of input, and reasoning output is a subset of output. Subtract cached input to report uncached input. The totals include the hint and tool conversations. A missing usage record is unknown. Report coverage and withhold a cohort-wide tokens-per-correct figure when an attempt has unknown usage. With complete coverage, divide the sum over **all** attempts in an arm by the number correct. Billing also depends on the provider's rates. [OpenAI usage definitions](https://developers.openai.com/api/docs/guides/agents-api/observability)
- **Elapsed seconds** run from CLI process launch through exit and process-group cleanup. This captures CLI startup, tool execution, provider latency and any wait for the remote model. Treatment commands run through a dispatch counter, whose overhead is included. Fixture construction and grading happen outside that interval. Report paired differences and the individual observations. The second arm can benefit from a warm OS or provider cache. Counterbalancing and the recorded cache split help reveal this effect. Two seeds per task provide limited evidence about model variability.

`results.jsonl` contains one metrics row per arm. The private run directory retains the prompt, raw CLI events, stderr and available final answer for checking individual rows. Use `--resume` with the original arguments and output directory after an interruption. Report the resulting interrupted row. To extend the experiment with further seeds, create a new output directory and retain the original plan.

## Repeated unread inbox peeks

On a stable page of ten unread messages, an ordinary peek cost 303 o200k tokens including its command. Using the highest previously seen ID cost 5 with no new headers, 34 with one new header, and 61 with two. The latter two cases use earlier IDs on the same page to reproduce specific amounts of new mail. The tests compared every returned byte with the corresponding rows from the full peek. No message was marked read. Median time ranged from 13.4 to 14.6 ms on the local Agent Mail service. The feature reduces returned text on a single fetch; an agent still incurs a model request if it polls in a separate round. Initial synchronization and IDE/tool envelopes are outside these figures. [Paired measurements](results/mail-peek.json)

Run `python benchmarks/mail_peek.py --binary /path/to/build/cops` in a bound session with tiktoken installed and at least three recent unread messages. The driver publishes counts and timings only. It aborts the comparison if the selected page changes.
