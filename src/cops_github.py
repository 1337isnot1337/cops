"""Bounded reads of GitHub issue threads and Actions runs."""
from collections import Counter
from itertools import groupby
import json
import re
import subprocess
import time

from cops import CopsError, emit, output_flags, positive_float, positive_int, run


ISSUE_QUERY = """query($owner:String!, $repo:String!, $number:Int!, $last:Int!) {
  repository(owner:$owner, name:$repo) {
    nameWithOwner
    issue(number:$number) {
      number title url state stateReason createdAt updatedAt body author { login }
      labels(first:100) { totalCount nodes { name } }
      assignees(first:100) { totalCount nodes { login } }
      comments(last:$last) { totalCount nodes { url createdAt updatedAt body author { login } } }
    }
  }
}"""
CHECKS_QUERY = """query($owner:String!, $repo:String!, $limit:Int!) {
  repository(owner:$owner, name:$repo) { %s }
}
fragment Checks on Commit {
  oid
  checkSuites(last:$limit) {
    totalCount nodes {
      branch { prefix name } status conclusion
      workflowRun { databaseId event runAttempt url workflow { name } }
      all:checkRuns(filterBy:{checkType:LATEST}) { totalCount }
      completed:checkRuns(filterBy:{checkType:LATEST, statuses:[COMPLETED]}) { totalCount }
      passed:checkRuns(filterBy:{checkType:LATEST, conclusions:[SUCCESS]}) { totalCount }
      neutral:checkRuns(filterBy:{checkType:LATEST, conclusions:[SKIPPED, NEUTRAL]}) { totalCount }
      failed:checkRuns(first:10, filterBy:{checkType:LATEST, conclusions:[FAILURE, TIMED_OUT, STALE, STARTUP_FAILURE, ACTION_REQUIRED, CANCELLED]}) {
        totalCount nodes { name conclusion }
      }
    }
  }
}"""
RUN_FIELDS = 'databaseId,attempt,workflowName,displayTitle,url,headBranch,headSha,event,status,conclusion,jobs'


def add_github_parsers(commands):
    from cops_github_reads import add_github_reads
    gh = commands.add_parser('gh', help='GitHub repository, workflows and API limits')
    sub = gh.add_subparsers(required=True)
    add_github_reads(sub, 'gh')
    p = sub.add_parser('rate', help='remaining requests and reset times by resource')
    p.add_argument('resources', nargs='*', metavar='RESOURCE', help='default: core, search, graphql')
    p.add_argument('--remaining', action='store_true', help='only remaining counts')
    output_flags(p); p.set_defaults(handler=rate_limits)
    issue = commands.add_parser('issue', help='GitHub issue and newest comments')
    sub = issue.add_subparsers(required=True)
    add_github_reads(sub, 'issue')
    add_search(sub, 'issue')
    p = compact_parser(sub, 'comments', 'latest issue comment body, URL, or total count', issue_comment)
    p.add_argument('number', type=positive_int)
    field = p.add_mutually_exclusive_group()
    field.add_argument('--url', action='store_true')
    field.add_argument('--count', action='store_true')
    p = sub.add_parser('inspect', help='read an issue and its comment tail')
    p.add_argument('repo', metavar='OWNER/REPO', nargs='?', help='defaults to the gh repository for this checkout')
    p.add_argument('number', type=positive_int)
    p.add_argument('-n', '--last', type=int, default=3, help='newest comments to fetch, 0–100 (default: 3)')
    p.add_argument('-m', '--chars', type=positive_int, default=1000, help='preview characters per body')
    p.add_argument('-q', '--brief', action='store_true', help='omit issue and comment links in text output')
    output_flags(p)
    p.set_defaults(handler=issue_inspect)

    runs = commands.add_parser('run', help='GitHub Actions jobs, current steps and progress')
    sub = runs.add_subparsers(required=True)
    add_github_reads(sub, 'run')
    p = compact_parser(sub, 'jobs', 'job name, status and conclusion per row', run_jobs)
    p.add_argument('run_id', type=positive_int)
    p = compact_parser(sub, 'list', 'recent run IDs, statuses, conclusions and commit checks', run_list)
    p.add_argument('-n', '--limit', type=positive_int, default=20)
    for short, field in [('-w', 'workflow'), ('-b', 'branch'), ('-c', 'commit')]:
        p.add_argument(short, '--' + field)
    p.add_argument('-q', '--brief', action='store_true',
                   help='show shared fields once for --checks')
    p.add_argument('-j', '--checks', nargs='+', action='extend', metavar='REV',
                   help='job totals for local revisions, full commit IDs, pr:N or merge:N (100 suites total)')
    for watch in (False, True):
        p = sub.add_parser('watch' if watch else 'inspect',
                           help='follow one run to completion' if watch else 'summarize one run')
        p.add_argument('repo', metavar='OWNER/REPO', nargs='?', help='defaults to the gh repository for this checkout')
        p.add_argument('run_id', type=positive_int, nargs='?', metavar='RUN_ID',
                       help='omit to select the latest matching run')
        for short, field in [('-w', 'workflow'), ('-b', 'branch'), ('-c', 'commit')]:
            p.add_argument(short, '--' + field, help='filter the latest run by ' + field)
        p.add_argument('-n', '--limit', type=positive_int, default=10, help='number of jobs to show (default: 10)')
        p.add_argument('-q', '--brief', action='store_true', help='totals and failing or active jobs only')
        p.add_argument('--timeout', type=positive_float, default=300 if watch else 30, help='total time budget in seconds')
        if watch:
            p.add_argument('--interval', type=positive_float, default=10, help='seconds between reads (default: 10)')
        output_flags(p)
        p.set_defaults(handler=actions_run, watch=watch)


