<p align="center">
  <a href="docs/assets/cops-dark.svg#gh-dark-mode-only"><img src="docs/assets/cops-dark.svg" width="234" alt="cops"></a>
  <a href="docs/assets/cops-light.svg#gh-light-mode-only"><img src="docs/assets/cops-light.svg" width="234" alt="cops"></a>
</p>

<p align="center"><strong>Save tokens in Claude Code and Codex across all your projects.</strong></p>

<p align="center">
  <a href="https://github.com/1337isnot1337/cops/releases/latest"><img src="https://img.shields.io/github/v/release/1337isnot1337/cops?style=flat-square&amp;color=2878d7" alt="Latest release"></a>
  <a href="docs/reference.md#install-in-the-agent-shell"><img src="https://img.shields.io/badge/platform-Linux-2878d7?style=flat-square" alt="Linux"></a>
</p>

**cops** gives your agent [130 shell commands](SHORTCUTS.md) for reading code, checking Git and running tests. Each command name costs one token.

Your agent also spends tokens reading the results. cops prints the file path once per block of matches. When several tests fail the same way, it shows the error once and keeps the full failure log on disk.

## 167,987 fewer tokens

Codex ran each task with and without cops on Linux using GPT-6.2 Sol. [All six runs passed.](benchmarks/sustained-results.md#full-sessions-on-click-and-python-dotenv)

<div align="center">

| Task | Without cops | With cops | Token change |
| :--- | ---: | ---: | ---: |
| [Click · atomic file writes](benchmarks/sustained-results.md#single-brief-repository-changes) | 562,873 | 370,807 | −34.1% |
| [python-dotenv · batch rename](benchmarks/sustained-results.md#single-brief-repository-changes) | 294,622 | 214,152 | −27.3% |
| [python-dotenv · three-stage release](benchmarks/sustained-results.md#three-stage-upstream-release-workflow) | 874,230 | 978,779 | +12.0% |
| **Total tokens** | **1,731,725** | **1,563,738** | **−9.7%** |

<sub>cops v0.4.0 · 3.30M tokens including warm-up and cached input · <a href="benchmarks/sustained-results.md#pytest-on-three-upstream-projects">12 more Codex runs with pytest (7.77M tokens)</a></sub>

</div>

<a name="agent-setup"></a>
## Set it up once

Paste this into Claude Code or Codex on Linux.

```text
Install https://github.com/1337isnot1337/cops using llms.txt.
Enable compact search and pytest output.
Use cops by default in all my projects and future sessions.
Save that preference in your global instructions.
```

## GitHub Sponsors

<!-- SPONSORS:START -->
<p align="center">
  <a href="https://variadic.sh">
    <img src="https://avatars.githubusercontent.com/u/348547174?v=4&amp;s=128" width="64" alt="Variadic" /><br />
    <strong>Variadic</strong>
  </a>
</p>

### Supporters

- [@YouKnowChatta](https://github.com/YouKnowChatta)
<!-- SPONSORS:END -->

<p align="center">
  <a href="https://github.com/sponsors/1337isnot1337">
    <img src="https://img.shields.io/badge/Sponsor_on_GitHub-compute_%26_research-805e74?style=flat-square&amp;logo=githubsponsors&amp;logoColor=white&amp;labelColor=514150" alt="Sponsor @1337isnot1337 on GitHub" />
  </a>
</p>
