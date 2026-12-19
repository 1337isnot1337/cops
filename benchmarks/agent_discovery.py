"""Offline discovery audit. Pass --bin-dir from an installation of the release being measured.

The two queries per intent are authored probes, not sampled model behavior. Accepted IDs
answer the stated subtask. An empty tuple means that no dedicated command was identified.
The candidate changes only empty multiword searches. No session or provider is launched.
"""
import argparse
from collections import Counter
from functools import cache
import hashlib
import json
from pathlib import Path
import re
import shlex
import subprocess


# Group, user intent, accepted IDs, two fixed keyword queries. The first five groups
# correspond to the ordinary benchmark. The final group provides unrelated controls.
CASES = (
    ('retry_budget', 'Find a file by its exact basename', (18,), 'find file name', 'where'),
    ('retry_budget', 'Search the contents of unknown source files', (10,), 'search text', 'match'),
    ('batch_status', 'Read fields from a JSON record', (3,), 'json fields', 'json get'),
    ('batch_status', 'Inspect status in a batch job directory', (1,), 'batch status', 'job status'),
    ('crash_trace', 'Extract the last Python traceback frame and exception', (20, 25), 'crash log', 'traceback'),
    ('crash_trace', 'Count consecutive identical log lines', (24,), 'repeated lines', 'fold'),
    ('release_diff', 'Identify staged Git paths', (32, 153), 'staged changes', 'repo changed'),
    ('release_diff', 'List untracked non-ignored Git files', (43,), 'untracked files', 'repo untracked'),
    ('manifest_count', 'Group and sum a TSV column', (), 'sum tsv', 'group totals'),
    ('unrelated', 'Read octal file permissions', (123,), 'file permissions', 'fs mode'),
    ('unrelated', 'Read process memory usage', (132, 133), 'process memory', 'process usage'),
    ('unrelated', 'Peek at unread headers without marking them read', (170,), 'unread inbox', 'mail inbox'),
    ('unrelated', 'Get an HTTP status code', (6, 152), 'status code', 'http status'),
    ('unrelated', 'Compute a file SHA-256 digest', (122,), 'file checksum', 'fs hash'),
    ('unrelated', 'Resize a raster image', (), 'resize image', 'convert image'),
)

EXAMPLE_HINT = 'Search cops by topic. Try 8 fs mode for permissions, 8 123 for operands, then 123 /dev/null.'


def invoke(bins, argv):
    proc = subprocess.run([bins / argv[0], *argv[1:]], capture_output=True, text=True, timeout=5)
    if proc.returncode not in (0, 1) or proc.stderr:
        raise ValueError(f'{shlex.join(argv)} failed with code {proc.returncode}: {proc.stderr}')
    return proc.returncode, proc.stdout


def menu(text):
    rows = {}
    for line in text.splitlines():
        if re.fullmatch(r'\+\d+', line):
            continue
        number, signature = line.split(' ', 1)
        if not number.isdecimal() or '#' not in signature:
            raise ValueError(f'unexpected signature: {line!r}')
        rows[int(number)] = line
    return rows


def rank(ids, accepted):
    return next((n for n, key in enumerate(ids, 1) if key in accepted), None)


def relaxed_menu(words, all_hits):
    """Merge single-word results by word coverage, best existing rank and ID."""
    positions, lines = {}, {}
    for word in dict.fromkeys(words):
        hits = all_hits((word,))
        lines.update(hits)
        for n, key in enumerate(hits, 1):
            positions.setdefault(key, []).append(n)
    order = sorted(positions, key=lambda key: (-len(positions[key]), min(positions[key]), key))
    shown = [lines[key] for key in order[:4]]
    if len(order) > 4:
        shown.append(f'+{len(order) - 4}')
    return ''.join(line + '\n' for line in shown)