def graphql_location(args):
    location = ['-F', 'owner={owner}', '-F', 'repo={repo}']
    if args.repo is not None:
        owner, sep, name = args.repo.partition('/')
        if not sep or not owner or not name or '/' in name:
            raise CopsError('repository must be OWNER/REPO')
        location = ['-f', 'owner=' + owner, '-f', 'repo=' + name]
    return location


def graphql_repository(args, query, *variables):
    command = ['gh', 'api', 'graphql', '-f', 'query=' + query, *graphql_location(args), *variables]
    reply = json.loads(run(command, timeout=getattr(args, 'timeout', 30)).stdout)
    if not isinstance(reply, dict):
        raise CopsError('expected a GitHub GraphQL response')
    if reply.get('errors'):
        raise CopsError(str(reply['errors'])[:1200])
    data = reply.get('data')
    repo = data.get('repository') if isinstance(data, dict) else None
    return repo if isinstance(repo, dict) else {}


def read_issue(args, query, *variables):
    repo = graphql_repository(args, query, '-F', f'number={args.number}', *variables)
    issue = repo.get('issue')
    if not issue:
        raise CopsError('issue not found or inaccessible')
    if not isinstance(issue, dict) or not isinstance(issue.get('comments'), dict):
        raise CopsError('expected a GitHub issue response with comments')
    if args.repo is None and 'nameWithOwner' in repo:
        args.repo = repo['nameWithOwner']
    return issue


def issue_inspect(args):
    if not 0 <= args.last <= 100:
        raise CopsError('--last must be between 0 and 100')
    issue = read_issue(args, ISSUE_QUERY, '-F', f'last={args.last}')
    comments = issue['comments']
    result = {**issue, 'repository': args.repo, 'body': issue['body'][:args.chars],
              'body_truncated': len(issue['body']) > args.chars, 'comments_total': comments['totalCount'],
              'comments': [{**c, 'body': c['body'][:args.chars], 'body_truncated': len(c['body']) > args.chars}
                           for c in comments['nodes']]}
    lines = [f"#{issue['number']} {issue['title']} [{issue['state']}]"]
    if not args.brief:
        lines[0] += f"  {issue['url']}"
    if issue['body']:
        lines.append(result['body'] + ('…' if result['body_truncated'] else ''))
    shown, total = len(result['comments']), result['comments_total']
    lines.append(f"comments {shown}/{total}" if args.brief else f"Newest comments ({shown} of {total})")
    for comment in result['comments']:
        who = (comment['author'] or {}).get('login', '[deleted]')
        link = '' if args.brief else f"  {comment['url']}"
        lines.extend([f"{comment['createdAt']}  {who}{link}",
                      comment['body'] + ('…' if comment['body_truncated'] else '')])
    emit(args, result, lines, raw={'repository': args.repo, **issue})
    return 0


def compact_parser(sub, name, help_text, handler):
    p = sub.add_parser(name, help=help_text)
    p.add_argument('-R', '--repo', metavar='OWNER/REPO', help='defaults to the gh repository for this checkout')
    output_flags(p)
    p.set_defaults(handler=handler)
    return p


