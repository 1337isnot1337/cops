"""Single-field and tabular reads for the GitHub CLI."""

import base64
import json
import re
from pathlib import PurePosixPath
from urllib.parse import quote, urlencode

from cops import CopsError, emit, positive_int, run
from cops_brief import brief_paths, check_lines, step_lines
from cops_github import compact_parser, emit_rows, gh_json, graphql_location, read_issue, tsv_cell


PR_PATHS_QUERY = (
    'query($owner:String!,$repo:String!,$number:Int!,$endCursor:String){'
    'repository(owner:$owner,name:$repo){pullRequest(number:$number){'
    'files(first:100,after:$endCursor){nodes{path} pageInfo{hasNextPage endCursor}}}}}'
)
PR_PATHS_FILTER = '.data.repository.pullRequest.files.nodes | map(.path) | @json'
PR_COUNT_QUERY = (
    'query($owner:String!,$repo:String!,$number:Int!){'
    'repository(owner:$owner,name:$repo){pullRequest(number:$number){changedFiles}}}'
)
PR_COUNT_FILTER = '.data.repository.pullRequest.changedFiles'
# Match gh's run export, which prints an empty string for a missing conclusion.
JOBS_FILTER = (
    '{jobs:[.jobs[] | {name,steps:[.steps[]? | {number,name,status,conclusion:(.conclusion // "")}]}]} | @json'
)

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

