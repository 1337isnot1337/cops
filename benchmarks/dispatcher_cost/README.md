# The cost of one deferred COPS tool

Two installed clients each performed 24 successful worktree-root lookups in fresh local sessions. The shell and the single-function MCP fixture invoked the same native COPS executable and returned the same path. With one discovery request, the MCP route cost more on both clients through all 24 calls. This test measures the cost of expressing and delivering a read. It uses scripted model responses and a fixed trajectory.

| Client and route | Extra tokens for 1 read | Extra for 8 | Extra for 24 |
|---|---:|---:|---:|
| Codex, MCP with lookup | +13,621 to +13,628 | +14,308 to +14,361 | +11,424 to +11,599 |
| Codex, known MCP call | −11 to +42 | −766 to −562 | −6,885 to −6,297 |
| Codex, shell returning stdout | −35 to −27 | −1,193 to −1,104 | −9,568 to −9,235 |
| Claude Code, MCP with lookup | +19,844 | +21,566 | +28,404 |
| Claude Code, known MCP call | +31 | +591 | +4,567 |

Each cell compares against the same client's ordinary shell tool and includes the first request. Ranges span two runs. Claude Code's ordinary Bash tool already returned the path as text. Its deferred tool lookup made the MCP schema part of later requests. On Codex, wrapping the shell result in the ordinary `text(await tools.exec_command(...))` included timing, exit status and a random chunk ID. Returning stdout alone cost less on these successful lookups. An agent that needs the exit status, session ID or truncation metadata needs to preserve those fields. The existing shell benchmarks exercise errors and retries. [Shell result recovery](../exec_receipts/README.md)

Both clients deferred the configured tool. On an otherwise idle first request, registering the fixture added 26 tokens on Codex after holding random message IDs constant, and seven on Claude Code. The substantial cold cost came from sending another full model context to discover the function. Codex exposed its namespace to the first request. Claude Code named the deferred tool in its initial messages. The lookup arms already knew which name to search for. In the known-call arms the scripted response supplied the tool name and arguments without loading its schema, an optimistic assumption for a fresh model.

## Measurement and reproduction

The provider ran on loopback inside a fresh Bubblewrap network namespace with an empty home. The fixture accepted one fixed operation, numeric COPS command `33`. Each shell response and each MCP response was checked for the expected root. The MCP process independently recorded every execution. Both clients were configured exactly once per fresh session. The three shorter columns are prefixes of the 24-read sessions. The model's closing acknowledgment was identical in all arms.

The token proxy sums compact JSON for each actual request's messages, instructions and available tools, plus the generated name and arguments of each tool call once. Previously generated calls are charged again whenever the client repeats them as input. The receipts retain totals with the original identifiers and with Codex's random message IDs fixed. Client and provider metadata, unobserved provider formatting, caching, and identical closing text are excluded. Both clients use the local o200k_base encoding here. Claude billing and OpenAI billing can differ from these counts. There were zero paid calls, and a model's discovery choices or task success can change the result. [Per-request measurements](results.json)

On Linux, build the native executable with `make`. Use a Python environment with `tiktoken`. Supply a local Codex standalone release directory or Claude Code executable. Each invocation below prints only token counts. The probe discards private temporary request bodies.

```sh
python benchmarks/dispatcher_cost/probe.py codex stock --client-path "$CODEX_RELEASE"
python benchmarks/dispatcher_cost/probe.py codex lean --client-path "$CODEX_RELEASE"
python benchmarks/dispatcher_cost/probe.py codex cold --client-path "$CODEX_RELEASE"
python benchmarks/dispatcher_cost/probe.py claude cold --client-path "$CLAUDE_BINARY"
```

Use `known` for a pre-known function call. Use `idle --calls 0` and `stock --calls 0` for the registration comparison. The shipped runs used Codex 0.173.0 and Claude Code 2.1.335.
