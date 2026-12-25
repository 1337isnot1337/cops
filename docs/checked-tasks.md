# Run the checks outside the agent conversation

Use this workflow for an editing task with a known test command. COPS prepares the initial prompt, starts your chosen agent, then runs the tests and Git checks locally. On success the model never needs to read the test log. The caller receives the agent's handoff, the test output and both exit codes.

## When the agent already has the task

Use `52 -x` to read just the indexed context. This works in a continuing conversation and never launches another worker.

```sh
cops 52 -x --excerpt src/io.py Writer.close
cops 52 -xr save_batch
cops 52 -xr -c5000 - < ../task.txt
```

The first command selects the method by name. The second looks for `save_batch` even if the file has an unrelated name. The third searches for relevant code within a 5,000-character source budget. Check the status line before editing. Unstaged changes can differ from the Git index. Use a direct working-tree read for local edits.

The default limit is ten paths and 18,000 source characters. Each included excerpt starts with an `@@` file header. A search can succeed with paths alone if no text fits. To require a particular excerpt, name it with `--excerpt`. An explicit request that cannot fit returns an error.

## Preview first

Use `52 --summary -r - < task.txt` to check the files and size of a compact `52 --prompt` request without sending source to the conversation. `52 --summary --excerpt src/io.py Writer.close` checks just one definition. The editing helper below adds instructions of its own. Use its `--summary` for the exact size of that request.

