"""Read-only process, service, filesystem, and pull-request summaries."""
from collections import deque
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys

from cops import CopsError, bounded, emit, process_status, run


def search_scope_options(parser):
    parser.add_argument('-g', '--glob', action='append', default=[], help='include or exclude matching paths, repeatable')
    parser.add_argument('--hidden', action='store_true', help='search hidden files and directories')


def search_scope_args(args):
    result = ['--hidden'] if getattr(args, 'hidden', False) else []
    for glob in getattr(args, 'glob', ()):
        result.extend(['--glob', glob])
    return result


def path_preview(args, paths, counted):
    if getattr(args, 'json', False):
        return []
    if counted:
        from cops_brief import path_lines
        return path_lines(paths)
    return [p if p.isprintable() and not p.startswith('"') else json.dumps(p, ensure_ascii=False)
            for p in paths]


def file_search(args):
    from cops import emit_search, stderr_file
    counted = args.count or args.skip is not None or not args.limit
    if args.skip is not None and args.skip < 0:
        raise CopsError('skip must be nonnegative')
    if args.pattern is None and not (args.glob or args.hidden or counted):
        raise CopsError('expected a path regex, -g GLOB or --hidden')
    listing = ['rg', '--files', '--null']
    if counted:
        listing.append('--sort=path')
    elif len(args.paths) <= 1 and 'RIPGREP_CONFIG_PATH' not in os.environ:
        # Avoid a whole worker pool for a likely leaf directory. Still let
        # ripgrep determine discovery, ignores and traversal errors.
        import stat
        try:
            info = os.stat(args.paths[0] if args.paths else '.')
            if stat.S_ISDIR(info.st_mode) and info.st_nlink == 2:
                listing.append('-j1')
        except OSError:
            pass
    listing += [*search_scope_args(args), '--', *args.paths]
    # A leading byte order mark belongs to the first filename.
    matcher = ['rg', '--no-config', '--encoding=none', '--null-data', '--no-heading', '--no-filename',
               '--no-line-number', '--color', 'never']
    if not counted:
        matcher += ['--max-count', str(args.limit)]
    matcher += ['-e', args.pattern or '']
    if args.ignore_case:
        matcher.append('-i')
    with stderr_file() as errors:
        with subprocess.Popen(listing, stdout=subprocess.PIPE, stderr=errors) as walker:
            stop_early = True
            try:
                found = subprocess.run([*matcher, '-'], stdin=walker.stdout, capture_output=True, timeout=30)
                stop_early = found.returncode not in (0, 1) or (not counted and found.stdout.count(b'\0') >= args.limit)
            finally:
                walker.stdout.close()
                if stop_early and walker.poll() is None:
                    walker.terminate()
            code = walker.wait()
        errors.seek(0)
        diagnostic = errors.read(1200).decode(errors='replace').strip()
    if found.returncode not in (0, 1):
        raise CopsError(found.stderr.decode(errors='replace').strip()[:1200])
    parts = found.stdout.split(b'\0')
    paths = [os.fsdecode(p) for p in parts if p]
    interrupted = stop_early and -code in (signal.SIGTERM, getattr(signal, 'SIGPIPE', None))
    error = diagnostic or (f'rg --files exited {code}' if code not in (0, 1) and not interrupted else '')
    if counted:
        start = args.skip or 0
        page = paths[start:start + args.limit]
        lines = path_preview(args, page, counted)
        return emit_search(args, 'paths', page, lines, sources=[*args.paths, *paths],
                           error=error, total=len(paths), full=paths)
    lines = path_preview(args, paths, counted)
    return emit_search(args, 'paths', paths, lines, sources=[*args.paths, *paths], error=error)


def remote_tip(args):
    ref = 'refs/heads/' + args.branch
    run(['git', 'check-ref-format', ref])
    r = run(['git', 'ls-remote', '--exit-code', '--refs', '--heads', '--', args.remote, ref], check=False)
    if r.returncode not in (0, 2):
        raise CopsError(r.stderr.strip()[:1200] or f'git ls-remote exited {r.returncode}')
    sha = next((row.partition('\t')[0] for row in r.stdout.splitlines() if row.partition('\t')[2] == ref), None)
    if sha or getattr(args, 'json', False) or getattr(args, 'save', None):
        emit(args, {'sha': sha}, [sha] if sha else [])
    return 0 if sha else 1