def add_search(sub, kind):
    p = compact_parser(sub, 'list', f'search {kind} numbers and titles', search_items)
    p.add_argument('query', nargs='?', help='GitHub search query')
    states = ['open', 'closed', 'all'] + (['merged'] if kind == 'pr' else [])
    p.add_argument('--state', choices=states, default='all' if kind == 'issue' else 'open')
    p.add_argument('-n', '--limit', type=positive_int, default=30)
    p.add_argument('--show-state', action='store_true', help='include state between number and title')


def add_pr_reads(sub):
    from cops_github_reads import add_github_reads
    add_github_reads(sub, 'pr')
    add_search(sub, 'pr')
    p = compact_parser(sub, 'state', 'PR state, head SHA, merge SHA and URL', pr_state)
    p.add_argument('number', type=positive_int)
    p = compact_parser(sub, 'merge-sha', 'print the merge commit OID', pr_merge_sha)
    p.add_argument('number', type=positive_int)


def gh_json(args, command, fields):
    repo = ['-R', args.repo] if args.repo is not None else []
    return json.loads(run(['gh', *command, *repo, '--json', ','.join(fields)]).stdout)


def pr_state(args):
    row = gh_json(args, ['pr', 'view', str(args.number)], ['state', 'headRefOid', 'mergeCommit', 'url'])
    oid = (row['mergeCommit'] or {}).get('oid') or ''
    emit(args, row, ['\t'.join([row['state'], row['headRefOid'] or '', oid, row['url']])])
    return 0


def rate_limits(args):
    data = json.loads(run(['gh', 'api', 'rate_limit']).stdout)['resources']
    names = args.resources or ['core', 'search', 'graphql']
    unknown = [name for name in names if name not in data]
    if unknown:
        raise CopsError('unavailable rate-limit resource: ' + ', '.join(unknown))
    if args.remaining:
        results = {name: data[name]['remaining'] for name in names}
        lines = [str(value) if len(results) == 1 else f'{name}\t{value}' for name, value in results.items()]
    else:
        results = {name: data[name] for name in names}
        lines = ['resource\tremaining\tlimit\tused\treset']
        for name, value in results.items():
            fields = [str(value.get(k, '')) for k in ('remaining', 'limit', 'used', 'reset')]
            lines.append('\t'.join([name, *fields]))
    emit(args, {'resources': results}, lines)
    return 0


def tsv_cell(value):
    return str(value if value is not None else '').replace('\\', '\\\\').replace('\t', '\\t').replace('\r', '\\r').replace('\n', '\\n')


def emit_rows(args, rows, fields, *, group_by=()):
    result = [{k: row[k] for k in fields} for row in rows]
    def cells(row, keys):
        return '\t'.join(tsv_cell(row[key]) for key in keys)
    if group_by:
        lines = []
        details = [key for key in fields if key not in group_by]
        for header, members in groupby(result, key=lambda row: cells(row, group_by)):
            lines.append('[' + header + ']')
            lines.extend(cells(row, details) for row in members)
    else:
        lines = [cells(row, fields) for row in result]
    if lines or getattr(args, 'json', False) or getattr(args, 'save', None):
        emit(args, {'rows': result}, lines)
    return 0


def comment_query(field):
    selection = 'totalCount' if field == 'count' else 'nodes { ' + field + ' }'
    return ('query($owner:String!,$repo:String!,$number:Int!){repository(owner:$owner,name:$repo)'
            '{issue(number:$number){comments(last:1){' + selection + '}}}}')


def issue_comment(args):
    field = 'count' if args.count else 'url' if args.url else 'body'
    comments = read_issue(args, comment_query(field))['comments']
    if args.count:
        value = comments['totalCount']
    else:
        value = comments['nodes'][0][field] if comments['nodes'] else None
    if value is not None or getattr(args, 'json', False) or getattr(args, 'save', None):
        emit(args, {field: value}, [] if value is None else [str(value)])
    return int(value is None)


def search_items(args):
    fields = ['number', 'state', 'title'] if args.show_state else ['number', 'title']
    command = [args.command, 'list', '--state', args.state, '--limit', str(args.limit)]
    if args.query:
        command += ['--search', args.query]
    return emit_rows(args, gh_json(args, command, fields), fields)


def pr_merge_sha(args):
    commit = gh_json(args, ['pr', 'view', str(args.number)], ['mergeCommit'])['mergeCommit']
    oid = commit['oid'] if commit else None
    if oid or getattr(args, 'json', False) or getattr(args, 'save', None):
        emit(args, {'oid': oid}, [oid] if oid else [])
    return int(oid is None)


