"""Compact text for high-volume file lists and GitHub reads."""

from argparse import ArgumentTypeError
from itertools import groupby
import json
from os.path import commonprefix
from posixpath import dirname

from cops import emit, output_flags, page_number, positive_int, run
from cops_github import tsv_cell


def path_source(value):
    if value.startswith('@') and len(value) > 1:
        return value[1:]
    if value.isascii() and value.isdecimal() and int(value) > 0:
        return int(value)
    raise ArgumentTypeError('use a positive PR number or @REF for a remote commit')


def add_brief_reads(commands):
    from cops_github_reads import pr_checks, run_steps, workflow_list
    from cops_local_reads import git_paths

    specs = [
        ('paths', 'changed paths for PR or @COMMIT', remote_paths),
        ('tree', 'local Git tree paths at REV (default HEAD)', git_paths),
        ('checks', 'PR checks, optionally by bucket', pr_checks),
        ('steps', 'Actions steps, optionally by status or conclusion', run_steps),
        ('workflows', 'workflow IDs, names and states', workflow_list),
        ('body', 'issue or PR body, optionally matching numbered lines', read_body),
    ]
    for name, description, handler in specs:
        p = commands.add_parser(name, description=description)
        p.set_defaults(handler=handler)
        if name != 'tree':
            p.add_argument('-R', '--repo', metavar='OWNER/REPO', help='defaults to the current gh repository')
        if name in ('paths', 'tree'):
            p.add_argument('-n', '--limit', type=page_number, help='show total and up to N paths, 0 for count only')
            p.add_argument('-s', '--skip', type=page_number, help='skip N matches, show 40 unless -n is set')
        if name == 'paths':
            p.add_argument('source', type=path_source, metavar='PR|@REF')
        elif name == 'tree':
            p.add_argument('rev', nargs='?', default='HEAD', metavar='REV')
            p.set_defaults(read='tree-files')
        elif name == 'workflows':
            p.add_argument(
                '-n',
                '--limit',
                type=positive_int,
                default=50,
                help='maximum results (default 50)',
            )
        else:
            p.add_argument('number', type=positive_int, metavar='ID')
        if name == 'checks':
            p.add_argument(
                'match',
                nargs='?',
                metavar='BUCKET',
                choices=('pass', 'fail', 'pending', 'skipping', 'cancel'),
            )
        elif name == 'steps':
            p.add_argument('match', nargs='?', metavar='STATE', help='exact status or conclusion')
        else:
            p.add_argument(
                'match',
                nargs='?',
                metavar='TEXT',
                help='case-insensitive name substring' if name == 'workflows' else 'literal substring',
            )
        output_flags(p)


def remote_paths(args):
    from cops_github_reads import commit_files, pr_files

    if isinstance(args.source, int):
        args.number = args.source
        return pr_files(args)
    args.rev = args.source
    return commit_files(args)


def literal(value):
    if value and value.isprintable() and not value.startswith('"'):
        return value
    return json.dumps(value, ensure_ascii=True)


def template_group(group, depth=0):
    plain = [literal(p) for p in group]
    if len(group) < 2:
        return plain
    prefix = commonprefix(group)
    tails = [p[len(prefix) :] for p in group]
    best = plain
    if all(p.isprintable() and '…' not in p and not p.startswith('"') for p in group):
        suffix = commonprefix([s[::-1] for s in tails])[::-1]
        if (len(prefix) + len(suffix)) * (len(group) - 1) >= 12 + 3 * len(group):
            best = [prefix + '…' + suffix, *['\t' + literal(t.removesuffix(suffix)) for t in tails]]
    if len(group) >= 4 and depth < 5 and any(tails):
        # Adjacent filename families can share much longer stems than their parent directory.
        # Bound the lookahead depth and retain the flatter format unless splitting pays for the headers.
        split = []
        for _, members in groupby(group, lambda p: p[len(prefix) : len(prefix) + 1]):
            split.extend(template_group(list(members), depth + 1))
        if sum(map(len, split)) + 4 * len(split) < sum(map(len, best)) + 4 * len(best):
            best = split
    return best


def path_lines(paths):
    """A template containing … is followed by tab-indented substitutions in original order."""
    for _, members in groupby(paths, dirname):
        yield from template_group(list(members))


def brief_paths(args, paths, limited=False):
    selected = [p for p in paths if args.match in p] if args.match else paths
    paged = args.limit is not None or args.skip is not None
    start = args.skip or 0
    limit = args.limit if args.limit is not None else 40
    result = {'paths': selected[start:start + limit] if paged else selected}
    lines = [] if getattr(args, 'json', False) else list(path_lines(result['paths']))
    if paged:
        total = result['total'] = len(selected)
        lines.insert(0, f"{total} {'path' if total == 1 else 'paths'}")
        if limit and start + limit < total:
            result['next'] = start + limit
            lines.append(f'+ -s {start + limit}')
    if limited:
        result['possibly_incomplete'] = True
        lines.append('[GitHub file limit reached]')
    if lines or getattr(args, 'json', False) or getattr(args, 'save', None):
        raw = None
        if paged and getattr(args, 'save', None):
            raw = dict(result, paths=selected)
            raw.pop('next', None)
        emit(args, result, lines, raw=raw)
    return 0


def check_lines(rows):
    for (bucket, state), group in groupby(rows, lambda r: (r['bucket'], r['state'])):
        yield '[' + tsv_cell(bucket) + '\t' + tsv_cell(state) + ']'
        for name, repeated in groupby(group, lambda r: r['name']):
            count = sum(1 for _ in repeated)
            yield (f'{count}\t' if count >= 2 else '') + tsv_cell(name)


def step_lines(steps):
    for (status, conclusion), members in groupby(steps, lambda s: (s['status'], s['conclusion'])):
        group = list(members)
        state = tsv_cell(status) + '\t' + tsv_cell(conclusion)
        if len(group) >= 3:
            yield '\t[' + state + ']'
        for step in group:
            detail = '\t' + str(step['number']) + '\t' + tsv_cell(step['name'])
            yield detail if len(group) >= 3 else detail + '\t' + state


def read_body(args):
    from cops_github_reads import api_repo, show_value

    endpoint = f'{api_repo(args)}/issues/{args.number}'
    body = json.loads(run(['gh', 'api', endpoint, '--jq', '(.body // "") | @json']).stdout)
    if args.match is None:
        return show_value(args, 'body', body)
    physical = body.removesuffix('\n').split('\n') if body else []
    hits = [{'line': n, 'text': s} for n, s in enumerate(physical, 1) if args.match in s]
    if hits or getattr(args, 'json', False) or getattr(args, 'save', None):
        emit(args, {'matches': hits}, [f"{h['line']}:{h['text']}" for h in hits])
    return 0 if hits else 1