def repo_contains(args):
    r = run(['git', 'merge-base', '--is-ancestor', '--', args.ancestor, args.tip], check=False)
    if r.returncode not in (0, 1):
        raise CopsError(r.stderr.strip()[:1200] or f'git merge-base exited {r.returncode}')
    if getattr(args, 'json', False) or getattr(args, 'save', None):
        emit(args, {'contains': r.returncode == 0}, [])
    return r.returncode


def service_timers(args):
    cmd = ['systemctl', '--system' if args.system else '--user', 'list-timers', '--no-pager']
    if args.all:
        cmd.append('--all')
    if getattr(args, 'json', False):
        raw = json.loads(run([*cmd, '--output=json', '--', *args.patterns]).stdout)
        emit(args, {'timers': raw}, [])
    else:
        lines = [' '.join(line.split()) for line in
                 run([*cmd, '--no-legend', '--', *args.patterns]).stdout.splitlines() if line.strip()]
        emit(args, {'rows': lines}, lines)
    return 0


def process_usage(args):
    row = run(['ps', '-p', str(args.pid), '-o', 'etime=,pcpu=,rss='], check=False, timeout=args.timeout)
    if row.returncode == 1 and not row.stdout.strip() and not row.stderr.strip():
        emit(args, {'pid': args.pid, 'alive': False}, [])
        return 1
    if row.returncode:
        raise CopsError(row.stderr.strip()[:1200] or f'ps exited {row.returncode}')
    elapsed, cpu, rss = row.stdout.split()
    emit(args, {'pid': args.pid, 'alive': True, 'elapsed': elapsed, 'cpu_percent': float(cpu), 'rss_kib': int(rss)},
         [f'{elapsed}\t{cpu}\t{rss}'])
    return 0


def service_state(args):
    scope = '--system' if args.system else '--user'
    fields = ('Id', 'ActiveState', 'SubState', 'ExecMainStatus')
    if args.usage:
        fields += ('MainPID', 'MemoryCurrent', 'CPUUsageNSec', 'TasksCurrent')
    result = run(['systemctl', scope, 'show', '--property=LoadState,' + ','.join(fields), '--', *args.units],
                 check=False, timeout=args.timeout)
    if result.returncode not in (0, 4):
        raise CopsError(result.stderr.strip()[:1200] or f'systemctl exited {result.returncode}')
    rows, lines = [], []
    for block in result.stdout.strip().split('\n\n'):
        props = dict(line.split('=', 1) for line in block.splitlines() if '=' in line)
        if props.get('Id'):
            rows.append(props)
            line = '\t'.join(props.get(key, '') for key in fields)
            lines.append(line + ('\tnot-found' if props.get('LoadState') == 'not-found' else ''))
    missing = not rows or any(row.get('LoadState') == 'not-found' for row in rows)
    emit(args, {'units': rows}, lines)
    return 1 if missing or result.returncode == 4 else 0


def service_log(args):
    cmd = ['journalctl', '--system' if args.system else '--user', '--no-pager', '--output=cat',
           '--unit', args.unit, '--lines', str(args.lines)]
    if args.since:
        cmd.extend(['--since', args.since])
    result = run(cmd, timeout=args.timeout)
    # Keep embedded message newlines in the rendered journal.
    output = result.stdout.removesuffix('\n')
    lines = [output] if output else []
    if result.stderr.strip():
        lines.append(result.stderr.strip())
    emit(args, {'unit': args.unit, 'text': output, 'warning': result.stderr.strip()}, lines)
    return 0


def proc_details(pid):
    result, errors = {}, {}
    for name in ['io', 'cgroup']:
        try:
            result[name] = (Path('/proc') / str(pid) / name).read_text()[:8192]
        except OSError as exc:
            errors[name] = str(exc)
    unified = next((line[3:] for line in result.get('cgroup', '').splitlines() if line.startswith('0::')), None)
    if unified is not None:
        root = Path('/sys/fs/cgroup') / unified.lstrip('/')
        metrics = {}
        for name in ['memory.current', 'memory.max', 'cpu.stat', 'pids.current', 'pids.max', 'io.stat']:
            try:
                metrics[name] = (root / name).read_text()[:8192].strip()
            except OSError as exc:
                errors[name] = str(exc)
        result['cgroup_path'], result['cgroup_metrics'] = unified, metrics
    if errors:
        result['unavailable'] = errors
    return result


