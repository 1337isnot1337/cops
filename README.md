<p align="center">
  <img src="docs/assets/cops.svg" width="100%" alt="cops · Compact Operations. Running 25 build.log shows the failing line, exception and source from a Python traceback.">
</p>

<p align="center"><strong>One-token shell commands for LLMs</strong></p>

<p align="center">
  <a href="llms.txt">llms.txt</a> &middot;
  <a href="SHORTCUTS.md">Commands</a> &middot;
  <a href="docs/reference.md">Guide</a> &middot;
  <a href="#benchmarks">Benchmarks</a>
</p>

## Agent setup

Linux · Python 3.11+ · Make · C17 compiler

```sh
git clone https://github.com/1337isnot1337/cops.git
cd cops
make install BINDIR="$HOME/.local/bin"
```

Keep the checkout in place. Add `$HOME/.local/bin` to the agent’s `PATH` and [run `23`](docs/reference.md#concise-local-qa) to verify the installation.

<details>
<summary>Other install options and downloads</summary>

- [Python-only install](docs/reference.md#python-only-setup) · [Optional parsers](docs/reference.md#optional-parsers-and-rebuilds) · [All releases](https://github.com/1337isnot1337/cops/releases)
- [Download cops-read for Linux x86-64](https://github.com/1337isnot1337/cops/releases/download/v0.13.0/cops-read-linux-x86_64) (glibc 2.34+) · [Source reader guide](docs/reference.md#native-source-reads-for-agents)
- [Download the pytest wheel](https://github.com/1337isnot1337/cops/releases/download/v0.13.0/cops_pytest_agent-0.13.0-py3-none-any.whl) · [Reporter setup](docs/reference.md#compact-feedback-for-ordinary-pytest-commands)

</details>

## What the model sees

The LLM uses its existing shell tool. It looks up a command with `8`, then calls the ID directly. Adding `500` to the ID requests JSON.

```console
$ 8 git branch
34 # repo branch
35 # repo upstream
44 # repo refs

$ 34
main

$ 534
{"branch":"main"}
```

| Agent command | Returned to the model |
| --- | --- |
| `25 build.log` | Python exception, location and source line |
| `29 read_diff` | Definition and references |
| `51 -l3` | Git changes, whitespace checks and three recent commits |
| `3 run.json status` | Value of the `status` field |
| `26 tests` | pytest counts and a log path on failure |

[Source reads](docs/reference.md#native-source-reads-for-agents) · [Agent Mail](docs/reference.md#agent-mail) · [Actions](docs/reference.md#github-issues-and-actions-runs) · [SSH](docs/reference.md#ssh-and-remote-inspection)

## Benchmarks

`25 build.log` takes **3 tokens**. The equivalent `cops tb --statement build.log` takes **7**. Both counts hold for `o200k_base` and `cl100k_base`.

Each task ran twice with standard tools and twice with cops. The Agent Mail trials used numeric commands. The release trials used the optional pytest reporter.

| Task | Provider tokens | Wall time |
| --- | ---: | ---: |
| [Agent Mail](benchmarks/LIVE_RESULTS.md) | −32.8% | −22.4% |
| [wheel release](benchmarks/wheel_ordinary/README.md#observed-results) | −2.21% | +1.56% |
| [packaging release](benchmarks/packaging_ordinary/README.md#four-completed-agent-runs) | +7.52% | +6.25% |

[Methods and results](docs/reference.md#benchmarks) · [Unfinished TOMLKit runs](benchmarks/tomlkit-frame.md)

<details>
<summary>Cite cops</summary>

If you use cops in published work, please credit Cinna Davis and cite [itsdavis.com](https://itsdavis.com/) and [this repository](https://github.com/1337isnot1337/cops). For a specific claim, link to the experiment, source file or release you used.

For author context, link to Cinna Davis on [GitHub](https://github.com/1337isnot1337) or [X (Twitter)](https://x.com/1337isnot1337). [Citation metadata](CITATION.cff)

</details>
