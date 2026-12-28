# Repeated compiler diagnostics

`g ---- COMMAND ARG...` runs a command once and folds blocks of stdout that repeat earlier in the same output. Without a command it accepts stdin. On successful formatting the command's exit status is preserved, including signal statuses. Child stderr goes directly to the caller. The long spelling is `g --blocks`. Three hyphens (`g ---`) pack paths. Four (`g ----`) fold repeated blocks. To search for four literal hyphens, use `g -- ----`.

A frame starts with `@@=N`, where N is the number of original lines in the frame. Inside it, `@@=L+K` refers to K earlier original lines starting at L (1-based within the frame). `@@+L` copies just line L. `@@+L*N` copies that line N times. The decoder also accepts the older `@@=L+1`. Use the matching or newer decoder when sharing packed output. Limits are 512 complete lines and 64 KiB per frame. The encoder looks for repeats of four or more lines first, then checks the gaps for repeats of two or more lines. A run of at least four identical lines totaling at least 100 bytes can share one copy. A single long diagnostic can also qualify with at least 12 words. For a scattered diagnostic of 32–99 bytes, the encoder waits for at least three copies before replacing the second and subsequent copies. It skips short lines with few words and counts a run of punctuation as one mark. Longer matching blocks keep priority. The encoder combines neighboring references to consecutive earlier lines, even if their combined length is below 100 bytes. A quiet pipe releases buffered output after 25 ms, including partial lines. A single leading `@` may wait for a second byte to determine its escaping. Long rows pass through as literals.

**Recover the exact output** by feeding a complete packed stream to `g --unpack`. It expands references from the bytes it received. A truncated frame returns status 2 and emits its verified prefix. If a calling tool discards bytes, later recovery requires retaining them when the command runs. For example, the following Bash commands assume `$packed` already identifies a private output file. The first command preserves the compiler's status and the second reads its complete original stdout. COPS creates no files for this mode.

```sh
(g ---- lake env lean File.lean | tee "$packed"; exit "${PIPESTATUS[0]}")
g --unpack < "$packed"
```

## Shorter repeats