def parse_processes(text):
    records = {}
    for line in text.splitlines():
        fields = line.split(None, 6)
        if len(fields) < 6:
            continue
        pid, ppid, state, elapsed, cpu, rss = fields[:6]
        records[int(pid)] = {'pid': int(pid), 'ppid': int(ppid), 'state': state, 'alive': not state.startswith(('Z', 'X')),
                             'elapsed': elapsed, 'cpu_percent_avg': float(cpu), 'rss_kib': int(rss),
                             'command': fields[6] if len(fields) == 7 else ''}
    return records


def process_inspect(args):
    # Check the requested PID separately so ps argument/query errors remain failures.
    health = process_status(args.pid, timeout=args.timeout)
    if not health['alive']:
        emit(args, {'process': health, 'descendants': [], 'descendants_total': 0}, [f'PID {args.pid}: not alive'])
        return 1
    table = parse_processes(run(['ps', '-e', '-o', 'pid=,ppid=,stat=,etime=,pcpu=,rss=,args='], timeout=args.timeout).stdout)
    root = table.get(args.pid, health)
    children = {}
    for row in table.values():
        children.setdefault(row['ppid'], []).append(row['pid'])
    descendants, pending, seen = [], deque(children.get(args.pid, [])), {args.pid}
    while pending:
        pid = pending.popleft()
        if pid in seen:
            continue
        seen.add(pid)
        descendants.append(table[pid]); pending.extend(children.get(pid, []))
    ancestors, parent = [], root.get('ppid')
    while parent in table and parent not in seen and len(ancestors) < 10:
        seen.add(parent); ancestors.append(table[parent]); parent = table[parent]['ppid']
    raw = {'process': root, 'ancestors': ancestors, 'descendants': descendants,
           'descendants_total': len(descendants), 'details': proc_details(args.pid)}
    def short(row):
        return {**row, 'command': row.get('command', '')[:400]}
    result = {**raw, 'process': short(root), 'ancestors': [short(r) for r in ancestors],
              'descendants': [short(r) for r in descendants[:args.limit]], 'details': bounded(raw['details'], 3000)}
    lines = [f"PID {args.pid}: {json.dumps(result['process'])}", f'Descendants: {len(descendants)}']
    lines += [f"  {r['pid']} {r['state']} {r['rss_kib']} KiB {r['command']}" for r in result['descendants']]
    lines.append('IO/cgroup: ' + json.dumps(result['details']))
    emit(args, result, lines, raw=raw)
    return 0


PROPERTIES = ['Id', 'Description', 'LoadState', 'ActiveState', 'SubState', 'MainPID', 'ExecMainCode', 'ExecMainStatus',
              'Result', 'ControlGroup', 'MemoryCurrent', 'CPUUsageNSec', 'TasksCurrent', 'NRestarts', 'UnitFileState',
              'ActiveEnterTimestamp', 'InactiveEnterTimestamp', 'FragmentPath']


def service_inspect(args):
    from datetime import datetime, timezone
    if not args.unit or args.unit.startswith('-'):
        raise CopsError('provide a service/unit name without a leading dash')
    scope = [] if args.system else ['--user']
    shown = run(['systemctl', *scope, 'show', '--property=' + ','.join(PROPERTIES), '--', args.unit],
                check=False, timeout=args.timeout)
    properties = dict(line.split('=', 1) for line in shown.stdout.splitlines() if '=' in line)
    errors = {}
    if shown.returncode and properties.get('LoadState') != 'not-found':
        errors['systemctl'] = shown.stderr.strip()[:1200] or f'exit {shown.returncode}'
    logs = run(['journalctl', *scope, '--unit', args.unit, '--no-pager', '--output=json',
                '--lines', str(args.lines), '--since', args.since], check=False, timeout=args.timeout)
    if logs.returncode:
        errors['journalctl'] = logs.stderr.strip()[:1200] or f'exit {logs.returncode}'
    warnings = {'journalctl': logs.stderr.strip()[:1200]} if logs.stderr.strip() and not logs.returncode else {}
    journal = []
    for line in logs.stdout.splitlines():
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except ValueError:
            errors['journal_format'] = 'journalctl returned a non-JSON record'
            continue
        message = item.get('MESSAGE', '')
        if isinstance(message, list) and all(isinstance(x, int) and 0 <= x <= 255 for x in message):
            message = bytes(message).decode('utf-8', 'replace')
        stamp = item.get('__REALTIME_TIMESTAMP')
        journal.append({'timestamp': datetime.fromtimestamp(int(stamp) / 1e6, timezone.utc).isoformat() if stamp else None,
                        'pid': item.get('_PID'), 'priority': item.get('PRIORITY'), 'message': str(message)})
    raw = {'unit': args.unit, 'scope': 'system' if args.system else 'user', 'properties': properties,
           'journal': journal, 'errors': errors, 'warnings': warnings, 'complete': not errors and not warnings}
    result = {**raw, 'journal': [{**r, 'message': r['message'][:args.chars],
                                'message_truncated': len(r['message']) > args.chars} for r in journal]}
    lines = [f"Service {args.unit} ({result['scope']}): " + json.dumps(properties)]
    if errors:
        lines.append('Partial inspection: ' + json.dumps(errors))
    if warnings:
        lines.append('Journal limitations: ' + json.dumps(warnings))
    lines += [f"{r['timestamp']} {r['message']}" for r in result['journal']]
    emit(args, result, lines, raw=raw)
    return 1 if properties.get('LoadState') == 'not-found' else (2 if errors else 0)


