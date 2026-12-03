# Trained agents through a three-stage python-dotenv release

Both agents completed the release and passed every independent check at every milestone. The agent using cops finished in 386.10 seconds versus 419.55 seconds with ordinary shell tools, 8.0% faster. It used 957,274 scored provider tokens versus 852,839, a 12.2% increase. Each agent made over 30 model tool calls and wrote over 50 shell commands.

Two fresh gpt-6.2-sol agents at low effort practiced source inspection, then started from the same python-dotenv v1.0.1 checkout. Each kept its conversation and code through three successive maintainer briefs. The control ran first. Both passed practice on the first attempt. Both received the same instruction to use their practiced reads where they fit, with freedom to batch, edit and test. This was one paired run. [Briefs, frozen checks and replay instructions](README.md) · [Per-stage measurements and grades](../results/dotenv-lifecycle.json)

## Work after practice

Each cell shows ordinary shell → cops. The final column counts successful and unsuccessful invocations recorded at the treatment executable. The control had no access to that executable.

| Maintainer request | Provider requests | Model tool calls | Shell tool calls | Written Bash commands | Provider tokens | Seconds | cops invocations |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Implement atomic renaming | 10 → 13 | 13 → 16 | 8 → 8 | 27 → 27 | 238,434 → 292,918 | 181.74 → 160.14 | 14 |
| Add a preview with line numbers | 6 → 5 | 7 → 7 | 4 → 3 | 12 → 11 | 220,285 → 175,499 | 103.25 → 82.25 | 7 |
| Integrate a multi-file CI check | 8 → 11 | 12 → 11 | 7 → 6 | 18 → 15 | 394,120 → 488,857 | 134.56 → 143.71 | 6 |
| **Scored total** | **24 → 29** | **32 → 34** | **19 → 17** | **57 → 53** | **852,839 → 957,274** | **419.55 → 386.10** | **27** |

One shell tool call can run several commands. Written Bash commands are counted once per command position, including inside loops. The executable meter counts each actual cops invocation. The model tool count includes file edits. Timings exclude offline grading.

## Where the tokens went

| Scored provider usage | Ordinary shell | cops | Difference |
| --- | ---: | ---: | ---: |
| Cached input | 758,784 | 888,192 | +129,408 |
| Uncached input | 76,675 | 54,864 | −21,811 |
| Output | 17,380 | 14,218 | −3,162 |
| **Total** | **852,839** | **957,274** | **+104,435** |

The provider counts cached conversation history each time a request processes it. The cops agent made five more scored requests. Its increase in cached input accounted for the entire net token increase. Uncached input fell 28.4%, and output fell 18.2%. These figures measure provider tokens across each agent’s full conversation.

Practice used 21,391 → 21,505 tokens and 5.49 → 6.51 seconds. Including practice, both conversations used **874,230 → 978,779 tokens** and **425.04 → 392.60 seconds** in model turns. CLI startup took 1.31 → 0.94 seconds. End-to-end process time including setup and snapshot handling was 426.60 → 393.93 seconds.

## Correctness and deliverables

| Saved milestone | Independent feature cases | Original compatibility cases | Result in each arm |
| --- | ---: | ---: | ---: |
| Atomic rename | 38 | 149 | 187/187 |
| Rename and preview | 52 | 149 | 201/201 |
| Rename, preview and CI | 72 | 149 | 221/221 |

The same earlier cases were rerun at each milestone. Pristine upstream passed the compatibility tests and failed all 72 feature cases. A separate reference passed all 72 before either agent ran. A second reviewer matched all six snapshot hashes, test identities and provider request increments to the saved records.

The control added 56 parameterized cases, and the cops agent added 52. All passed against their respective final code in a checkout-shaped sandbox with the declared CLI dependencies installed. Against pristine upstream, 51 of the control's 56 cases and 32 of the treatment's 35 collectable cases failed. The treatment's remaining 17 could not be collected on upstream because their module referenced a new API during import.

Both READMEs included API and CLI rename examples, a line-number preview and a CI manifest with its three exit codes. We ran each documented preview and exercised each README's manifest with pending, clean and missing files. Both returned the documented JSON and exit codes 1, 0 and 2.