Extract the [portable ZIP](portable.md) or use a source checkout. From the Git project being edited, supply the task on standard input or use `--task-file` with a UTF-8 file. The shell examples assume `COPSDIR` holds the absolute path to COPS. [PowerShell examples](#powershell) use the file directly.

To check the selection without repeating the task or source in a conversation, add `--summary` to a preview.

```sh
python3 "$COPSDIR/tools/checked_task.py" --summary --proposal --related < ../task.txt
```

The first line gives the complete prompt size in UTF-8 bytes, source characters and Git status. Each row lists the source character count, the kind of excerpt or full file, and its indexed path. A `0 name` row contributes only the path. These sizes help identify large files. The [preview measurements](../benchmarks/workloads.md#checking-a-prompt-before-sending-it) use specific tokenizers. File names can also be sensitive.

The summary cannot start an agent or be combined with `--check`. Omit `--summary` to inspect the actual content locally before sending it.

```sh
python3 "$COPSDIR/tools/checked_task.py" --include src/example.py < task.txt
```

This only prints the prompt. It includes text from the Git index, with partial excerpts labeled. It may differ from the working copy. Inspect it for private data. Use `--no-context` to leave out paths and contents, or repeat `--include` with `-n` set to the number of requested files to attach exactly those files. The defaults are 10 paths and 18,000 source characters. See [task context](reference.md#fewer-tool-calls).

When you know which Python definitions matter, attach them by name. This example includes the complete `Writer.close` and `Writer.flush` methods and the full guide. It leaves out the rest of the module. Use `--excerpt` for a function, class or method, and `--include` for a different file. A missing name or an exceeded budget stops the run before the agent starts.

```sh
python3 "$COPSDIR/tools/checked_task.py" -n2 --include docs/guide.md \
  --excerpt src/io.py Writer.close --excerpt src/io.py Writer.flush < ../task.txt
```

Check the surrounding imports and callers when they affect the change. The [Click replay](../benchmarks/selected_context.py) measures the input savings from selecting definitions, including their source labels. Extra discovery requests can offset that saving.

If you do not have a file list, preview `python3 "$COPSDIR/tools/checked_task.py" --related -c40000 < ../task.txt`. For named Python modules this considers local imports, project metadata, test setup and guides. If the request describes behavior without naming a module, COPS can [search small indexed source trees](reference.md#source-navigation-and-review-shortcuts) for matching passages. Include the actual command or API in backticks to help locate guide text. A short description can miss the relevant code. Review the preview before using `--check` and prefer explicit paths when you know the files.

For a cross-language task, `--excerpt src/io.c 10-30,90-107 --excerpt docs/guide.md 22-40` selects just those indexed ranges. You can combine line selections and [named definitions](../benchmarks/command-previews.md#named-excerpts-from-known-files) for one file. For example, `--excerpt src/io.cpp Writer::close` selects the matching overloads with the optional C++ parser. Python supports direct module assignments such as `--excerpt src/pkg/__init__.py __all__=`. The helper merges overlapping and adjacent ranges and charges the range labels against the source budget.

With `--include` or `--excerpt`, loose matches to individual words appear as paths only. Name an additional file or qualified module in the request to include its content when it fits. Use `--related` to follow imports too.

## Choose local reads

When the issue names a failing operation, you can select the working files and log evidence directly. This preview shows only matches inside `Writer.close` and the last examples of two log messages.

```sh
python3 "$COPSDIR/tools/checked_task.py" --proposal \
  -R '29 -C1 -e "flush|except" Writer.close src/io.py' \
  -R '54 -t "retry,timeout" run.log.gz' < ../task.txt
```

Use one numeric read per `-R` or `--read`. The tool splits each string using POSIX quoting rules. Use forward slashes or quote a Windows path inside the read to preserve backslashes. No shell expands it. Paths are relative to the current directory. The reads replace automatic index selection and can include ignored files. Check the output for private information before sharing it. Add `--summary` for just the complete byte count, number of reads and Git status.

The same [limits as `55 -p`](portable.md#prepare-a-task-before-an-agent-starts) apply. A failed read stops the handoff. Once you have inspected the preview, you can use the same selection with `--check` and `--agent`. The caller still requires a clean checkout. A repeated source excerpt can cost tokens on every later request. Choose evidence that lets the agent finish a step without reading those files again. In [one paired test](../benchmarks/lookups.md), adding the argument parser, callers and test helpers saved more tokens than shortening the initial request.

## PowerShell

Save the task as UTF-8 outside the project. A byte order mark is optional. From the project root, set `$Tools` to the extracted tools folder and preview the request. The example assumes the extracted copy and task are next to the project directory.

```powershell
$Tools = (Resolve-Path ..\cops-cli\tools).Path
$Request = @('--task-file', '..\task.txt', '--proposal', '--related', '-c40000')
py -3 "$Tools\checked_task.py" @Request --summary
py -3 "$Tools\checked_task.py" @Request
```

The next command sends the request to Codex, applies its patch and runs pytest. Use a clean, disposable checkout and adjust the test command first. COPS starts programs directly. If you normally run Codex through a PowerShell alias or an npm wrapper, point `$Codex` at the executable.

```powershell
$Codex = (Get-Command codex.exe -CommandType Application -ErrorAction Stop).Source
py -3 "$Tools\checked_task.py" @Request --check py -3 -m pytest -q tests --agent py -3 "$Tools\codex_reply.py" $Codex exec --json --sandbox read-only -
```

## Check a patch you already have

When the current agent can produce the [patch format](#a-patch-in-the-final-answer) directly, it can apply the edit, run the checks and review the result in one call. Run from a clean repository root with a trusted check command.

```sh
python3 "$COPSDIR/tools/checked_task.py" --apply-stdin --check python3 -m pytest -q < ../edit.patch
```

The helper reads up to 256 KiB of UTF-8 patch text from stdin. It starts no second agent. A rejected patch stops before the checks. After an edit, the helper checks the changed files again after the test and Git review. A failed check leaves the edit available for inspection. Add `--precheck` or `--log-gz ../checks.gz` before `--check` when needed. This mode takes a single proposal and has no task, prompt or retry options.

## Run an editing command

Start with a clean, disposable checkout, including no untracked files. Put the brief outside it. Use an agent command that takes a prompt on stdin, edits the current directory, leaves changes uncommitted, waits for the work to finish and exits nonzero on failure. Here `my-editor` stands for that command.

```sh
python3 "$COPSDIR/tools/checked_task.py" --include src/example.py \
  --check python3 -m pytest -q tests --agent my-editor < ../task.txt
```

`--check` and `--agent` take argument lists. COPS does not insert a shell or extract commands from the task. It runs the agent first. These programs inherit the caller's permissions and environment. The agent can read other files and may send code to its provider. The checks can execute newly edited code. Use trusted commands and isolate them from credentials and production resources. The helper provides no sandbox.

* After a successful edit, COPS runs the supplied check once and `51 -uS` once. The latter reports Git status, diff statistics, locations of tracked changes where available and whitespace problems, including checks of nonignored new files. New files get summaries. Read the actual diff and new files before accepting a change.
* COPS requires a stable HEAD and pending changes. It compares the index entries and hashes of pending file contents before and after verification. Checks that rewrite files or leave new nonignored files can invalidate the run. Ignored build products are outside this comparison. Use a separate output directory for logs.
* A failing agent stops the run. Failed tests or a failed review return a nonzero exit. No changes are committed, discarded or rolled back by COPS.
* To permit one repair, place `--attempts 2` before `--check`. That authorizes sending the original task, repair instructions and up to the final 4 KiB each of test and review output to the agent on a failed check. In the repair prompt, COPS replaces consecutive lines of pytest dots and percentages with the last percentage in that run. The full log keeps every line. These logs may contain sensitive data. The fresh process can inspect the pending changes. Both checks run again after it finishes.
* If warnings bury a compiler error, use `--attempts 2 --first-error` before `--check`. This lets the agent see an earlier line that may contain sensitive data. If the [first error recognized by `53`](reference.md#run-a-quiet-local-check) falls outside the failed check’s 4 KiB tail, the agent gets that diagnostic (clipped at 240 characters) and up to eight lines from the end of the tail, without terminal colors. Otherwise it gets the usual tail. The Git review and full logs stay unchanged.

Verification outside the conversation helps when the checks can determine success. Tasks requiring judgment about a design, a screen or an ambiguous failure still need review. Compare full request costs for your workflow using the [benchmark method](../benchmarks/workloads.md).

## Check the environment before spending tokens

If the check should already pass, put `--precheck` before `--check`. The helper runs the same trusted command once on the clean checkout. It starts the agent only after a successful check that leaves Git status and HEAD unchanged. A failed precheck does not consume an agent attempt. Without a log archive, only the last 4 KiB of a failure appear.

```sh
python3 "$COPSDIR/tools/checked_task.py" --precheck --related \
  --check python3 -m pytest -q tests --agent my-editor < ../task.txt
```

This adds a test run. Skip it if the task fixes an existing failure or the check requires new files. A successful precheck never replaces verification of the edited code.

## Keep verbose logs outside the conversation

If another agent reads this helper’s output, a verbose test run can fill its context. Add `--log-gz FILE` before `--check`. Choose a **new** file outside the checkout, in an existing private directory. The helper opens it before starting the agent. The normal handoff, archive path, exit codes and byte counts remain visible.

```sh
python3 "$COPSDIR/tools/checked_task.py" --include src/example.py --log-gz ../checks.gz \
  --check python3 -m pytest -v tests --agent my-editor < ../task.txt
python3 -m gzip -d < ../checks.gz
```

An optional precheck writes its merged output first. The archive then contains the exact merged stdout and stderr of each check followed by its Git review, in attempt order, with no separators. Use the reported byte counts to split the streams. A skipped check contributes no bytes. A failed check still returns a failure. With `--attempts` the same bounded diagnostics reach the repair agent. Keep the log private and inspect failures before relying on the result.

## A patch in the final answer

When the agent has enough context to implement a change, a separate tool request to edit files can repeat that context. `--proposal` lets it answer with a patch. COPS validates the response, applies it in a disposable checkout and performs the same checks. This option is for small text changes in a trusted repository where you can give the helper exclusive access. Review the diff before accepting it.

```sh
python3 "$COPSDIR/tools/checked_task.py" --proposal --include src/example.py < ../task.txt
python3 "$COPSDIR/tools/checked_task.py" --proposal --include src/example.py \
  --check python3 -m pytest -q tests --agent my-read-only-agent < ../task.txt
```

Run from the repository root. Supply a trusted read-only command whose stdout contains only the final answer in UTF-8, up to 256 KiB. Put its progress messages on stderr. Enforce read-only access in your agent or sandbox. The helper checks for changes visible to Git before and after the agent runs, but cannot restrict what a subprocess reads, writes or executes.

The first command previews the exact instructions. A valid reply can include one optional summary line, then a complete block like this one.

```diff
*** Begin Patch
*** New File: tests/test_example.py
from example import value

def test_value():
    assert value() == 42
*** End File
*** Update File: src/example.py
@@
 def value():
-    return 41
+    return 42
*** End Patch
```

Each path has one section. Use a bare `@@` before each update hunk. Context and removed lines must match exactly once in the original file. COPS applies hunks in source order and rejects overlaps. A hunk can contain only context if another hunk changes the same file.

Write a new file literally between `*** New File: PATH` and `*** End File`. COPS preserves leading spaces, blank lines and literal plus signs. For content with a line starting with `*** `, use `*** Add File: PATH`, prefix every line with `+` and omit the end-of-file directive. Both formats use the same validation.

COPS generates Git line numbers locally, checks the complete diff before applying it and reads back each file. Supported files are regular UTF-8 text with consistent line endings. New files use LF unless Git attributes explicitly require CRLF. COPS rejects non-UTF-8 checkout encodings and edits that would convert an existing LF file to CRLF. The helper does not delete or rename files, edit links or stage changes.

An invalid proposal skips tests. With `--attempts 2` the next agent can receive the prior prompt, up to 1 KiB of the rejection reason and up to 64 KiB of the rejected response. For oversized messages it sees the beginning and end with an omission marker. After a successful application with failing checks, the next agent receives the task and bounded diagnostics. It can read the working tree and return a correction. A write or post-application verification error always stops the helper. Inspect the checkout, because changes may remain.

If a test fails in a file the proposal just created, COPS can send that file with the error. The task must name the file and the check output must identify it by line or test name. For an absolute path in a sandbox, COPS matches the repository-relative suffix. It quotes one matching file from the verified proposal and never opens paths from error messages. The file must fit both the 8 KiB limit and `--chars`. Use `--no-context` to omit it.

The retry asks for just the fix when the supplied evidence is enough. [Attaching a file alone](../benchmarks/workloads.md#repairing-one-failed-test) increased token use in both runs of one repair. The added instruction reduced the total across two follow-ups.

### Reuse a file edit on a retry

When the rejection includes a complete, parseable proposal with several files, the caller may offer `*** Reuse Edit: PATH`. This single line stands for the previous edit to that exact path. Include it once for each section you want to keep. Supply corrected sections in full. Omitted files receive no edit.

Extra prose before or after a patch still stops the first attempt. If the first reply contains a single complete patch and no other patch or fence markers, the retry can refer to individual files from that block. The caller drops the surrounding prose from the retry prompt and checks every selected edit before writing.

A reply missing the opening `*** Begin Patch` also fails. The retry can still name edits if the reply starts directly with a file header, contains multiple complete sections and ends with `*** End Patch`. A missing `*** End Patch` prevents reuse.

If a patch omits every `*** End File`, the first attempt still fails without writing anything. For a complete patch with no surrounding prose, the retry may show file ends inserted before the next file header or `*** End Patch`. Check each boundary before using `*** Reuse Edit`. Resend a section in full if the suggested split is wrong. The caller skips this suggestion for mixed terminators, fenced examples inside the literal text or an incomplete patch.

```text
*** Begin Patch
*** Reuse Edit: src/example.py
*** Update File: README.md
@@
-Previous example
+Updated example
*** End Patch
```

The same checks apply to the combined patch. The previous proposal must fit in 64 KiB, and the two replies together must fit in 256 KiB to use this shortcut. A further rejection shows retained sections expanded, subject to the same feedback limit. A successful application clears them. For a test failure, edit the resulting working tree directly in the next proposal.

## Count tokens during a Codex task

Use your model's normal reasoning setting unless the task needs more. In [eight repeated tasks](../benchmarks/workloads.md#the-same-prompts-at-default-reasoning-effort), leaving Astra at its default saved 26.9% overall compared with forcing high effort. Both groups passed the same checks. The default group wrote fewer tests.

For a clean, disposable checkout with a trusted local test command, preview the evidence before sending anything. Adjust the paths, budget and checks for the project. The second command sends the prepared prompt to the configured provider. It can modify the checkout and execute new code during testing.

```sh
python3 "$COPSDIR/tools/checked_task.py" --proposal --related -c40000 < ../task.txt
python3 "$COPSDIR/tools/checked_task.py" --proposal --related -c40000 \
  --log-gz ../checks.gz --check python3 -m pytest -q tests \
  --agent python3 "$COPSDIR/tools/codex_reply.py" codex exec --json --sandbox read-only - < ../task.txt
```

The [Codex CLI](https://developers.openai.com/codex/noninteractive/) reads the prompt from stdin and sends JSON Lines to the adapter. The adapter emits only the final answer on stdout. It prints the reported input, cached input, output and gross token counts on stderr. The child also inherits stderr. Gross equals input plus output. The cached count is already part of input. Sum the counts across all starts, including retries. Missing usage leaves the cost unknown.

The adapter expects a single successful turn, valid usage and a zero process exit. It accepts one unlabelled agent message or a final answer explicitly distinguished from commentary. It rejects ambiguous replies before COPS can apply them. Keep test commands isolated from secrets and production systems. The agent's read-only setting does not restrict the caller's patch application or test process.