VIEW_DEFAULTS = {
    'issue': ('state', 'title', 'labels.name', 'assignees.login'),
    'pr': ('state', 'headRefOid', 'mergeCommit.oid', 'url', 'baseRefName', 'headRefName'),
    'run': ('status', 'conclusion', 'jobs.name', 'jobs.status', 'jobs.conclusion'),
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
        p.add_argument('-c', '--count', action='store_true', help='include the total number of comments')
        p.add_argument('-u', '--url', action='store_true', help='include a link before each body')
        p.add_argument('-m', '--chars', type=positive_int, help='preview characters per body (--save keeps full bodies)')
    elif domain == 'pr':
        for name, description, handler in [
            ('files', 'paths changed by a PR', pr_files),
            ('reviews', 'reviewers, states and submission times', pr_reviews),
            ('checks', 'check names, buckets and states', pr_checks),
        ]:
            p = parser(name, description, handler)
            p.add_argument('number', type=positive_int)
            if name == 'files':
                p.add_argument('--use-rest', action='store_true', help='use REST for hosts without GraphQL')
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
        p = parser('file', 'UTF-8 GitHub file or inclusive line range', repo_contents)
        p.add_argument('path')
        p.add_argument('first', nargs='?', type=positive_int, help='read just this line unless LAST is given')
        p.add_argument('last_line', nargs='?', type=positive_int, metavar='last')
        p.add_argument('-n', '--number', action='store_true', help='include line numbers')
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
        p = parser('view', 'select multiple fields in one GitHub view request', selected_view)
        p.add_argument('domain', choices=VIEW_DEFAULTS)
        p.add_argument('number', type=positive_int)
        p.add_argument('columns', nargs='*', metavar='FIELD',
                       help='gh JSON field or dotted path, e.g. title labels.name jobs.0.status')
        p.epilog = 'Defaults by view. ' + '. '.join(
            key + ' → ' + ' '.join(values) for key, values in VIEW_DEFAULTS.items()) + (
            '. Run defaults print one row per job after the run status.')


def view_path(value, path):
    if not path or value is None:
        return value
    key = path[0]
    if isinstance(value, list):
        if not key.isdigit():
            return [view_path(item, path) for item in value]
        index = int(key)
        value = value[index] if index < len(value) else None
    elif isinstance(value, dict):
        value = value.get(key)
    else:
        return None
    return view_path(value, path[1:])


def selected_view(args):
    columns = {}
    for field in args.columns or VIEW_DEFAULTS[args.domain]:
        if not re.fullmatch(r'[A-Za-z_]\w*(?:\.(?:[A-Za-z_]\w*|[0-9]{1,18})){0,63}', field, re.ASCII):
            raise CopsError(f'invalid view field: {field}')
        columns[field] = field.split('.')
    fields = dict.fromkeys(path[0] for path in columns.values())
    obj = gh_json(args, [args.domain, 'view', str(args.number)], fields)
    if not isinstance(obj, dict) or not fields.keys() <= obj.keys():
        raise CopsError('missing fields in gh view response')
    row = {field: view_path(obj, path) for field, path in columns.items()}
    if args.domain == 'run' and not args.columns:
        jobs = obj['jobs']
        if not isinstance(jobs, list) or not all(isinstance(job, dict) for job in jobs):
            raise CopsError('invalid jobs in gh view response')
        lines = ['\t'.join(tsv_cell(obj[k]) for k in ('status', 'conclusion'))]
        lines.extend('\t'.join(tsv_cell(job.get(k)) for k in ('name', 'status', 'conclusion')) for job in jobs)
    else:
        cells = [tsv_cell(v) if isinstance(v, str)
                 else json.dumps(v, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
                 for v in row.values()]
        lines = ['\t'.join(cells)]
    emit(args, row, lines, raw=obj)
    return 0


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


def recent_query(count, url):
    total = 'totalCount ' if count else ''
    link = 'url ' if url else ''
    return ('query($owner:String!,$repo:String!,$number:Int!,$last:Int!){repository(owner:$owner,name:$repo)'
            '{issue(number:$number){comments(last:$last){' + total +
            'nodes{createdAt author{login} ' + link + 'body}}}}}')


def recent_comments(args):
    if args.limit > 100:
        raise CopsError('maximum comment count is 100')
    query = recent_query(args.count, args.url)
    comments = read_issue(args, query, '-F', f'last={args.limit}')['comments']
    rows, lines = [], []
    result = {'total': comments['totalCount']} if args.count else {}
    if args.count:
        lines.append(f"{result['total']} comments")
    for node in comments['nodes']:
        row = dict(createdAt=node['createdAt'], author=(node['author'] or {}).get('login'))
        if args.url:
            row['url'] = node['url']
        rows.append({**row, 'body': node['body']})
        text = node['body'][:args.chars]
        row['body'] = text + ('…' if text != node['body'] else '')
        lines.append('\t'.join(map(tsv_cell, row.values())))
    shown = rows if not args.chars else [
        {**r, 'body': r['body'][:args.chars], 'body_truncated': len(r['body']) > args.chars} for r in rows]
    if lines or getattr(args, 'json', False) or getattr(args, 'save', None):
        emit(args, dict(result, rows=shown), lines, raw=dict(result, rows=rows))
    return 0


def valid_repo(repo):
    return re.fullmatch(r'[A-Za-z0-9-]+/[A-Za-z0-9_.-]+', repo) and repo.split('/')[1] not in ('.', '..')


def api_repo(args):
    if args.repo is None:
        return 'repos/{owner}/{repo}'
    if not valid_repo(args.repo):
        raise CopsError('expected OWNER/REPO')
    return 'repos/' + args.repo


def pr_files(args):
    repo = api_repo(args)
    if args.use_rest or args.number > 2**31 - 1:
        return api_paths(args, f'{repo}/pulls/{args.number}/files?per_page=100', '[.[].filename] | @json')
    variables = [*graphql_location(args), '-F', f'number={args.number}']
    # A local --jq filter on REST still downloads every patch. Select only
    # the requested fields at GitHub, and keep saves and matches exhaustive.
    if args.command == 'paths' and args.limit == 0 and not args.match and not getattr(args, 'save', None):
        result = run(['gh', 'api', 'graphql', '-f', 'query=' + PR_COUNT_QUERY, *variables, '--jq', PR_COUNT_FILTER])
        count = json.loads(result.stdout)
        if type(count) is not int or count < 0:
            raise CopsError('expected a GitHub changed file count')
        emit(args, dict(paths=[], total=count), [f"{count} {'path' if count == 1 else 'paths'}"])
        return 0
    return api_paths(args, 'graphql', PR_PATHS_FILTER, '-f', 'query=' + PR_PATHS_QUERY, *variables)


def commit_files(args):
    if not args.rev or args.rev in ('.', '..'):
        raise CopsError('expected a Git revision')
    endpoint = f'{api_repo(args)}/commits/{quote(args.rev, safe="")}?per_page=100'
    return api_paths(args, endpoint, '[.files[].filename] | @json')


def api_paths(args, endpoint, projection, *fields):
    result = run(['gh', 'api', '--paginate', endpoint, *fields, '--jq', projection])
    if not result.stdout or result.stdout.isspace():
        raise CopsError('expected a GitHub file list')
    paths = []
    for line in result.stdout.split('\n'):
        if not line:
            continue
        page = json.loads(line)
        if not isinstance(page, list) or not all(isinstance(p, str) and p and '\0' not in p for p in page):
            raise CopsError('expected a GitHub file list')
        paths.extend(page)
    if args.command == 'paths':
        return brief_paths(args, paths, limited=len(paths) >= 3000)
    if paths or getattr(args, 'json', False) or getattr(args, 'save', None):
        summary = {'paths': paths}
        lines = [] if getattr(args, 'json', False) else [tsv_cell(path) for path in paths]
        if len(paths) >= 3000:
            summary['possibly_incomplete'] = True
            lines.append('[GitHub file limit reached]')
        emit(args, summary, lines)
    return 0


def repo_contents(args):
    if args.contents_type == 'file' and args.last_line is not None and args.first > args.last_line:
        raise CopsError('first line must be at most the last line')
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
    if not isinstance(content, dict) or not isinstance(content.get('type'), str):
        raise CopsError('expected a GitHub contents response')
    if content['type'] != args.contents_type or content.get('submodule_git_url'):
        raise CopsError(f'expected {args.contents_type}, got {content["type"]} at {args.path}')
    if args.contents_type == 'dir':
        members = content.get('entries')
        if not isinstance(members, list) or any(not isinstance(e, dict) or not isinstance(e.get('type'), str)
                                                or not isinstance(e.get('name'), str) for e in members):
            raise CopsError('expected GitHub directory entries')
        entries = [{'type': e['type'], 'name': e['name']} for e in members]
        lines = [e['type'] + '\t' + tsv_cell(e['name']) for e in entries]
        result = {'entries': entries}
        if len(entries) >= 1000:
            result['possibly_incomplete'] = True
            lines.append('[GitHub directory limit reached]')
        if entries or getattr(args, 'json', False) or getattr(args, 'save', None):
            emit(args, result, lines)
        return 0
    if not isinstance(content.get('sha'), str):
        raise CopsError('expected a GitHub file SHA')
    if content.get('encoding') == 'base64' and isinstance(content.get('content'), str):
        data = base64.b64decode(''.join(content['content'].split()), validate=True)
    elif content.get('encoding') == 'none' and re.fullmatch(r'(?:[a-f0-9]{40}|[a-f0-9]{64})', content['sha']):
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
    full = {'path': args.path, 'sha': content['sha'], 'text': text}
    if args.first is not None or args.number:
        from io import BytesIO
        from cops_reads import emit_lines, slice_lines
        args.last_line = args.last_line or args.first or len(data) + 1
        args.first = args.first or 1
        return emit_lines(args, slice_lines(args, BytesIO(data)), path=args.path, sha=content['sha'], raw=full)
    if text or getattr(args, 'json', False) or getattr(args, 'save', None):
        emit(args, full, [text], end='')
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


def step_jobs(args):
    # Only the compact steps command has a matching native jobs endpoint.
    # Keep run view when gh must choose the repository or host.
    if args.command != 'steps' or args.repo is None or not valid_repo(args.repo):
        return gh_json(args, ['run', 'view', str(args.number)], ['jobs'])['jobs']
    endpoint = f'{api_repo(args)}/actions/runs/{args.number}/jobs'
    pages = run(['gh', 'api', endpoint, '--paginate', '--jq', JOBS_FILTER]).stdout
    if not pages.strip():
        raise CopsError('expected GitHub Actions jobs')
    return [job for page in pages.split('\n') if page for job in json.loads(page)['jobs']]


def run_steps(args):
    jobs = step_jobs(args)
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
