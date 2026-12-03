# Cost of explicitly selecting shell defaults

On Linux Codex 0.172.0 and 0.173.0, an ordinary `tools.exec_command({cmd})` and an explicit `yield_time_ms:10000` both yielded a live session at 10.0 seconds for an 11.5-second command. Polling each session returned exit 0. A short command that exited 7 returned that status directly in both forms. Omitting this field saves the input tokens on a call that wants the default wait.

Keep an intentional output cap. When a command produced 72,001 ASCII characters, the omitted `max_output_tokens` returned all 72,001 to Code Mode. The same command with `max_output_tokens:10000` returned 40,102 characters including the truncation marker. Both reported 18,001 original tokens. The cap comparison uses the complete string accessible to the JavaScript caller. What a model subsequently sees also depends on what that caller prints.

## How often it occurred

Across the frozen 633-file holdout used for the [wrapper study](README.md), 16,010 completed JavaScript tool calls contained 18,844 explicit ten-second wait fields. Removing those fields and their separators would shorten the submitted JavaScript by 128,713 tokens on either tokenizer. The AST pass kept literal, statically named arguments, preserved the rest of the input, reparsed it, and matched every expected shell command to a completed event. It excluded ambiguous matches and cells whose nested calls could not all be confirmed. A cell could contain several shell calls. There were 1,071 nonzero child exits in the retained cells.

The historical total cannot be assigned to current installations. Of those fields, 13,047 came from sessions recorded under versions 0.154.0, 0.162.1 or 0.163.0. The holdout contained only 15 matched uses across four sessions recorded under 0.172.0, worth 93 tokens, and zero under 0.173.0. The separate 80-file development sample contributed one matched field under 0.170.0. No older client was tested here. No agent was taught to omit the parameter and no provider token or wall-time saving was observed. A standing instruction aimed at this older pattern would also be read by sessions with zero eligible calls.

## Repeat the runtime check

Use an installed Linux standalone release with `bin/codex`, Python, Git and bubblewrap. The probe starts a real client with an empty credential store and an isolated loopback response server. It executes four shell processes to check waiting and two to compare output limits, and prints only aggregate results. It takes about 12 seconds of shell time.

```sh
python benchmarks/code_mode_wrappers/default_probe.py /path/to/installed/release
```
