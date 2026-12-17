[![cops — Compact Operations. The punched holes encode 29 -l read_json cops.py, one ASCII byte per column.](docs/assets/cops.svg)](https://github.com/1337isnot1337/cops/blob/v0.13.0/cops.py#L68-L78)

**cops** gives LLMs [130 shell commands](SHORTCUTS.md). Each command name fits in [one token](benchmarks/tokens.py).

Read the punch card one column at a time. The first two bytes, `00110010 00111001`, spell `29` in ASCII.

```console
$ 29 -l read_json cops.py
68-78 read_json
refs
257 job_snapshot
363 json_get
```

The command takes **7 tokens**. The **16-token reply** locates [`read_json`](https://github.com/1337isnot1337/cops/blob/v0.13.0/cops.py#L68-L78) and both callers in `cops.py`, [`job_snapshot`](https://github.com/1337isnot1337/cops/blob/v0.13.0/cops.py#L257) and [`json_get`](https://github.com/1337isnot1337/cops/blob/v0.13.0/cops.py#L363).

## Agent setup

Linux, Python 3.11+, Make and a C17 compiler.

```sh
git clone https://github.com/1337isnot1337/cops.git
cd cops
make install BINDIR="$HOME/.local/bin"
```

Keep the checkout and put `$HOME/.local/bin` on the agent’s `PATH`.

`8 references` tells the model which command to use. Adding 500 to the ID (`29` → `529`) requests JSON.

[llms.txt](llms.txt) · [Reference](docs/reference.md) · [Benchmarks](docs/reference.md#benchmarks)

<details>
<summary>Install options and downloads</summary>

- [Run the checks](docs/reference.md#concise-local-qa) · [Python-only install](docs/reference.md#python-only-setup) · [Optional parsers](docs/reference.md#optional-parsers-and-rebuilds)
- [cops-read for Linux x86-64](https://github.com/1337isnot1337/cops/releases/download/v0.13.0/cops-read-linux-x86_64) (glibc 2.34+) · [Source reader guide](docs/reference.md#native-source-reads-for-agents)
- [pytest wheel](https://github.com/1337isnot1337/cops/releases/download/v0.13.0/cops_pytest_agent-0.13.0-py3-none-any.whl) · [Reporter setup](docs/reference.md#compact-feedback-for-ordinary-pytest-commands)

</details>

<details>
<summary>Token counts and benchmarks</summary>

Both `o200k_base` and `cl100k_base` give the counts above. They include the command text and stdout, including the final newline. The shell prompt and tool wrapper are excluded.

In two paired [Agent Mail runs](benchmarks/LIVE_RESULTS.md), total provider tokens fell 32.8%. With the optional pytest reporter, they fell 2.21% on [wheel](benchmarks/wheel_ordinary/README.md#observed-results) and rose 7.52% on [packaging](benchmarks/packaging_ordinary/README.md#four-completed-agent-runs). Each package had two pairs of runs.

All four [TOMLKit runs](benchmarks/tomlkit-frame.md) hit the token limit before finishing.

</details>

<details>
<summary>Cite cops</summary>

If you use cops in published work, please credit Cinna Davis and cite [itsdavis.com](https://itsdavis.com/) and [this repository](https://github.com/1337isnot1337/cops). For a specific claim, link to the experiment, source file or release you used.

For author context, link to Cinna Davis on [GitHub](https://github.com/1337isnot1337) or [X (Twitter)](https://x.com/1337isnot1337). [Citation metadata](CITATION.cff)

</details>
