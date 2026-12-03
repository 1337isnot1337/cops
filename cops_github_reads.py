"""Single-field and tabular reads for the GitHub CLI."""

import base64
import json
import re
from pathlib import PurePosixPath
from urllib.parse import quote, urlencode

from cops import CopsError, emit, positive_int, run
from cops_brief import brief_paths, check_lines, step_lines
from cops_github import compact_parser, emit_rows, gh_json, read_issue, tsv_cell

# name, gh field, optional projection within the field
FIELDS = {
    'issue': [
        ('body', 'body', None),
        ('title', 'title', None),
        ('state', 'state', None),
        ('labels', 'labels', 'name'),
        ('assignees', 'assignees', 'login'),
    ],
    'pr': [('body', 'body', None), ('head', 'headRefOid', None)],
}

# The order here is also the order of the output columns.
COLUMNS = {
    ('issue', 'dates'): ('createdAt', 'updatedAt', 'closedAt'),
    ('pr', 'branches'): ('baseRefName', 'headRefName'),
    ('run', 'status'): ('status', 'conclusion'),
}


def add_github_reads(sub, domain):
    def parser(name, description, handler):
        return compact_parser(sub, name, description, handler)

    for name, field, nested in FIELDS.get(domain, []):
        p = parser(name, 'print ' + (field if nested is None else f'{field} by {nested}'), view_field)
        p.add_argument('number', type=positive_int)
        p.set_defaults(field=field, nested=nested)
    for (kind, name), fields in COLUMNS.items():
        if kind == domain:
            p = parser(name, 'show ' + ', '.join(fields), view_columns)
            p.add_argument('number', type=positive_int)
            p.set_defaults(fields=fields)
    if domain == 'issue':
        p = parser('recent', 'last N comments with date, author and full body', recent_comments)
        p.add_argument('number', type=positive_int)
        p.add_argument('-n', '--limit', type=positive_int, default=3, help='1–100 (default 3)')
    elif domain == 'pr':
        for name, description, handler in [
            ('files', 'paths changed by a PR', pr_files),
            ('reviews', 'reviewers, states and submission times', pr_reviews),
            ('checks', 'check names, buckets and states', pr_checks),
        ]:
            parser(name, description, handler).add_argument('number', type=positive_int)
        p = parser('find-head', 'PR numbers, states and titles for an exact head branch', pr_find_head)
        p.add_argument('branch')
        p.add_argument('-n', '--limit', type=positive_int, default=30)
    elif domain == 'run':
        parser(
            'steps', 'every step grouped by job, with number, status and conclusion', run_steps
        ).add_argument('number', type=positive_int)
        p = parser('latest', 'newest Actions run ID for a workflow', latest_run)
        p.add_argument('workflow', help='workflow name, ID or filename')
        p.add_argument('-b', '--branch')
    elif domain == 'gh':
        p = parser('commit-files', 'changed paths for a GitHub commit', commit_files)
        p.add_argument('rev', metavar='REV')
        p = parser('dir', 'entry types and names in a GitHub directory', repo_contents)
        p.add_argument('path', nargs='?', default='.')
        p.add_argument('--ref', help='branch, tag or commit')
        p.set_defaults(contents_type='dir')
        p = parser('file', 'UTF-8 contents of a GitHub file', repo_contents)
        p.add_argument('path')
        p.add_argument('--ref', help='branch, tag or commit')
        p.set_defaults(contents_type='file')
        for name, field, description in [
            ('default', 'defaultBranchRef', 'default branch name'),
            ('name', 'nameWithOwner', 'repository owner/name'),
        ]:
            parser(name, description, repo_value).set_defaults(field=field)
        parser(
            'comment', 'full issue or PR conversation comment body by database ID', comment_body
        ).add_argument('number', type=positive_int)
        p = parser('workflows', 'workflow IDs, names and states, including disabled workflows', workflow_list)
        p.add_argument('-n', '--limit', type=positive_int, default=50)


def show_value(args, field, value):
    if value is not None or getattr(args, 'json', False) or getattr(args, 'save', None):
        emit(args, {field: value}, [] if value is None else [str(value)])
    return int(value is None)


def view_field(args):
    obj = gh_json(args, [args.command, 'view', str(args.number)], [args.field])
    value = obj[args.field]
    if args.nested is None:
        return show_value(args, args.field, value)
    values = [entry[args.nested] for entry in value]
    if values or getattr(args, 'json', False) or getattr(args, 'save', None):
        emit(args, {args.field: values}, [tsv_cell(v) for v in values])
    return 0