def check_refs(refs):
    # Full IDs and PR numbers do not require a local checkout.
    targets = [ref.lower() for ref in refs]
    local = []
    for i, target in enumerate(targets):
        if re.fullmatch('[0-9a-f]{40}', target):
            continue
        if target.startswith(('pr:', 'merge:')):
            number = target.partition(':')[2]
            if not re.fullmatch('[1-9][0-9]{0,9}', number) or int(number) > 2147483647:
                raise CopsError('--checks expects pr:N or merge:N with a positive PR number')
            continue
        local.append(i)
    if not local:
        return targets
    if any(not refs[i] or re.search(r'[\r\n:]|\.\.', refs[i]) for i in local):
        raise CopsError('--checks expects one commit per revision')
    # Batch mode returns one line per input, even for missing objects. Peel
    # annotated tags and require a commit before putting any ID in GraphQL.
    names = ''.join(refs[i] + '^{commit}\n' for i in local)
    result = run(['git', '-c', 'core.warnAmbiguousRefs=true', 'cat-file',
                  '--batch-check=%(objectname) %(objecttype)'], input_bytes=names.encode('utf-8', 'surrogateescape'))
    rows = result.stdout.splitlines()
    if result.stderr or len(rows) != len(local):
        raise CopsError('could not resolve local revisions unambiguously, use full commit IDs')
    for i, row in zip(local, rows):
        if not re.fullmatch('[0-9a-f]{40} commit', row):
            raise CopsError(f'{refs[i]}: expected a local commit or full commit ID')
        targets[i] = row.split()[0]
    return targets


def check_field(ref):
    # Only validated object IDs and decimal PR numbers reach the query.
    kind, _, number = ref.partition(':')
    if not number:
        return f'object(oid:"{ref}") {{ ...Checks }}'
    fields = ('merged mergeCommit { ...Checks }' if kind == 'merge' else
              'headRefOid commits(last:1) { nodes { commit { ...Checks } } }')
    return f'pullRequest(number:{number}) {{ {fields} }}'


def check_target(ref, node):
    if ':' not in ref:
        return ref, node
    if ref.startswith('merge:'):
        if not node.get('merged'):
            raise CopsError(f'{ref}: expected a merged pull request')
        commit = node.get('mergeCommit') or {}
        sha = commit.get('oid')
    else:
        rows = (node.get('commits') or {}).get('nodes') or []
        commit = (rows[0] or {}).get('commit') if rows else None
        sha = node.get('headRefOid')
    if not commit or not re.fullmatch('[0-9a-f]{40}', sha or '') or commit.get('oid') != sha:
        raise CopsError(f'{ref}: commit missing or changed, retry the query')
    return sha, commit


def run_checks(args):
    if any(value is not None for value in (args.branch, args.workflow, args.commit)):
        raise CopsError('--checks cannot be combined with latest-run filters')
    if args.limit * len(args.checks) > 100:
        raise CopsError('at most 100 suites per query, lower -n or request fewer commits')
    refs = check_refs(args.checks)
    batch = len(refs) > 1
    keys = [f'c{i}' for i in range(len(refs))] if batch else ['object']
    fields = ' '.join(f'{key}:{check_field(ref)}' for key, ref in zip(keys, refs))
    repo = graphql_repository(args, CHECKS_QUERY % fields, '-F', f'limit={args.limit}')
    shas, commits = [], []
    for key, ref in zip(keys, refs):
        sha, commit = check_target(ref, repo.get(key) or {})
        shas.append(sha)
        commits.append(commit)
    results, lines = [], []
    for sha, commit in zip(shas, commits):
        result, rows = commit_checks(sha, commit, batch)
        results.append(result)
        if batch:
            prefix = sha[:8] if all(s == sha or s[:8] != sha[:8] for s in shas) else sha
            lines.append(prefix if rows else prefix + ' no runs')
        lines.extend(rows)
    lines = check_lines(lines, args.brief)
    if not batch:
        emit(args, results[0], lines, raw=commits[0])
    else:
        emit(args, {'commits': results}, lines, raw={'commits': commits})
    return 0


