"""Replay ordinary read-only inbox polls. Emit aggregate counts only."""
import argparse
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from datetime import datetime, timezone
import json
from pathlib import Path
import re


PREFIX = r'(?:(?:/[^\s]+/)?cops\s+)?'
STANDALONE = re.compile(r'(?P<op>' + PREFIX + r'(?:170|670)|cops\s+mail\s+inbox)(?:\s+(?P<limit>\d+))?')
SEGMENT = re.compile(r'(?:^|[;|&\n])\s*(?:' + PREFIX + r'(?:170|670)(?=\s|$|[;|&])|cops\s+mail\s+inbox)')
HEADER = re.compile(r'(\d+)\t[^\t\n]+\t[^\t\n]*(?:\tACK)?\n?')


def utc(value):
    when = datetime.fromisoformat(value)
    if when.tzinfo is None:
        raise ValueError('use an explicit UTC offset')
    return when.astimezone(timezone.utc)


def load(roots, since, until):
    groups, receipts, compactions = defaultdict(list), defaultdict(dict), defaultdict(set)
    seen, profiles, excluded = set(), set(), Counter()
    for root_index, root in enumerate(roots):
        files = [root] if root.is_file() else sorted(root.rglob('*.jsonl'))
        for path in files:
            session = None
            with path.open(encoding='utf-8') as stream:
                for line in stream:
                    if not any(tag in line for tag in ('"session_meta"', '"CommandExecution"', '"token_count"', '"compacted"')):
                        continue
                    event = json.loads(line)
                    data = event.get('payload', {})
                    if event.get('type') == 'session_meta':
                        session = data.get('id')
                    elif event.get('type') == 'compacted' and session:
                        compactions[session].add(utc(event['timestamp']))
                    elif event.get('type') == 'event_msg' and since <= (ts := utc(event['timestamp'])) < until:
                        thread = data.get('thread_id') or session
                        if not thread:
                            continue
                        if data.get('type') == 'token_count':
                            usage = (data.get('info') or {}).get('total_token_usage', {})
                            total = usage.get('total_tokens')
                            if isinstance(total, int):
                                series = receipts[thread]
                                series[total] = min(ts, series.get(total, ts))
                            continue
                        item = data.get('item', {})
                        if data.get('type') != 'item_completed' or item.get('type') != 'CommandExecution':
                            continue
                        cmd = item.get('command') or ''
                        if isinstance(cmd, list):
                            if len(cmd) != 3 or Path(cmd[0]).name not in ('bash', 'sh', 'zsh') or cmd[1] not in ('-c', '-lc'):
                                continue
                            cmd = cmd[2]
                        cmd = cmd.strip()
                        if not SEGMENT.search(cmd):
                            continue
                        key = (thread, item.get('id'), ts, cmd)
                        if key in seen:
                            continue
                        seen.add(key)
                        match = STANDALONE.fullmatch(cmd)
                        if not match:
                            excluded['compound_or_nonstandalone'] += 1
                            continue
                        if item.get('exit_code') != 0:
                            excluded['failed_standalone'] += 1
                            continue
                        if match['op'].endswith('670'):
                            excluded['successful_standalone_json'] += 1
                            continue
                        output = item.get('aggregated_output') or ''
                        rows = []
                        for row in output.splitlines(keepends=True):
                            header = HEADER.fullmatch(row)
                            if not header:
                                excluded['unrecognized_stdout'] += 1
                                break
                            rows.append((int(header[1]), row))
                        else:
                            profiles.add(root_index)
                            groups[thread, item.get('cwd', '')].append((ts, cmd, match.end('op'), int(match['limit'] or 20), rows))
    times = {thread: sorted(entries.values()) for thread, entries in receipts.items()}
    return groups, times, {thread: sorted(stamps) for thread, stamps in compactions.items()}, excluded, len(profiles)


def summarize(groups, times, compactions, token_count):
    totals, short, full = Counter(), Counter(), Counter()
    totals['thread_directory_scopes'] = len(groups)
    for (thread, _), polls in groups.items():
        seen, cutoff, previous = {}, 0, None
        for ts, cmd, op_end, limit, rows in sorted(polls, key=lambda poll: poll[0]):
            text = ''.join(s for _, s in rows)
            n = len(rows)
            totals.update(polls=1, headers=n, nonempty=bool(n), stdout_tokens=token_count(text))
            repeats = [row for mid, row in rows if seen.get(mid) == row]
            totals.update(exact_header_reprints=len(repeats), reprint_row_tokens=sum(map(token_count, repeats)))
            if cutoff:
                old = [(mid, row) for mid, row in rows if mid <= cutoff]
                unseen = sum(mid not in seen for mid, _ in old)
                changed = sum(mid in seen and seen[mid] != row for mid, row in old)
                totals.update(polls_with_cutoff=1, identical_nonempty_consecutive=bool(n and text == previous),
                              unseen_older_headers=unseen, changed_older_headers=changed)
                if unseen or changed:
                    totals['polls_with_unseen_or_changed_older_headers'] += 1
                else:
                    subset = ''.join(row for mid, row in rows if mid > cutoff)
                    typed = token_count(cmd[:op_end] + f' @{cutoff}' + cmd[op_end:]) - token_count(cmd)
                    removed = token_count(text) - token_count(subset)
                    category = short if n < limit else full
                    category['largest_requested_limit'] = max(category['largest_requested_limit'], limit)
                    category.update(polls=1, command_tokens_added=typed, stdout_tokens_removed=removed,
                                    net_tokens_saved=removed - typed, empty_after=not subset)
                    later = times.get(thread, [])
                    start = bisect_right(later, ts)
                    count = len(later) - start
                    cuts = compactions.get(thread, [])
                    next_cut = bisect_right(cuts, ts)
                    before_cut = count if next_cut == len(cuts) else bisect_left(later, cuts[next_cut]) - start
                    category.update(later_usage_receipt_pairs=count, hypothetical_gross_stdout_exposure=removed * count,
                                    hypothetical_repeat_stdout_before_compaction=removed * max(before_cut - 1, 0))
            seen.update(rows)
            cutoff = max(cutoff, max((mid for mid, _ in rows), default=0))
            previous = text
    return {'observed': dict(totals), 'short_pages': dict(short), 'full_pages_conditional': dict(full)}


def main():
    import tiktoken
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('roots', type=Path, nargs='+', help='one Codex transcript root per profile')
    parser.add_argument('--since', required=True, type=utc)
    parser.add_argument('--until', required=True, type=utc)
    args = parser.parse_args()
    if args.since >= args.until or any(not root.exists() for root in args.roots):
        parser.error('supply existing roots and an increasing time window')
    groups, times, compactions, excluded, nprofiles = load(args.roots, args.since, args.until)
    enc = tiktoken.get_encoding('o200k_base')
    result = summarize(groups, times, compactions, lambda s: len(enc.encode_ordinary(s)))
    result.update(since_inclusive=args.since.isoformat(), until_exclusive=args.until.isoformat(),
                  profiles_with_text_polls=nprofiles, encoding=enc.name, excluded=dict(excluded))
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
