# Run the Python CLI on Windows, macOS and Linux

Use Python 3.11 or newer. The file, JSON and Python source examples below work offline with the standard library. From a source checkout you can run `python cops.py` directly. On systems where Python is named `python3` or `py -3`, use that command in the examples.

## Download or build a small copy

Download [cops-portable.zip for 0.16.13](https://github.com/1337isnot1337/cops/releases/download/v0.16.13/cops-portable.zip) or build it at the root of a trusted checkout with `python tools/portable.py cops-portable.zip`. In the directory containing the ZIP, extract it and try these reads.

```sh
python -m zipfile -e cops-portable.zip cops-cli
python cops-cli/cops.py 28 -l cops-cli/src/cops_brief.py
python cops-cli/cops.py 114 -p2 cops-cli/src/cops_brief.py:1-40
python cops-cli/cops.py 126 -lH cops-cli/cops.py
python cops-cli/cops.py 119 cops-cli/src/cops_brief.py
```

The archive contains the Python entry point, its modules, the [checked task helper](checked-tasks.md) and a source index for smaller SSH requests. The CLI verifies the indexed source before use. Extract the archive and keep the files together. Run the script by path from the project you want to inspect. A build from the same bytes with the same Python and zlib produces identical ZIP contents and metadata.

In PowerShell you can keep the extracted path in a function for the current terminal.

```powershell
$CopsCli = (Resolve-Path .\cops-cli\cops.py).Path
function Invoke-Cops { py -3 $CopsCli @args }
Invoke-Cops 11 -t5 .\README.md
```

For a multi-file task, [preview the request in PowerShell](checked-tasks.md#powershell). The helper reads a UTF-8 task file directly, so the terminal's encoding does not affect the request.

In Bash or Zsh you can use a function too.

```sh
cops_cli="$PWD/cops-cli/cops.py"
invoke_cops() { python3 "$cops_cli" "$@"; }
invoke_cops 11 -t5 README.md
```

## Run several reads together

For several line ranges, pass them to one invocation, for example `python cops-cli/cops.py 114 -u first.py:2-6 second.py:7-9`. This pays the Python startup cost once.

If the agent has read-only access to the installation, you can precompile the modules while the directory is writable with `python -m compileall -q cops-cli/src`. Use the same interpreter that runs the CLI. This lets Python reuse the bytecode on subsequent calls.

Use one Python process for a series of local text reads. Separate argument lists with `::`.

```sh
python cops-cli/cops.py 55 28 -l cops-cli/src/cops_brief.py :: 11 cops-cli/cops.py 1 4
```

Plain mode writes the same text in request order and adds no separators. To identify individual results, put `--frame` before the first ID. Each header is `@ID STATUS OUT ERR` followed by LF, then exactly OUT bytes of standard output and ERR bytes of diagnostics. Read byte counts even when the content looks like a header. The process returns the first nonzero status after running all requests. Interrupts stop it.

Use `python cops-cli/cops.py 55 -h` for supported IDs. `555` returns a JSON object with a `reads` array of IDs, statuses, stdout and stderr. The original `tools/read_batch.py` entry point also works.

Batch mode accepts local text reads only. It excludes SSH, Git revisions, nested JSON commands, explicit saves and shared stdin. Normal previews can still write recovery files.

## Prepare a task before an agent starts

If you know the local reads, `55 -p` prints a task from stdin followed by labeled results. For example, in a shell with input redirection, run `python cops-cli/cops.py 55 -p 54 -t "retry,timeout" sync.log.gz < task.txt`. Review the text for private information before sharing. The command never calls an agent.

The complete prompt must fit in 64 KiB of UTF-8. Tabs and line breaks are allowed. Other terminal controls, a failed read, diagnostics or an oversized result prevent the entire prompt from being printed. Read limits and requested clipping still apply. For a checked edit, [select reads with `-R`](checked-tasks.md#choose-local-reads).

From the project to inspect, use `invoke_cops 52 --prompt - < task.txt` in Bash or Zsh. In PowerShell, use `Invoke-Cops 52 --prompt (Get-Content -Raw -Encoding utf8 .\task.txt)` for a short task. You can also pass a quoted task directly.

The CLI prints a prompt locally with selected files from the Git index. Review it for sensitive data and check whether the working files have changed. You can omit `--prompt` to see only the paths. The [workflow comparison](../benchmarks/workloads.md) covers the tradeoff between sending source up front and paying for more requests.

Try `52 --prompt --compact` to include shorter Python outlines and documentation excerpts. Add `--include src/example.py` to keep an indexed file whole. If you know the exact files to send, give one `--include` for each and set `-n` to the number of files.

## Logs and checks

`python cops-cli/cops.py 119 build.log.gz` previews the first and last three lines. `python cops-cli/cops.py 118 -sg arm runs.jsonl.gz tokens` sums tokens by arm. These reads decompress the files in memory as they go.

For a noninteractive check, run `python cops-cli/cops.py 53 python -m unittest` in the project under test. Success prints `ok`. On failure the command returns the test status and prints the end of the output. If the child wrote anything, cops gives you the path to its complete gzip log.

Use `python cops-cli/cops.py 53 -p COMMAND` to preview both ends even on success. Replace `-p` with `-e1` for a single line at each end. With `-p` on more than six lines, read the first omitted one with `python cops-cli/cops.py 114 -b LOG.gz:4`. Replace `LOG.gz` with the printed path. For a Python error, `python cops-cli/cops.py 25 LOG.gz` shows the last traceback location, exception and failing statement when present.

## Compressed output

The ZIP supports [optional log expiry](reference.md#output-and-saved-files). Set `COPS_OUTPUT_DAYS=7` to mark new recovery files for removal after a week. The next successful capture with expiry enabled removes old marked files. Leave it unset to keep everything.

Use `--save-gz results.json.gz` in place of `--save results.json` where supported. Both save the full selected JSON. To compress long text previews' recovery files too, set `COPS_TEXT_GZIP=1` in the process environment. The reported position counts bytes in the decompressed text starting at one. With Python, substitute the printed position for `N` and the actual path for `FILE`.

```python
import gzip
import shutil
import sys
with gzip.open(FILE, "rb") as source:
    source.seek(N - 1)
    shutil.copyfileobj(source, sys.stdout.buffer)
```

## Dependencies and limits

| Operation | Requirements |
| --- | --- |
| Python outlines and definitions, exact ranges, JSON and JSONL, file metadata and hashes | Python standard library. Use explicit files to avoid directory searches. |
| Git status, review and task context | Git on PATH. Mixed revision and working file reads with `-G` use Git's `cat-file --batch-command -Z`. Use forward slashes for Git paths. On Windows, `--include` and `--excerpt` also accept relative paths such as `.\src\app.py`. Qualify a one-letter branch as `refs/heads/X:path` to distinguish it from a drive. |
| Recursive search and source discovery | ripgrep on PATH. For compact numbered results on macOS or Linux, build [the optional C formatter](reference.md#ripgrep-and-diagnostic-output) from the source checkout. |
| Directory allocation (`7`) | GNU `du` on the inspected host. On macOS, `brew install coreutils` provides `gdu`. Use `7 -f PATH` for volume usage without scanning directories. |
| `26` and `526` | pytest in the selected Python environment. Failed checks retain their log. |
| Non-Python outlines and Markdown sections | Optional [parsers](reference.md#optional-parsers-and-rebuilds) |
| SSH and GitHub queries | The corresponding external client and its usual configuration |

On Linux x86-64 with CPython 3.14, pip and zstd support, run `python3 native/install_parsers.py` from the extracted directory to add the optional parsers. The installer downloads the wheels listed in `requirements-parsers.txt`, checks their hashes and installs them under `build/grammars`. Ordinary reads never run the installer.

The ZIP omits the native Linux binaries, parser libraries, the standalone pytest plugin distribution, developer tools, tests and benchmarks. Agent Mail needs the native transport. Linux process and service commands require the corresponding host facilities. File permissions and timestamps follow the host filesystem. On Windows, private state relies on the user directory's inherited access controls.

Run `python -m unittest discover -s tests -p "test_portable*.py"` from the source checkout to check the portable distribution. [CI](../.github/workflows/portable.yml) defines checks on all three operating systems.