def commit_checks(sha, commit, batch):
    if commit.get('oid') != sha or not commit.get('checkSuites'):
        raise CopsError(f'{sha}: commit not found or inaccessible')
    suites = commit['checkSuites']
    more = suites['totalCount'] - len(suites['nodes'])
    rows, lines = [], []
    for suite in reversed(suites['nodes']):
        run = suite['workflowRun']
        if not run:
            continue
        counts = {key: suite[key]['totalCount'] for key in ('passed', 'neutral', 'failed')}
        total = suite['all']['totalCount']
        counts['pending'] = total - suite['completed']['totalCount']
        counts['unknown'] = total - sum(counts.values())
        if min(counts.values()) < 0:
            raise CopsError('inconsistent job counts, retry the query')
        failures = suite['failed']['nodes']
        branch = suite['branch']
        ref = branch['prefix'] + branch['name'] if branch else None
        row = dict(run, ref=ref, status=suite['status'],
                   conclusion=suite['conclusion'], job_totals=counts, jobs_total=total, failures=failures)
        row['workflowName'] = (row.pop('workflow') or {}).get('name')
        rows.append(row)
        state = row['conclusion'] or row['status']
        summary = ' '.join(f'{k}={v}' for k, v in counts.items() if v) or 'jobs=0'
        run_id = str(row['databaseId'])
        if not batch or row['runAttempt'] != 1:
            run_id += f".{row['runAttempt']}"
        if batch and ref:
            ref = ref.removeprefix('refs/')
        lines.append((run_id, state, summary, row['event'], ref or '-', row['workflowName']))
        lines.extend('  ' + job['conclusion'] + '\t' + tsv_cell(job['name']) for job in failures)
        if counts['failed'] > len(failures):
            lines.append(f"  +{counts['failed'] - len(failures)}")
    if more:
        lines.append(f'+{more} suites')
    return {'sha': sha, 'rows': rows, 'suites_more': more}, lines


def check_lines(lines, brief):
    # Only run rows are tuples. Leave SHA headings, failure names and page counts in place.
    runs = [line for line in lines if isinstance(line, tuple)] if brief else []
    shared = {}
    if len(runs) > 1:
        for i, label in enumerate(('state', '', 'event', 'ref', 'workflow'), 1):
            if all(row[i] == runs[0][i] for row in runs):
                shared[i] = (label + '=' if label else '') + tsv_cell(runs[0][i])
    output = ['all runs\t' + '\t'.join(shared.values())] if shared else []
    for line in lines:
        if isinstance(line, tuple):
            line = '\t'.join(tsv_cell(value) for i, value in enumerate(line) if i not in shared)
        output.append(line)
    return output


def run_list(args):
    if args.checks is not None:
        return run_checks(args)
    if args.brief:
        raise CopsError('--brief requires --checks')
    command = ['run', 'list', '--limit', str(args.limit)]
    for field in ('workflow', 'branch', 'commit'):
        if getattr(args, field):
            command += ['--' + field, getattr(args, field)]
    fields = ['databaseId', 'status', 'conclusion']
    return emit_rows(args, gh_json(args, command, fields), fields)


def run_jobs(args):
    raw = gh_json(args, ['run', 'view', str(args.run_id)], ['jobs'])
    return emit_rows(args, raw['jobs'], ['name', 'status', 'conclusion'])


def select_run(args, repo):
    filters = []
    for field in ('workflow', 'branch', 'commit'):
        value = getattr(args, field)
        if value:
            filters.extend(['--' + field, value])
    if args.run_id is not None:
        if filters:
            raise CopsError('choose a run ID or latest-run filters')
        return args.run_id
    rows = json.loads(run(['gh', 'run', 'list', *repo, '--all', '--limit', '1', '--json', 'databaseId',
                           *filters], timeout=args.timeout).stdout)
    return rows[0]['databaseId'] if rows else None


RUN_PRIORITY = {'in_progress': 1, 'queued': 2, 'pending': 2, 'waiting': 2, 'requested': 2,
                'success': 3, 'skipped': 3, 'neutral': 3}


def summarize_run(raw, limit, brief=False):
    # Keep GitHub order within each priority. Only visible jobs need step details.
    buckets = [[], [], [], []]
    totals = Counter()
    visible = 0
    for job in raw['jobs']:
        state = job.get('conclusion') or job['status']
        totals[state] += 1
        rank = RUN_PRIORITY.get(state, 0)
        if brief and rank > 1:
            continue
        visible += 1
        if len(buckets[rank]) < limit:
            buckets[rank].append((job, state))
    jobs = []
    for job, state in (pair for bucket in buckets for pair in bucket):
        if len(jobs) == limit:
            break
        interesting = [s for s in job.get('steps', []) if s.get('status') == 'in_progress' or
                       s.get('conclusion') not in ('', None, 'success', 'skipped', 'neutral')]
        row = dict(id=job['databaseId'], name=job['name'], state=state)
        if not brief:
            row['url'] = job.get('url')
        row['steps'] = [{'name': s['name'], 'state': s.get('conclusion') or s['status']} for s in interesting]
        jobs.append(row)
    if brief:
        result = {key: raw[key] for key in ('databaseId', 'attempt', 'status', 'conclusion')}
        return dict(result, jobs=jobs, jobs_more=visible - len(jobs), job_totals=dict(totals))
    return {**raw, 'jobs': jobs, 'jobs_total': visible, 'job_totals': dict(totals)}