def du_command():
    """Prefer a user-supplied du, falling back to GNU gdu on macOS."""
    if sys.platform != 'darwin':
        return 'du'
    du = shutil.which('du')
    if du and os.path.realpath(du) != '/usr/bin/du':
        return du
    return shutil.which('gdu')


def scan_du(root, limit, timeout):
    """Drain both pipes within the operation budget. Retain only the largest
    children, in du order for ties, unless a full result was requested."""
    from cops import OP_DEADLINE
    import codecs
    import heapq
    import selectors
    import time

    deadline = OP_DEADLINE or time.monotonic() + timeout
    entries, allocated, total = [], None, 0
    du = du_command()
    if not du:
        raise CopsError('directory allocation requires GNU du. Install coreutils or use --filesystem for volume usage')
    cmd = [du, '-a', '-x', '-B1', '--max-depth=1', '--null', '--', root]
    root_bytes = os.fsencode(root)

    def retain(records):
        nonlocal allocated, total
        for record in records:
            size, sep, name = record.partition(b'\t')
            if not sep or not size.isdigit():
                continue
            n = int(size)
            if name == root_bytes:
                if allocated is None:
                    allocated = n
                continue
            total += 1
            if limit is None:
                entries.append((n, -total, name))
            elif len(entries) < limit:
                heapq.heappush(entries, (n, -total, name))
            elif n > entries[0][0]:
                heapq.heapreplace(entries, (n, -total, name))

    pending, error = b'', ''
    decoder = codecs.getincrementaldecoder('utf-8')('replace')
    truncated = timed_out = False
    with selectors.PollSelector() as pipes, subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env={**os.environ, 'LC_ALL': 'C'}) as proc:
        try:
            pipes.register(proc.stdout, selectors.EVENT_READ)
            pipes.register(proc.stderr, selectors.EVENT_READ)
            while pipes.get_map():
                left = deadline - time.monotonic()
                if left <= 0:
                    raise subprocess.TimeoutExpired(cmd, timeout)
                for key, _ in pipes.select(min(left, 3600)):
                    data = os.read(key.fd, 65536)
                    if not data:
                        pipes.unregister(key.fd)
                    if key.fileobj is proc.stderr:
                        if not truncated:
                            text = (error + decoder.decode(data, final=not data)).lstrip()
                            error, truncated = text[:1200], bool(text[1200:].strip())
                        continue
                    if data:
                        records = (pending + data).split(b'\0')
                        pending = records.pop()
                        retain(records)
            code = proc.wait(timeout=deadline - time.monotonic())
            # An interrupted record, even after stdout closes, must never count.
            if pending:
                retain((pending,))
        except subprocess.TimeoutExpired:
            timed_out, code, error = True, 124, 'directory scan timed out; entries are partial'
        finally:
            if proc.poll() is None:
                proc.kill()
    entries.sort(reverse=True)
    children = [{'path': os.fsdecode(name), 'allocated_bytes': n} for n, _, name in entries]
    return allocated, total, children, code, timed_out, error if truncated else error.rstrip()


