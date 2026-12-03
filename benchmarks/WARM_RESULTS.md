# Longer workflows after hands-on practice

Twelve fresh Codex sessions each solved a seeded practice problem before receiving a three-part assignment in the same conversation. Every treatment successfully executed each of the three demonstrated cops operations on its first practice attempt. The experiment compared a three-wave incident investigation across eight services with an inventory CLI repair followed by two feature requests. Both arms could batch commands and write scripts. [Design and reproduction](WARM_WORKFLOWS.md)

## When the agent chose its tools

Four trained agents received access to cops. None used it during any of their 12 scored milestones. Both incident agents used bulk Python reads on the active runs. Inventory agents used familiar shell commands for inspection, editing and testing. In the table, each row sums the two seeds. Tool calls include file edits as well as shell calls. The differences in this table cannot estimate the effect of executing cops. [Verified phase data](results/warm-optional.json)

| Workload | Control / treatment tool calls | Control / treatment tokens | Control / treatment seconds |
| --- | ---: | ---: | ---: |
| Incident investigation | 10 / 11 | 212,949 / 231,803 | 90.06 / 106.26 |
| Inventory maintenance | 26 / 30 | 324,076 / 380,393 | 140.24 / 142.57 |

Practice took 25.41 seconds and 96,643 tokens across the four controls, compared with 30.43 seconds and 107,838 tokens across the four treatments. Including practice, scored turns and CLI startup, the totals were 633,668 tokens and 261.64 seconds for the controls and 720,034 tokens and 284.76 seconds for the treatments.

All eight optional sessions produced correct final report contents or passed the inventory behavior checks. The frozen incident grader required reports at the workspace root. On seed 4011 both agents wrote correct reports inside the corresponding wave directories, so the original full-workflow score was 3/4 per arm. A separate final-content check accepted either location when exactly one copy existed and matched all expected fields. All four incident submissions passed that check. It was added after observing the first control's placement.

## When both agents carried their practiced method into the work

Two fresh matched pairs received the same instruction to use their practiced reads on substantive task inputs. The control had practiced ordinary shell tools, and the treatment had practiced cops. Both agents could use other tools for calculations, edits and tests. All four sessions passed every scored milestone under the frozen grader. [Verified phase data](results/warm-routed.json)

| Workload | Scored cops invocations | Control / treatment tool calls | Control / treatment shell calls | Control / treatment tokens | Control / treatment seconds |
| --- | ---: | ---: | ---: | ---: | ---: |
| Incident investigation | 60 | 8 / 5 | 8 / 5 | 154,632 / 109,606 | 57.00 / 54.50 |
| Inventory maintenance | 26 | 11 / 15 | 8 / 11 | 212,033 / 218,762 | 76.48 / 79.77 |

For the incident, treatment batched 20 invocations per wave. Scored token use fell 29.1%. Uncached input fell from 22,312 to 8,658, and cached input fell from 130,304 to 98,816. For the inventory change, the treatment made four extra model tool calls. Scored tokens rose 3.2%. Uncached input rose from 18,671 to 29,162, and cached input fell from 190,720 to 186,880.

| Workload | Practice tokens, control / treatment | Practice seconds, control / treatment | Total tokens including practice, control / treatment | Total seconds including startup and practice, control / treatment |
| --- | ---: | ---: | ---: | ---: |
| Incident investigation | 21,402 / 21,496 | 5.72 / 5.22 | 176,034 / 131,102 | 63.70 / 60.85 |
| Inventory maintenance | 21,393 / 21,477 | 5.46 / 6.07 | 233,426 / 240,239 | 84.02 / 86.81 |

The optional comparison used two seeds per task. The specified-route comparison was designed after observing the first optional incident and used one new seed per task. These are synthetic multi-turn assignments on one model and host. Tokens are provider input plus output, with cached input included once. Elapsed time includes model and tool work. The training-inclusive column also includes startup, and both timing measures exclude fixture installation and hidden grading. The credential-free preflight verified context continuity and per-turn accounting. Every reported turn was checked against the original event stream, and every treatment dispatch count was checked against its private counter.