def run_lines(result, run_id, previous, brief):
    state = result['conclusion'] or result['status']
    if brief:
        totals = ' '.join(f'{tsv_cell(s)}={n}' for s, n in result['job_totals'].items())
        lines = [f"{run_id}.{result['attempt']}\t{tsv_cell(state)}" + ('\t' + totals if totals else '')]
        old = {}
        if previous and previous['attempt'] == result['attempt']:
            old = {job['id']: job for job in previous['jobs']}
        for job in result['jobs']:
            if old.get(job['id']) == job:
                continue
            cells = [job['state'], job['id'], job['name']]
            cells.extend(f"{s['name']} ({s['state']})" for s in job['steps'])
            lines.append('\t'.join(map(tsv_cell, cells)))
        if result['jobs_more']:
            lines.append(f"+{result['jobs_more']}")
        return lines
    lines = [f"Run {run_id} attempt {result['attempt']}  {result['workflowName']}  {state}",
             f"{result['headBranch']}  {result['headSha']}  {result['url']}",
             'Jobs ' + json.dumps(result['job_totals'])]
    for job in result['jobs']:
        steps = ', '.join(f"{s['name']} ({s['state']})" for s in job['steps'])
        lines.append(f"  {job['state']}  {job['name']}" + (f' — {steps}' if steps else ''))
    if result['jobs_total'] > len(result['jobs']):
        lines.append(f"Showing {len(result['jobs'])} of {result['jobs_total']} jobs")
    return lines


def actions_run(args):
    from cops import CAPTURED_VIEW
    if args.repo is not None and '/' not in args.repo:
        if args.run_id is not None or not re.fullmatch('[0-9]+', args.repo) or int(args.repo) < 1:
            raise CopsError('expected [OWNER/REPO] [positive run ID]')
        args.run_id, args.repo = int(args.repo), None
    repo = ['--repo', args.repo] if args.repo is not None else []
    deadline = time.monotonic() + args.timeout
    result = raw = previous = run_id = None
    pending = getattr(CAPTURED_VIEW, 'watch_resume', None)
    if pending:
        deadline, previous = pending
        result = previous
    try:
        if pending and CAPTURED_VIEW.args[2] == 'view':
            # The native reader already selected this run. Re-selecting the
            # latest result could switch to a new run between polls.
            run_id = int(CAPTURED_VIEW.args[3])
        else:
            run_id = select_run(args, repo)
            pending = None
        if run_id is None:
            emit(args, {'repository': args.repo, 'read_event': 'no_match'}, ['No matching Actions run'])
            return 1
        while pending or (remaining := deadline - time.monotonic()) > 0:
            raw = json.loads(run(['gh', 'run', 'view', str(run_id), *repo, '--json', RUN_FIELDS],
                                 timeout=args.timeout if pending else min(args.timeout, remaining)).stdout)
            pending = None
            repository = args.repo
            if repository is None:
                prefix = (raw.get('url') or '').rpartition('/actions/runs/')[0]
                parts = prefix.rsplit('/', 2)
                if len(parts) == 3 and parts[1] and parts[2]:
                    repository = '/'.join(parts[1:])
            result = {**summarize_run(raw, args.limit, args.brief), 'repository': repository}
            if result != previous:
                lines = [] if getattr(args, 'json', False) else run_lines(result, run_id, previous, args.brief)
                event = 'change' if previous is not None else 'snapshot'
                emit(args, {**result, 'read_event': event}, lines, raw=raw)
                previous = result
            if not args.watch:
                return 0
            if raw['status'] == 'completed':
                return 0 if raw['conclusion'] == 'success' else 3
            time.sleep(min(args.interval, max(0, deadline - time.monotonic())))
    except subprocess.TimeoutExpired:
        if not args.watch:
            raise
    event = {**(result or {'repository': args.repo, 'databaseId': run_id}), 'read_event': 'timeout'}
    emit(args, event, [f'Actions read timed out after {args.timeout:g}s'], raw=raw)
    return 124