def disk_inspect(args):
    path = Path(args.path).expanduser().resolve(strict=True)
    usage = shutil.disk_usage(path)
    fs = {'total_bytes': usage.total, 'used_bytes': usage.used, 'free_bytes': usage.free}
    if args.filesystem:
        result = {'path': str(path), 'filesystem': fs}
        if path.is_file():
            result['file'] = str(path)
        emit(args, result, [f'{usage.free} free {usage.used} used {usage.total} total bytes'])
        return 0
    if os.name == 'nt':
        raise CopsError('directory allocation requires GNU du on POSIX; use --filesystem for volume usage')
    full = getattr(args, 'save', None) or getattr(args, '_full_output', False)
    allocated, total, children, code, timed_out, error = scan_du(str(path), None if full else args.limit, args.timeout)
    raw = {'path': str(path), 'filesystem': fs,
           'allocated_bytes': allocated, 'entries': children, 'entries_total': total,
           'complete': code == 0, 'timed_out': timed_out, 'error': error or None}
    result = {**raw, 'entries': children[:args.limit]}
    if path.is_file():
        result['file'] = str(path)
    lines = [f"Filesystem {path}: {json.dumps(result['filesystem'])}", f"Allocated bytes: {result['allocated_bytes']}"]
    if result['error']:
        lines.append('Partial inspection: ' + result['error'])
    lines += [f"  {e['allocated_bytes']} {json.dumps(e['path'])}" for e in result['entries']]
    emit(args, result, lines, raw=raw)
    return 124 if timed_out else (2 if code else 0)


PR_FIELDS = ['number', 'title', 'url', 'state', 'isDraft', 'headRefOid', 'headRefName', 'baseRefName', 'mergeable',
             'mergeStateStatus', 'reviewDecision', 'author', 'updatedAt', 'additions', 'deletions', 'changedFiles',
             'statusCheckRollup', 'reviews', 'files']
PR_STATUS = ['number', 'url', 'state', 'isDraft', 'headRefOid', 'mergeStateStatus', 'reviewDecision']


def check_state(item):
    state = (item.get('conclusion') or item.get('state') or item.get('status') or 'UNKNOWN').upper()
    if state == 'SUCCESS':
        return 'passed'
    if state in ['NEUTRAL', 'SKIPPED']:
        return 'neutral'
    if state in ['FAILURE', 'ERROR', 'TIMED_OUT', 'CANCELLED', 'ACTION_REQUIRED', 'STARTUP_FAILURE']:
        return 'failed'
    if state in ['PENDING', 'EXPECTED', 'QUEUED', 'IN_PROGRESS', 'WAITING', 'REQUESTED']:
        return 'pending'
    return 'unknown'


PR_BATCH = """query($owner:String!, $repo:String!) {
  repository(owner:$owner, name:$repo) { %s }
}
fragment Brief on PullRequest {
  number url state isDraft headRefOid mergeStateStatus reviewDecision
  commits(last:1) { nodes { commit {
    oid statusCheckRollup { contexts(first:100) {
      totalCount nodes {
        ... on CheckRun { name status conclusion detailsUrl }
        ... on StatusContext { context state targetUrl }
      }
    } }
  } } }
}"""


def pr_batch(args):
    from cops_github import graphql_repository
    if not args.brief or len(args.number) > 20:
        raise CopsError('use --brief for up to 20 pull requests')
    fields = ' '.join(f'p{i}:pullRequest(number:{n}) {{ ...Brief }}' for i, n in enumerate(args.number))
    repo = graphql_repository(args, PR_BATCH % fields)
    pulls = []
    for i, n in enumerate(args.number):
        pr = repo.get(f'p{i}')
        if not pr or pr['number'] != n:
            raise CopsError(f'pull request #{n} not found or inaccessible')
        nodes = pr['commits']['nodes']
        if not nodes or nodes[0]['commit']['oid'] != pr['headRefOid']:
            raise CopsError(f'could not verify the head of #{n}')
        rollup = nodes[0]['commit']['statusCheckRollup']
        contexts = rollup['contexts'] if rollup is not None else None
        if contexts is not None and len(contexts['nodes']) != contexts['totalCount']:
            raise CopsError(f'incomplete checks for #{n}, inspect it separately')
        # gh pr view uses empty strings for pending conclusions and unset decisions.
        checks = contexts['nodes'] if contexts is not None else []
        for check in checks:
            if 'conclusion' in check and check['conclusion'] is None:
                check['conclusion'] = ''
        status = {key: pr[key] for key in PR_STATUS}
        status.update(reviewDecision=pr['reviewDecision'] or '', statusCheckRollup=checks)
        pulls.append(status)
    return pulls