def view_columns(args):
    row = gh_json(args, [args.command, 'view', str(args.number)], args.fields)
    return emit_rows(args, [row], args.fields)


def recent_comments(args):
    if args.limit > 100:
        raise CopsError('maximum comment count is 100')
    query = (
        'query($owner:String!,$repo:String!,$number:Int!,$last:Int!){repository(owner:$owner,name:$repo)'
        '{issue(number:$number){comments(last:$last){nodes{createdAt author{login} body}}}}}'
    )
    nodes = read_issue(args, query, '-F', f'last={args.limit}')['comments']['nodes']
    rows = [{**node, 'author': (node['author'] or {}).get('login')} for node in nodes]
    return emit_rows(args, rows, ('createdAt', 'author', 'body'))


def api_repo(args):
    if args.repo is None:
        return 'repos/{owner}/{repo}'
    if not re.fullmatch(r'[A-Za-z0-9-]+/[A-Za-z0-9_.-]+', args.repo) or args.repo.split('/')[1] in (
        '.',
        '..',
    ):
        raise CopsError('expected OWNER/REPO')
    return 'repos/' + args.repo


def pr_files(args):
    endpoint = f'{api_repo(args)}/pulls/{args.number}/files?per_page=100'
    return api_paths(args, endpoint, '[.[].filename] | @json')


def commit_files(args):
    if not args.rev or args.rev in ('.', '..'):
        raise CopsError('expected a Git revision')
    endpoint = f'{api_repo(args)}/commits/{quote(args.rev, safe="")}?per_page=100'
    return api_paths(args, endpoint, '[.files[].filename] | @json')


def api_paths(args, endpoint, projection):
    result = run(['gh', 'api', '--paginate', endpoint, '--jq', projection])
    paths = [path for page in result.stdout.split('\n') if page for path in json.loads(page)]
    if args.command == 'paths':
        return brief_paths(args, paths, limited=len(paths) >= 3000)
    if paths or getattr(args, 'json', False) or getattr(args, 'save', None):
        summary = {'paths': paths}
        lines = [tsv_cell(path) for path in paths]
        if len(paths) >= 3000:
            summary['possibly_incomplete'] = True
            lines.append('[GitHub file limit reached]')
        emit(args, summary, lines)
    return 0


def repo_contents(args):
    repository = api_repo(args)
    path = PurePosixPath(args.path)
    if path.is_absolute() or '..' in path.parts:
        raise CopsError('expected a repository-relative path')
    endpoint = repository + '/contents'
    if path.parts:
        endpoint += '/' + quote(str(path), safe='/')
    if args.ref is not None:
        endpoint += '?' + urlencode({'ref': args.ref})
    raw = run(['gh', 'api', '-H', 'Accept: application/vnd.github.object+json', endpoint])
    content = json.loads(raw.stdout)
    if content['type'] != args.contents_type or content.get('submodule_git_url'):
        raise CopsError(f'expected {args.contents_type}, got {content["type"]} at {args.path}')
    if args.contents_type == 'dir':
        entries = [{'type': e['type'], 'name': e['name']} for e in content['entries']]
        lines = [e['type'] + '\t' + tsv_cell(e['name']) for e in entries]
        result = {'entries': entries}
        if len(entries) >= 1000:
            result['possibly_incomplete'] = True
            lines.append('[GitHub directory limit reached]')
        if entries or getattr(args, 'json', False) or getattr(args, 'save', None):
            emit(args, result, lines)
        return 0
    if content['encoding'] == 'base64':
        data = base64.b64decode(''.join(content['content'].split()), validate=True)
    elif content['encoding'] == 'none' and re.fullmatch(r'(?:[a-f0-9]{40}|[a-f0-9]{64})', content['sha']):
        # Larger files use a second request. Pin it to the blob from the metadata response.
        blob = repository + '/git/blobs/' + content['sha']
        raw = run(['gh', 'api', '-H', 'Accept: application/vnd.github.raw+json', blob])
        data = raw.stdout.encode('utf-8', 'surrogateescape')
    else:
        raise CopsError('GitHub returned an unsupported file encoding')
    if b'\0' in data:
        raise CopsError(f'{args.path}: expected a UTF-8 text file')
    try:
        text = data.decode('utf-8')
    except UnicodeDecodeError:
        raise CopsError(f'{args.path}: expected a UTF-8 text file') from None
    if text or getattr(args, 'json', False) or getattr(args, 'save', None):
        emit(args, {'path': args.path, 'sha': content['sha'], 'text': text}, [text], end='')
    return 0