The first 80 lines of [wheel’s file tests](https://github.com/pypa/wheel/blob/7855525de4093257e7bfb434877265e227356566/tests/test_wheelfile.py#L1-L80) contain the same pair of lines at 49, 57 and 75. The [four-line encoder](https://github.com/1337isnot1337/cops/blob/6c9befac3416222ee21f0644141f17238afb7fc9/native/context_blocks.inc) returned the full 2,388 bytes. The new encoder used two references and returned 2,188 bytes. In o200k_base, the output fell from 766 to 692 tokens.

To check this in Bash from that wheel checkout, run `head -n 80 tests/test_wheelfile.py | g --blocks | wc -c`. To check recovery, run `head -n 80 tests/test_wheelfile.py | g --blocks | g --unpack | cmp - <(head -n 80 tests/test_wheelfile.py)`.

We checked 1,477 completed shell calls from [88 Codex sessions](../maintenance/profile.md). We set aside 100 CTest calls and 32 grouped filename listings. Of the remaining 1,345 replies, 484 had at least 200 bytes and four complete lines with a repeated pair.

| Formatter on those 484 replies | Bytes | o200k_base | cl100k_base |
| --- | ---: | ---: | ---: |
| Original output | 1,512,590 | 374,656 | 372,257 |
| Four-line minimum | 1,477,297 | 366,825 | 364,478 |
| Shorter repeats in the gaps | 1,472,264 | 365,690 | 363,407 |

The second pass kept all 174 existing references and added 42 two-line and seven three-line references. It shortened 49 replies across 34 sessions. None grew. Both decoder versions restored every reply byte for byte. These totals count output alone, excluding commands and the rest of each session.

## Completed shell results

The following measurements used the four-line minimum.

We inspected actual Codex and Claude shell completions over two seven-day UTC windows ending November 26 and December 3, 2026 at 11:37. The recent window contained 57,313 completed shells including 11,400 Claude Bash calls. Most C, make and Cargo commands shared their shell with other work. The audit found two standalone C compiler completions, both empty, ten make/ninja completions totaling 308 tokens, and no eligible standalone `tsc`, mypy, pyright or `cargo check` result.

Lean's repeated blocks occurred **within one compilation**. Among 48 confirmed standalone recent Lean results, 23 failed. Twelve failures were immediately followed by an edit and one by a source read identifying the diagnostic's file. Nine later same-command checks passed after a failure and seven failed again. No nonempty whole result repeated exactly in the same thread, working directory and command. These observations support a formatter whose references expire at the end of the current output.

The replay accepted one terminal Lean or Lake build invocation per shell, alone or following setup with no expected successful stdout. Piped filters, multiple compilers and mixed-output programs were excluded. The earlier cohort excluded compiler sessions also seen in the recent cohort. All qualifying complete results came from Codex. The original shell output had to appear in a returned tool result; insertion of `g ----` also had to map to a concrete command in the original JS or JSON argument body. Of 137 recent candidate shells, 46 lacked a confirmed full result (six tool returns carried a truncation notice) and four lacked an unambiguous original argument body. The earlier window had 78 candidates, 21 unconfirmed results (one truncation notice) and one additional unverified argument body.

| Matched cohort | Calls | Earlier lines referenced | o200k serialized return saved | o200k argument cost | o200k net | cl100k net | Wins / ties / losses |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Recent, 21 sessions | 87 | 31 references in 13 results | 5,463 | 174 | **5,289** | **5,205** | 13 / 0 / 74 |
| Earlier disjoint, 5 sessions | 56 | 10 references in 7 results | 1,278 | 111 | **1,167** | **1,153** | 7 / 0 / 49 |

Every measured native result unpacked to the original bytes. The local costs measure each changed emitted argument and returned tool body once. The native formatter received the recorded aggregate as a byte fixture. The historical recorder combined stdout and stderr, so exact effects depend on which channel produced each message and on timing between writes. Real Lean 4.35.0 failing controls emitted all diagnostics on stdout. The two largest recent returns account for 3,467 of the 5,463 local tokens removed. Across these calls most outputs cost more with the wrapper.

A hypothetical instruction, `g ---- CMD folds repeated stdout lines; g --unpack restores.`, costs 14 o200k or 13 cl100k tokens. Once per participating session, it would cost 294 / 70 o200k tokens (recent / earlier). Repeating it at every distinct in-window cumulative model-usage update would cost 65,436 / 19,502 o200k tokens. The implementation adds only an on-demand command reference. These replays do not observe provider savings or a change in the number of model requests.

The four-hyphen spelling saved exactly one token against `g --blocks` in every one of the 143 original tool argument bodies with either encoder. The output was identical. The invocation-only reductions were 87 recent and 56 earlier tokens, including the Bash capture and immediate-decode forms. Replacing the long spelling also saved one token in the entire shortcut reference. As a separate discovery sensitivity, `g --- packs paths; g ---- CMD folds repeated stdout lines; g --unpack restores.` costs 19 o200k / 18 cl100k. Teaching that distinction once per participating session costs four more tokens than the corresponding standalone long-form instruction. Even under that charge the alias saved 3 recent and 36 earlier tokens. Charging the extra four legend tokens at every recorded update instead would add 18,696 / 5,572 input tokens before any reuse of earlier command arguments. Historical caching and provider savings under that counterfactual are unknown.

### Plain output and recovery cost

On the recent cohort the raw shell output totaled 35,795 o200k tokens. The packed output totaled 30,458. The earlier totals were 21,232 and 20,029. The differences from the table reflect JSON escaping and token boundaries in the actual tool result.

Immediately decoding in the original Bash invocation and retaining the compiler status returned the entire original output. The extra arguments cost 1,613 recent and 1,009 earlier o200k tokens. Retaining every packed display with the `tee` form above cost 1,577 or 957 additional argument tokens relative to the corresponding original shell. Reading the exact full output for every result that contained a reference would add another 18,087 or 8,079 output tokens and at least 104 or 56 decode-command tokens. These costs assume the private destination exists and exclude any new tool-call framing. A recovery on every folded result costs more than plain output in both cohorts. [Aggregate receipt](results.json)

### Local controls

Five failing standalone Lean 4.35.0 examples with repeated hypotheses produced 1,065 raw or 361 packed o200k tokens, identical recovered output and status 1. Passing examples returned empty output and status zero. Median timings from seven warm launches per mode are in the receipt. Among three 8–10 MB inputs, the native formatter took around 16 ms for unique and repeated line sets and 4 ms for a single oversized line. A seeded 330-case arbitrary-byte replay included controls, invalid UTF-8, marker-like lines and partial final records.

```sh
make build/cops-context
python -m unittest discover -s tests -p 'test_context*.py'
python benchmarks/diagnostic_blocks/control.py build/cops-context /path/to/lean
```
