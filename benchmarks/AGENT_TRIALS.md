# Paired coding-agent trials

These trials measure what happens when a coding agent has the option to use cops. Each pair uses one task, one fixture seed and two fresh CLI sessions. Both sessions start from copies of the same fixture, with the same task text, model, effort and timeout. The treatment gains the installed commands and a short discovery hint. Its sandbox permission description also lists the command directory and dispatch counter. Its agent can still choose ordinary shell commands. Keep that attempt in the treatment group whichever commands it chooses.

## Replay an ordinary cohort

Use Linux with working Bubblewrap user namespaces, a standalone Codex CLI, Git and a built cops checkout. From that checkout, check the launcher before running a paid or account-backed session.

```sh
make
python3 benchmarks/check_agent_isolation.py
```

The check uses a temporary credential-free profile and a loopback provider. It places fake cops commands on the host test path and distinctive instructions in both the profile and the parent of the fixture. It checks the initial model request for leaked instructions, exercises command lookup in both the default tool shell and a nested Bash login shell, and compares the two arms' tool schemas. The control must resolve none of the sampled aliases. The treatment must find each one in its staged command directory. The check uses locally cached metadata for the selected model when available and reports when it uses the fallback. With the cohort's model metadata, both arms advertised the same built-in shell, patch, image-viewing, clock and interaction tools. The comparison describes enabling cops in that environment.

For a live trial, authenticate the standalone CLI on the same host. Set `COPS_BENCH_CODEX` if the executable is outside the normal path and `COPS_BENCH_SOURCE` if the built cops runtime is in another checkout. Run the paired runner with a new private output directory. The primary ordinary cohort uses the following parameters.

```sh
python3 benchmarks/agents.py --model gpt-6.2-sol --effort low \
    --seeds 1202 1203 --order-seed 41 --timeout 240 --out ./trial-run
```

Use the model, effort, seeds, order seed and timeout from the published plan to reproduce a particular cohort. The model may produce a different trajectory on a replay. The fixture seed selects task data. It does not seed model sampling. Run the synthetic Agent Mail fixture as a separate cohort because it also measures a service interaction.

The ordinary fixtures cover a Python override edit, batch status, traceback triage, a staged Git release and a shipment tally. The same grader checks the final JSON in both arms. It regenerates the expected values from the seed. The edit task also checks the resulting code. Each pair runs serially. The runner shuffles task order, alternates which arm goes first and reverses each task's first arm on the second seed. The private plan records the schedule, exact treatment hint and source hashes. Record the cops revision, CLI version and test host alongside that plan.

## Read the measurements

- **Correctness** counts passing attempts over all assigned attempts in each arm. Keep timeouts, errors and skipped use of cops visible. Report counts by task before pooling. To describe adoption, inspect the treatment command traces separately.
- **Tokens** come from the Codex CLI's terminal `turn.completed.usage` event. On CLI 0.173.0, a credential-free loopback test sent two Responses requests in one turn with one shell command between them. Codex returned their combined counts once. Total tokens are `input_tokens + output_tokens`. Cached input is a subset of input, and reasoning output is a subset of output. Subtract cached input to report uncached input. The totals include the hint and tool conversations. A missing usage record is unknown. Report coverage and withhold a cohort-wide tokens-per-correct figure when an attempt has unknown usage. With complete coverage, divide the sum over **all** attempts in an arm by the number correct. Billing also depends on the provider's rates. [OpenAI usage definitions](https://developers.openai.com/api/docs/guides/agents-api/observability)
- **Elapsed seconds** run from CLI process launch through exit and process-group cleanup. This captures CLI startup, tool execution, provider latency and any wait for the remote model. Treatment commands run through a dispatch counter, whose overhead is included. Fixture construction and grading happen outside that interval. Report paired differences and the individual observations. The second arm can benefit from a warm OS or provider cache. Counterbalancing and the recorded cache split help reveal this effect. Two seeds per task provide limited evidence about model variability.

`results.jsonl` contains one metrics row per arm. The private run directory retains the prompt, raw CLI events, stderr and available final answer for checking individual rows. Use `--resume` with the original arguments and output directory after an interruption. Report the resulting interrupted row and retain the original plan when extending the experiment with further seeds.