def pr_inspect(args):
    # With two or more numbers argparse fills the optional repository first.
    if args.repo and args.repo.isdecimal() and int(args.repo) > 0:
        args.number.insert(0, int(args.repo))
        args.repo = None
    if len(args.number) > 1:
        pulls = pr_batch(args)
        results, rows = zip(*(pr_summary(args, pr) for pr in pulls))
        emit(args, {'pulls': results}, [line for group in rows for line in group], raw={'pulls': pulls})
        return 0
    command = ['gh', 'pr', 'view', str(args.number[0])]
    if args.repo is not None:
        owner, sep, repo = args.repo.partition('/')
        if not sep or not owner or not repo or '/' in repo:
            raise CopsError('repository must be OWNER/REPO')
        command.extend(['--repo', args.repo])
    fields = [*PR_STATUS, 'statusCheckRollup'] if args.brief else PR_FIELDS
    raw = json.loads(run([*command, '--json', ','.join(fields)], timeout=args.timeout).stdout)
    result, lines = pr_summary(args, raw)
    emit(args, result, lines, raw=raw)
    return 0


def pr_summary(args, raw):
    repository = args.repo
    if repository is None:
        repository = '/'.join(raw['url'].rstrip('/').split('/')[-4:-2])
    checks = []
    totals = dict.fromkeys(['passed', 'neutral', 'failed', 'pending', 'unknown'], 0)
    for item in raw.get('statusCheckRollup') or []:
        state = check_state(item); totals[state] += 1
        checks.append({'name': item.get('name') or item.get('context'), 'state': state,
                       'status': item.get('status') or item.get('state'), 'conclusion': item.get('conclusion'),
                       'url': item.get('detailsUrl') or item.get('targetUrl')})
    if args.brief:
        from cops_github import tsv_cell
        issues = [c for state in ('failed', 'unknown', 'pending') for c in checks if c['state'] == state]
        more = max(0, len(issues) - args.limit)
        result = {k: raw.get(k) for k in PR_STATUS}
        result.update(repository=repository, checks=issues[:args.limit], checks_more=more,
                      checks_total=len(checks), check_totals=totals)
        summary = ' '.join(f'{k}={v}' for k, v in totals.items() if v) or 'checks=0'
        draft = ' DRAFT' if raw.get('isDraft') else ''
        lines = [f"#{raw['number']} {raw['state']}{draft} merge={raw.get('mergeStateStatus') or 'UNKNOWN'} "
                 f"review={raw.get('reviewDecision') or '-'} {summary} {raw['headRefOid']}"]
        lines.extend(c['state'] + '\t' + tsv_cell(c['name']) for c in result['checks'])
        if more and args.limit:
            lines.append(f'+{more}')
        return result, lines
    reviews = [{'author': (r.get('author') or {}).get('login'), 'state': r.get('state'),
                'submitted_at': r.get('submittedAt')} for r in raw.get('reviews') or []]
    result = {k: raw.get(k) for k in PR_FIELDS if k not in ['files', 'reviews', 'statusCheckRollup']}
    files = raw.get('files') or []
    result.update({'repository': repository, 'checks': checks[:args.limit], 'checks_total': len(checks), 'check_totals': totals,
                   'reviews': reviews[-args.limit:] if args.limit else [], 'reviews_total': len(reviews), 'files': files[:args.limit],
                   'files_fetched': len(files), 'files_incomplete': len(files) < (raw.get('changedFiles') or 0)})
    lines = [f"PR #{raw['number']} {raw['title']} — {raw['url']}",
             f"Head: {raw.get('headRefOid')} ({raw.get('headRefName')} -> {raw.get('baseRefName')})",
             f"State: {raw.get('state')}; merge: {raw.get('mergeStateStatus')}; review: {raw.get('reviewDecision')}",
             f"Checks: {json.dumps(totals)}; changes: +{raw.get('additions')} -{raw.get('deletions')} in {raw.get('changedFiles')} files"]
    lines += [f"  {c['state']} {c['name']}" for c in result['checks']]
    lines += [f"  {r['state']} {r['author']}" for r in result['reviews']]
    lines += [f"  +{f.get('additions')} -{f.get('deletions')} {f.get('path')}" for f in result['files']]
    if result['files_incomplete']:
        lines.append('GitHub returned an incomplete file list; totals remain available.')
    return result, lines