def pr_reviews(args):
    reviews = gh_json(args, ['pr', 'view', str(args.number)], ['reviews'])['reviews']
    rows = [{**r, 'author': (r['author'] or {}).get('login')} for r in reviews]
    return emit_rows(args, rows, ('author', 'state', 'submittedAt'))


def pr_checks(args):
    fields = ('name', 'bucket', 'state')
    cmd = ['gh', 'pr', 'checks', str(args.number), '--json', ','.join(fields)]
    if args.repo is not None:
        cmd.extend(['-R', args.repo])
    proc = run(cmd, check=False)
    if proc.returncode not in (0, 1, 8) or not proc.stdout.strip():
        raise CopsError(proc.stderr.strip()[:1200] or 'gh pr checks returned no result')
    rows = json.loads(proc.stdout)
    if args.command == 'checks':
        if args.match:
            rows = [r for r in rows if r['bucket'] == args.match]
        if rows or getattr(args, 'json', False) or getattr(args, 'save', None):
            emit(args, {'rows': rows}, list(check_lines(rows)))
    else:
        emit_rows(args, rows, fields, group_by=('bucket', 'state'))
    return proc.returncode


def pr_find_head(args):
    fields = ('number', 'state', 'title')
    cmd = ['pr', 'list', '--head', args.branch, '--state', 'all', '--limit', str(args.limit)]
    return emit_rows(args, gh_json(args, cmd, fields), fields)


def run_steps(args):
    jobs = gh_json(args, ['run', 'view', str(args.number)], ['jobs'])['jobs']
    fields = ('number', 'name', 'status', 'conclusion')
    summary, lines = [], []
    for job in jobs:
        steps = [{key: step[key] for key in fields} for step in (job.get('steps') or [])]
        if args.command == 'steps' and args.match:
            steps = [s for s in steps if args.match in (s['status'], s['conclusion'])]
            if not steps:
                continue
        summary.append({'name': job['name'], 'steps': steps})
        lines.append(tsv_cell(job['name']))
        if args.command == 'steps':
            lines.extend(step_lines(steps))
        else:
            lines.extend('\t' + '\t'.join(tsv_cell(step[k]) for k in fields) for step in steps)
    if summary or getattr(args, 'json', False) or getattr(args, 'save', None):
        emit(args, {'jobs': summary}, lines)
    return 0


def latest_run(args):
    cmd = ['run', 'list', '--workflow', args.workflow, '--limit', '1']
    if args.branch is not None:
        cmd.extend(['--branch', args.branch])
    rows = gh_json(args, cmd, ['databaseId'])
    return show_value(args, 'databaseId', rows[0]['databaseId'] if rows else None)


def repo_value(args):
    cmd = ['gh', 'repo', 'view', '--json', args.field]
    if args.repo is not None:
        api_repo(args)
        cmd += ['--', args.repo]
    value = json.loads(run(cmd).stdout)[args.field]
    if args.field == 'defaultBranchRef':
        return show_value(args, 'defaultBranch', (value or {}).get('name'))
    return show_value(args, args.field, value)


def comment_body(args):
    endpoint = f'{api_repo(args)}/issues/comments/{args.number}'
    raw = run(['gh', 'api', endpoint, '--jq', '.body | @json']).stdout
    return show_value(args, 'body', json.loads(raw))


def workflow_list(args):
    fields = ('id', 'name', 'state')
    cmd = ['workflow', 'list', '--all', '--limit', str(args.limit)]
    if args.command == 'workflows' and args.match:
        endpoint = api_repo(args) + '/actions/workflows?per_page=100'
        data = run(['gh', 'api', '--paginate', endpoint, '--jq', '[.workflows[] | {id,name,state}] | @json'])
        needle = args.match.casefold()
        rows = [r for page in data.stdout.split('\n') if page for r in json.loads(page)
                if needle in r['name'].casefold()][:args.limit]
    else:
        rows = gh_json(args, cmd, fields)
    return emit_rows(args, rows, fields, group_by=('state',))
