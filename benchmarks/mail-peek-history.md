# Read-only inbox polling in recorded sessions

A replay of 114 successful ordinary inbox polls across three Codex profiles found **907 net command-plus-stdout tokens saved across 34 short pages** when a caller only wanted headers above a previous high-water ID. The ordinary command still serves callers who need current unread membership. The historical agents used ordinary polls. Their instructions and intent are unavailable from the poll alone.

| Historical page with a previous cursor | Polls | Command tokens added | Stdout tokens removed | Net tokens saved |
|---|---:|---:|---:|---:|
| Short page, every suppressed header previously seen verbatim | 34 | 68 | 975 | **907** |
| Full page, every suppressed header previously seen verbatim | 16 | 32 | 974 | **942 conditional** |
| At least one previously unseen older header | 3 | — | — | Keep full poll |

The full pages lack a recorded lookahead row. The 942 estimate assumes the larger server request would produce the same arrivals, exit successfully and incur no retry. The short-page comparison assumes the server honored the original limit. The greatest requested limit among those 34 was 30. Three other polls would have withheld **six** previously unseen header appearances, all below their stored cursor. A top-of-page ID does not show which older messages a caller has already seen.

## Replay method

The frozen window spans December 1 00:00 through December 3 07:35 UTC, 2026, exclusive at the end. The verifier counts completed shell tool items and deduplicates identical completion records. It accepts successful standalone numeric/text inbox commands with an optional limit and canonical TSV stdout. It omits JSON mode, failures and compound commands because their output cannot be assigned to this operation reliably. Transcript inputs stay local. [Aggregate JSON](results/mail-peek-history.json)

For each thread and working directory, replay starts without a cursor. Each successful ordinary poll records its highest header ID and the exact bytes last seen per ID. The cursor persists across empty polls and changes of page size. At each later poll the verifier independently tokenizes the recorded command, the same command with the earlier cursor inserted, the full stdout, and the filtered stdout. It uses `o200k_base` and retains cases where a longer command costs more than the removed text. It never gives the first poll a free cursor. A different mailbox binding within the same thread and directory cannot be detected from these records.

Of 114 polls, 57 returned headers. The 269 header appearances used 7,124 stdout tokens. **91** headers repeated an earlier ID and byte-identical TSV line in the same scope. Their rows total 2,382 tokens if individually encoded. This is a ceiling on the observed duplicate row payload available to remove. Token boundaries at adjacent rows can change. Just three nonempty pages exactly matched the immediately preceding result. Existing duplicate headers therefore occur in partially changed pages too.

## Possible additional copies in context

On a fixed request history, the 975 stdout tokens removed from the short pages could contribute at most **18,245 additional token appearances** after first exposure and before the next recorded compaction or window end. The verifier weights each poll's removed output by subsequent distinct cumulative usage receipts in the same thread, skips the first such receipt, and stops at the first explicit compaction event. Counting every later receipt through the window, including first exposure and crossing compactions, raises the gross stdout sensitivity to **19,220**. The conditional full-page sensitivity is recorded separately in the JSON.

These are output-exposure ceilings for that receipt model. A receipt can arrive after the command that its request issued, history may be truncated earlier, prefixes can be cached, and a different response can alter subsequent requests. Actual provider input, cache charges, wall time and completed-task savings require matched live arms. [Separate stable-inbox timing benchmark](results/mail-peek.json)

## Read-only behavior and server limits

The native command sends one `fetch_inbox` request with `unread_only=true`, `mark_read=false` and `include_bodies=false`. The incremental form requests one extra row. For a newest-first page, if that lookahead is another newer ID, the CLI prints the requested page and exits 1. Retrying with the same cutoff and a larger limit recovered every new header on the uncapped fixture. Both peeks preserved the unread queue.

The fixture also silently capped every request at two rows. Three newer headers existed. Both requested limits of two and three printed only two, with exit 0. Advancing the cursor then hid the third header. A successful process exit cannot establish completeness when the service caps or reorders pages. Preserve the old cursor and use a backend-supported complete listing or pagination before advancing in this case. [Executable regression](../tests/test_mail_peek_history.py)

## Reproduce

Install `tiktoken` in the benchmark environment. Supply one transcript root per profile. The verifier writes only aggregate counts and the requested window.

```sh
python benchmarks/mail_peek_history.py --since 2026-12-01T00:00:00Z --until 2026-12-03T07:35:00Z PROFILE_TRANSCRIPTS...
make build/cops
python -m unittest discover -s tests -p 'test_*mail*.py'
```
