# Delivery monitor

A known native `179` took 462 invocation-plus-result tokens to position once and process 24 polls. A session that stored a small reusable tool-call helper paid 358 tokens for COPS headers or 439 tokens for a direct MCP projection. For complete delivery metadata, the reusable direct helper came out eight tokens ahead. These are field counts for successful calls on a synthetic workload.

| Interface | Request fields | Delivered text | Combined, o200k | Combined, cl100k |
| --- | ---: | ---: | ---: | ---: |
| `179`, headers | 400 | 62 | 462 | 462 |
| Direct MCP, projected rows | 2,018 | 93 | 2,111 | 2,115 |
| Direct MCP, projected rows, saved identity and tool name | 1,749 | 93 | 1,842 | 1,846 |
| `179`, saved shell helper | 296 | 62 | **358** | **358** |
| Direct MCP, saved projection helper | 346 | 93 | 439 | 443 |
| `679`, full JSON | 400 | 954 | 1,354 | 1,356 |
| Direct MCP, full JSON | 929 | 954 | 1,883 | 1,885 |
| Direct MCP, full JSON, saved identity and tool name | 660 | 954 | 1,614 | 1,616 |
| `679`, saved shell helper | 296 | 954 | 1,250 | 1,252 |
| Direct MCP, saved full-JSON helper | 288 | 954 | **1,242** | **1,244** |

The first two numeric columns use `o200k_base`. A simulation starts with a three-digit tail, delivers six messages over four nonempty pages, and polls an unchanged inbox 20 times. A two-row limit forces one continuation. Callers pass the decimal part of the checkpoint. Pasting the optional trailing `+` for that continuation adds one token. The header comparison preserves message ID, sender, subject, priority, acknowledgement flag, continuation flag and checkpoint. The full-JSON comparison checks equality of all five response fields and every event. Body retrieval is a separate operation.

The numeric arms launch the actual executable through a numeric symlink against a loopback service. Median process-to-result times across the 24 alternating polls in the recorded run were 4.65 ms for headers and 4.29 ms for JSON. Direct JavaScript arms use a deterministic mock of the same successful MCP responses. A JavaScript runner checks each argument and displayed result and gives each arm its own serializable session store. Reusable-helper arms pay to store a fixed local function on the first call and look it up on every call. The projection code runs locally. No external model or Agent Mail account is required.

Discovery can change the result. The example COPS hint in the script is 35 tokens on both encoders. Teaching it once raises the compact-helper total to 393. Inserting it into all 25 requests adds 875. The calculation excludes tool schemas, repeated provider input, caching, failures, model decisions and any time waiting for mail. Calling tools less often, batching them, or running a subscriber outside the agent changes the workload.

An earlier replay inspected 114 genuine unread polls and found three pages with previously unseen lower message IDs. That motivates using a delivery cursor when continuity matters. It does not establish the frequency of this simulated event monitor. [Unread-poll replay](mail-peek-history.md)

## Reproduce

Build the CLI with libcurl and Jansson. Use Node.js and Python with tiktoken installed.

```sh
make build/cops
python benchmarks/mail_events.py
```