def audit(bins, encoding):
    def tokens(s):
        return len(encoding.encode_ordinary(s))

    @cache
    def lookup(words):
        return invoke(bins, ('8', *words))[1]

    @cache
    def all_hits(words):
        return menu(lookup(('-n', '999', *words)))

    def measurement(text, accepted):
        signatures = menu(text)
        ids = list(signatures)
        place = rank(ids, accepted)
        detail = None
        if place:
            command = str(ids[place - 1])
            output = lookup((command,))
            detail = {'id': int(command), 'query_tokens': tokens('8 ' + command),
                      'output_tokens': tokens(output), 'signature': output.rstrip('\n')}
        return {'visible_ids': ids, 'first_suggestion': next(iter(signatures.values()), None),
                'first_accepted_rank': place, 'output_tokens': tokens(text), 'detail_if_selected': detail}

    probes = []
    for group, intent, accepted, *queries in CASES:
        for query in queries:
            words = tuple(query.split())
            output = lookup(words)
            unlimited = all_hits(words)
            if list(menu(output)) != list(unlimited)[:8]:
                raise ValueError(f'default and unlimited results disagree for {query!r}')
            relaxed = relaxed_menu(words, all_hits) if not output and len(words) > 1 else output
            probes.append({'group': group, 'intent': intent, 'accepted_ids': accepted, 'query': query,
                           'query_tokens': tokens('8 ' + query), 'unlimited_rank': rank(unlimited, accepted),
                           'baseline': measurement(output, accepted), 'candidate': measurement(relaxed, accepted)})
    totals = {}
    for name in ('baseline', 'candidate'):
        counts = Counter()
        for p in probes:
            m = p[name]
            counts['probes'] += 1
            counts['menu_output_tokens'] += m['output_tokens']
            counts['query_plus_menu_tokens'] += p['query_tokens'] + m['output_tokens']
            if p['accepted_ids']:
                counts['supported'] += 1
                counts['top_1'] += m['first_accepted_rank'] == 1
                counts['visible'] += m['first_accepted_rank'] is not None
                counts['empty_supported'] += not m['visible_ids']
                counts['non_target_first_supported'] += bool(m['visible_ids']) and m['first_accepted_rank'] != 1
            else:
                counts['unsupported'] += 1
                counts['unsupported_with_suggestions'] += bool(m['visible_ids'])
        totals[name] = counts

    example = []
    for argv in (('8', 'fs', 'mode'), ('8', '123'), ('123', '/dev/null')):
        status, output = invoke(bins, argv)
        if (status or (argv[1] == 'fs' and rank(menu(output), (123,)) != 1)
                or (argv[1] == '123' and list(menu(output)) != [123])
                or (argv[0] == '123' and not re.fullmatch(r'[0-7]+\n', output))):
            raise ValueError(f'onboarding example failed: {argv}')
        example.append({'command': shlex.join(argv), 'output': output, 'command_tokens': tokens(shlex.join(argv)),
                        'output_tokens': tokens(output)})
    status, output = invoke(bins, ('8', 'KEYWORDS'))
    return {'encoding': encoding.name, 'cases': probes, 'summary': totals,
            'literal_placeholder': {'command': '8 KEYWORDS', 'status': status, 'output_tokens': tokens(output)},
            'example_hint': EXAMPLE_HINT, 'hint_tokens': tokens(EXAMPLE_HINT), 'example': example,
            'hint_and_example_tokens': tokens(EXAMPLE_HINT) + sum(row['command_tokens'] + row['output_tokens']
                                                                  for row in example)}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--bin-dir', type=Path, required=True, help='directory containing the installed numeric aliases')
    cli.add_argument('--encoding', default='o200k_base')
    args = cli.parse_args()
    try:
        import tiktoken
    except ImportError:
        cli.exit(2, 'Install tiktoken for token measurements.\n')
    bins = args.bin_dir.resolve()
    report = audit(bins, tiktoken.get_encoding(args.encoding))
    report['lookup_binary_sha256'] = hashlib.sha256((bins / '8').read_bytes()).hexdigest()
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()
