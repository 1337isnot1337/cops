# Whole-call context output replay

The original 25 calls had 22 wins, two ties and one loss. The loss was a pipeline with unchanged output of 381 tokens and a shell wrapper that took 12 extra tokens. Both direct ties also returned unchanged output. Every one of the 69 emitted blocks was smaller under o200k_base.

A holdout drew from the other 819 eligible local main and worker session files over 90 days. It excludes exact command/output pairs seen in development. The 515 retained pairs were distinct. Their complete command and output cost fell from 1,803,161 to 1,309,405 tokens, a 27.38% reduction. There were 419 wins, 51 ties and 45 losses. All 45 losses were pipelines. The worst loss was 16 tokens. All 326 direct calls were equal or smaller. Every retained byte sequence round-tripped.

A lossless formatter can still increase token count. Of 3,801 emitted blocks in the holdout, 3,795 saved tokens, five tied and one added one token even though its byte count fell by nine. None of the 515 complete returned outputs grew. Shell wrapping cost up to 32 additional tokens. In 34 of the 45 losing calls the pipeline returned the same token count after formatting. The remaining 11 saved fewer output tokens than the extra command cost.

The wrapper belongs after the last operation that selects rows. In this holdout all twelve pipeline commands without a literal ripgrep line-number flag paid wrapping overhead with zero output savings, adding 165 tokens. Among the 177 explicitly numbered pipelines, 144 won and 33 lost. Selection by the presence of a line-number flag is a retrospective observation. A ripgrep configuration may also enable numbering.

## Data and reproducibility

The [per-call receipt](results/context-output-holdout.json) contains seven fields per row, including the two full command sizes and two output sizes. The 112-file original sample and disjoint 819-file holdout omitted sessions smaller than 8 KiB and those active less than 30 minutes before the cutoff. All eligible observations in both populations happened to come from Codex. The original shell strings were never executed. These are counterfactual output replays; recorded shell items may combine stderr and stdout while the real wrapper only transforms stdout.

The scanner accepts a private JSONL manifest of records with `format` (`codex` or `claude`) and `path`. It selects literal context searches and simple `head` or `sed` selectors using Bash syntax. It excludes declared errors, empty output, the explicit truncation markers used in the original sample, outputs exceeding 130,000 characters, and commands over 50,000 characters. The manifest and raw records stay local. With `tree-sitter`, `tree-sitter-bash` and `tiktoken` installed:

```sh
make build/cops-context
python benchmarks/context_output_sessions.py original-manifest.jsonl build/cops-context
python benchmarks/context_output_sessions.py heldout-manifest.jsonl build/cops-context --exclude original-manifest.jsonl
```

The replay also accepts already selected records through [context_output_replay.py](context_output_replay.py). Both raw-manifest and normalized-record routes independently produced the same 540 numerical rows. Full task behavior, provider tokens and cross-stream attribution were outside this measurement.

## Eight-byte threshold

A synthetic development grid combined file paths (including long runs of punctuation or spaces), four line-number magnitudes, five group lengths, three match patterns and three source contents. The original formatter produced 327 token expansions across 3,060 groups despite reducing bytes. Discounting the third and later copies of each repeated pathname byte for two-row groups reduced expansions to 127 and improved aggregate savings by 180. The rule was frozen before evaluating the other session files and a second 3,060-case grid with changed paths, line numbers, group lengths and source contents.

The candidate changed zero of the 515 real holdout results. On the second stress grid expansions fell from 115 to 86, while aggregate savings fell by 694. The original byte threshold remains the production recommendation. Run `python benchmarks/context_guard_grid.py` to reproduce both synthetic grids with temporary standalone builds. These deliberately difficult generated distributions measure failure modes and do not estimate their prevalence.
