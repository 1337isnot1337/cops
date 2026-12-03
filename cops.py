#!/usr/bin/env python3
"""Token-efficient shell operations for coding agents."""
import os
import sys

# The ordinary symbol read needs only the Python parser and a bounded text result.
if __name__ == '__main__':
    name = os.path.basename(os.environ.get('_COPS_NATIVE_ARGV0', sys.argv[0]))
    if name == '27' or (not name[:1].isdigit() and sys.argv[1:2] in (['symbol'], ['27'])):
        from cops_symbol import plain_symbol
        code = plain_symbol(sys.argv[1:] if name == '27' else sys.argv[2:])
        if code is not None:
            sys.exit(code)

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import shlex
import socket
import subprocess
import tempfile
import time

if __name__ == '__main__':
    sys.modules['cops'] = sys.modules[__name__]

REMOTE_CHANNEL = None
CAPTURED_ISSUE = None
OP_DEADLINE = None
HUMAN_OUTPUT_CHARS = 6000

MAX_JSON_BYTES = 32 * 1024 * 1024
SUCCESS = {'complete', 'completed', 'done', 'success', 'succeeded', 'finished'}
FAILED = {'error', 'failed', 'cancelled', 'canceled', 'aborted'}
JOB_FIELDS = ('job_id', 'status', 'state', 'stage', 'phase', 'progress', 'decision',
              'coverage.search_complete', 'message', 'error')
JOB_FILES = ('result.json', 'status.json', 'progress.json')


class CopsError(Exception):
    pass


def run(argv, *, check=True, timeout=30, cwd=None):
    env = {**os.environ, 'GIT_OPTIONAL_LOCKS': '0'} if argv[0] == 'git' else None
    if argv[0] in ['ps', 'du', 'systemctl', 'journalctl']:
        env = {**os.environ, 'LC_ALL': 'C'}
    if OP_DEADLINE is not None:
        timeout = min(timeout, OP_DEADLINE - time.monotonic())
        if timeout <= 0:
            raise subprocess.TimeoutExpired(argv, 0)
    global CAPTURED_ISSUE
    if CAPTURED_ISSUE is None:
        result = subprocess.run(argv, capture_output=True, timeout=timeout, env=env, cwd=cwd)
    else:
        result, CAPTURED_ISSUE = CAPTURED_ISSUE, None
        if result.args != argv:
            raise CopsError('captured issue response does not match command')
    # Preserve NUL-delimited Git paths, including CR and non-UTF-8 filesystem bytes.
    result.stdout = result.stdout.decode('utf-8', errors='surrogateescape')
    result.stderr = result.stderr.decode('utf-8', errors='replace')
    if check and result.returncode:
        raise CopsError(f'{shlex.join(argv[:3])}: {result.stderr.strip()[:1200] or "command failed"}')
    return result


def read_json(path, *, with_mtime=False):
    with path.open('rb') as f:
        data = f.read(MAX_JSON_BYTES + 1)
        stamp = os.fstat(f.fileno()).st_mtime if with_mtime else None
    if len(data) > MAX_JSON_BYTES:
        raise CopsError(f'{path}: exceeds the 32 MiB JSON input limit')
    value = json.loads(data)
    return (value, stamp) if with_mtime else value


def select(value, field):
    for key in field.split('.'):
        if isinstance(value, dict):
            value = value[key]
        elif isinstance(value, list) and key.isdecimal():
            value = value[int(key)]
        else:
            raise KeyError(field)
    return value


def bounded(value, limit=1600):
    text = json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    if len(text) <= limit:
        return value
    return {'truncated': True, 'preview': text[:limit], 'total_chars': len(text)}


def save_json(path, value):
    path = Path(path).expanduser().absolute()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f'.{path.name}.', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', errors='backslashreplace') as f:
            json.dump(value, f, ensure_ascii=False, indent=2, allow_nan=False)
            f.write('\n')
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return str(path)


def output_artifact(text, prefix='text-'):
    from cops_remote import private_dir
    directory = Path(os.environ.get('XDG_STATE_HOME', str(Path.home() / '.local/state'))) / 'cops/output'
    private_dir(directory)
    fd, name = tempfile.mkstemp(prefix=prefix, suffix='.txt', dir=directory)
    with os.fdopen(fd, 'w', encoding='utf-8', errors='backslashreplace') as f:
        f.write(text)
    return name


def emit(args, result, lines, *, raw=None, end='\n'):
    if REMOTE_CHANNEL is not None:
        REMOTE_CHANNEL(result, lines, raw)
        return
    if getattr(args, 'save', None):
        destination = Path(args.save).expanduser().resolve()
        sources = [result['file']] if 'file' in result else result.get('searched', [])
        remote = result.get('remote')
        same_machine = not remote or remote.get('hostname') == socket.gethostname()
        if same_machine and getattr(args, 'host', None) and args.command == 'job':
            validate_job_save(args)
        if same_machine and any(destination == Path(source).resolve() for source in sources):
            raise CopsError('--save must not overwrite an input file')
        result['saved_to'] = save_json(args.save, raw if raw is not None else result)
    if getattr(args, 'json', False):
        text = json.dumps(result, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
        print(text.encode('utf-8', 'backslashreplace').decode('utf-8'), flush=True)
    else:
        text = '\n'.join(lines)
        if 'saved_to' in result:
            text += f"\nSaved: {result['saved_to']}"
            end = '\n'
        text = text.encode('utf-8', 'backslashreplace').decode('utf-8')
        if len(text) + len(end) > HUMAN_OUTPUT_CHARS:
            end = '\n'
            path = output_artifact(text)
            footer = f'\n[Rendered output: {len(text)} characters; showing a bounded preview.]\nFull text: {path}'
            text = text[:max(0, HUMAN_OUTPUT_CHARS - len(footer) - 1)] + footer
        print(text, end=end, flush=True)


def emit_search(args, field, rows, lines, *, sources, error=''):
    if error and not rows:
        raise CopsError(error)
    if getattr(args, 'save', None):
        dest = Path(args.save).expanduser().resolve()
        if any(dest == Path(source).resolve() for source in sources):
            raise CopsError('--save must not overwrite an input file')
    result = {field: rows}
    if error:
        result.update(partial=True, diagnostic=error)
    if rows or getattr(args, 'json', False) or getattr(args, 'save', None):
        emit(args, result, lines)
    if error:
        raise CopsError(error)
    return 0 if rows else 1


def pytest_command(args):
    from cops_pytest import run
    return run(args.pytest_args, getattr(args, 'json', False))


def shell_frame(args):
    from cops_frame import GUIDE, POSITIONAL_GUIDE
    guide = POSITIONAL_GUIDE if args.format == 'p' else GUIDE
    emit(args, {'guide': guide}, [guide])


def self_check(args):
    directory = Path(__file__).resolve().parent
    if not (directory / 'tests').is_dir():
        raise CopsError(f'test suite not found: {directory / "tests"}')
    start, timed_out = time.monotonic(), False
    try:
        check = run([sys.executable, '-m', 'unittest', 'discover', '-s', str(directory / 'tests'), '-q'],
                    check=False, timeout=args.timeout, cwd=directory)
        stdout, stderr, code = check.stdout, check.stderr, check.returncode
    except subprocess.TimeoutExpired as exc:
        stdout, stderr = exc.output or '', exc.stderr or ''
        stdout = stdout.decode('utf-8', 'replace') if isinstance(stdout, bytes) else stdout
        stderr = stderr.decode('utf-8', 'replace') if isinstance(stderr, bytes) else stderr
        timed_out, code = True, 124
    log = 'stdout:\n' + stdout + '\nstderr:\n' + stderr
    path = output_artifact(log, prefix='qa-')
    counts = re.findall(r'(?m)^Ran (\d+) tests? in ', log)
    count = int(counts[-1]) if counts else None
    passed = code == 0 and count is not None and count > 0
    if code == 0 and not passed:
        code = 2
    failures = [s[:160] for s in re.findall(r'(?m)^(?:FAIL|ERROR): (.+)', log)[:5]]
    result = {'passed': passed, 'tests_run': count, 'exit_code': code, 'timed_out': timed_out,
              'elapsed_seconds': round(time.monotonic() - start, 3), 'failures': failures, 'log': path}
    status = 'PASS' if passed else ('TIMEOUT' if timed_out else 'FAIL')
    lines = [f"{status}: {count if count is not None else 'unknown'} tests ({result['elapsed_seconds']}s)",
             *failures, f'Full test log: {path}']
    emit(args, result, lines)
    return code


def process_status(pid, *, timeout=30):
    result = run(['ps', '-p', str(pid), '-o', 'pid=,stat=,etime=,pcpu=,rss='], check=False, timeout=timeout)
    if result.returncode == 1 and not result.stdout.strip() and not result.stderr.strip():
        return {'pid': pid, 'alive': False}
    if result.returncode:
        raise CopsError(f'ps: {result.stderr.strip()[:500]}')
    parts = result.stdout.split()
    if len(parts) != 5:
        raise CopsError('ps returned an unexpected process record')
    return {'pid': int(parts[0]), 'alive': not parts[1].startswith('Z'), 'state': parts[1],
            'elapsed': parts[2], 'cpu_percent_avg': float(parts[3]), 'rss_kib': int(parts[4])}


def job_summary(raw):
    summary = {}
    for field in JOB_FIELDS:
        try:
            summary[field] = select(raw, field)
        except (KeyError, IndexError):
            pass
    return summary


def job_snapshot(path, pid=None, *, process_timeout=30):
    path = Path(path).expanduser().absolute()
    if path.is_dir():
        path = next((path / f for f in JOB_FILES
                     if (path / f).is_file()), path / 'result.json')
    raw, stamp = read_json(path, with_mtime=True)
    if not isinstance(raw, dict):
        raise CopsError(f'{path}: expected a JSON object')
    summary = job_summary(raw)
    inferred_pid = raw.get('pid')
    if pid is None and isinstance(inferred_pid, int) and not isinstance(inferred_pid, bool) and inferred_pid > 0:
        pid = inferred_pid
    status = str(summary.get('status', summary.get('state', 'unknown'))).lower()
    result = {'file': str(path), 'observed_at': datetime.now(timezone.utc).isoformat(),
              'updated_at': datetime.fromtimestamp(stamp, timezone.utc).isoformat(),
              'age_seconds': round(max(0, time.time() - stamp), 1),
              'summary': {k: bounded(v, 1200 if k == 'error' else 400) for k, v in summary.items()}, 'terminal': status in SUCCESS | FAILED,
              'failed': status in FAILED, 'process': process_status(pid, timeout=process_timeout) if pid else None}
    return result, {'snapshot': result, 'result': raw}


def job_lines(result):
    s = result['summary']
    return [f"Job: {result['file']}",
            f"Updated: {result['updated_at']} ({result['age_seconds']}s ago)",
            'Summary: ' + json.dumps(s, ensure_ascii=False),
            'Process: ' + (json.dumps(result['process']) if result['process'] else 'not checked; pass --pid PID')]


def validate_job_save(args):
    source = Path(args.path).expanduser()
    if getattr(args, 'save', None) and source.is_dir():
        destination = Path(args.save).expanduser().resolve()
        if any(destination == (source / name).resolve() for name in JOB_FILES):
            raise CopsError('--save must not replace or create a job input file')


def job_status(args):
    validate_job_save(args)
    result, raw = job_snapshot(args.path, args.pid, process_timeout=getattr(args, 'timeout', 30))
    emit(args, result, job_lines(result), raw=raw)
    return 3 if result['failed'] else 0


def watch_timeout(args, result, raw):
    if result is None:
        result = {'file': str(Path(args.path).expanduser().absolute()), 'summary': {},
                  'terminal': False, 'failed': False, 'process': None}
        raw = {'snapshot': result, 'result': None}
    result['event'] = 'timeout'
    emit(args, result, [f'Timed out after {args.timeout:g}s; latest summary: {json.dumps(result["summary"])}'], raw=raw)
    return 124


def _native_job_resume():
    state = os.environ.pop('_COPS_NATIVE_JOB_RESUME', None)
    if not state:
        return None
    try:
        deadline, snapshot = json.loads(state)
        if (type(deadline) in (float, int) and 0 < deadline < float('inf') and
                isinstance(snapshot, dict) and set(snapshot) == {
                    'file', 'observed_at', 'updated_at', 'age_seconds', 'summary', 'terminal', 'failed', 'process'
                } and isinstance(snapshot['summary'], dict) and snapshot['process'] is None):
            return deadline, snapshot
    except (TypeError, ValueError):
        pass
    return None


def job_watch(args):
    validate_job_save(args)
    deadline, previous = time.monotonic() + args.timeout, None
    result, raw = None, None
    if not getattr(args, 'save', None) and (resume := _native_job_resume()):
        native_deadline, result = resume
        deadline = min(deadline, native_deadline)
        previous = json.dumps([result['summary'], None], sort_keys=True)
    while True:
        for attempt in range(2):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return watch_timeout(args, result, raw)
            try:
                result, raw = job_snapshot(args.path, args.pid, process_timeout=min(30, remaining))
                break
            except json.JSONDecodeError:
                if attempt:
                    raise
                # Tolerate one partial write without sleeping beyond the deadline.
                time.sleep(min(args.interval, 0.2, max(0, deadline - time.monotonic())))
            except subprocess.TimeoutExpired:
                return watch_timeout(args, result, raw)
        if time.monotonic() >= deadline:
            return watch_timeout(args, result, raw)
        process = result['process']
        signature = json.dumps([job_summary(raw['result']), process and (process['pid'], process['alive'])], sort_keys=True)
        changed = previous is not None and signature != previous
        if signature != previous:
            result['event'] = 'initial' if previous is None else 'change'
            emit(args, result, job_lines(result), raw=raw)
        if result['terminal']:
            return 3 if result['failed'] else 0
        if args.until == 'change' and changed:
            return 0
        previous = signature
        time.sleep(min(args.interval, max(0, deadline - time.monotonic())))


def json_get(args):
    path = Path(args.path).expanduser().absolute()
    source = read_json(path)
    selected, missing = {}, []
    for field in args.fields:
        try:
            selected[field] = select(source, field)
        except (KeyError, IndexError):
            missing.append(field)
    result = {'file': str(path), 'values': {k: bounded(v, args.chars) for k, v in selected.items()}, 'missing': missing}
    lines = [f'{k}: {json.dumps(v, ensure_ascii=False)}' for k, v in result['values'].items()]
    if missing:
        lines.append('Missing: ' + ', '.join(missing))
    emit(args, result, lines, raw={'file': str(path), 'values': selected, 'missing': missing})
    return 1 if missing else 0


def parse_status(text):
    branch, changes = {}, []
    records = iter(text.split('\0'))
    for record in records:
        if record.startswith('# branch.'):
            key, _, value = record[9:].partition(' ')
            branch[key] = value
        elif record.startswith('1 '):
            fields = record.split(' ', 8)
            changes.append({'status': fields[1], 'path': fields[8]})
        elif record.startswith('2 '):
            fields = record.split(' ', 9)
            changes.append({'status': fields[1], 'path': fields[9], 'original_path': next(records)})
        elif record.startswith('u '):
            fields = record.split(' ', 10)
            changes.append({'status': fields[1], 'path': fields[10]})
        elif record.startswith('? '):
            changes.append({'status': '??', 'path': record[2:]})
    return branch, changes


def parse_worktrees(text):
    result = []
    for block in text.strip('\0').split('\0\0'):
        entry = {}
        for line in block.split('\0'):
            key, _, value = line.partition(' ')
            entry[key] = value if value else True
        if 'worktree' in entry:
            result.append(entry)
    return result


def instruction_files(path):
    home = Path(os.environ.get('CODEX_HOME', str(Path.home() / '.codex'))).expanduser()
    directories = [home, *reversed(path.parents), path]
    result = []
    for directory in directories:
        for name in ('AGENTS.override.md', 'AGENTS.md'):
            f = directory / name
            if f.is_file():
                if str(f) not in result:
                    result.append(str(f))
                break
    return result


def repo_inspect(args):
    path = Path(args.path).expanduser().resolve()
    if path.is_file():
        path = path.parent
    root = run(['git', '-C', str(path), 'rev-parse', '--show-toplevel']).stdout.removesuffix('\n')
    git = ['git', '-C', root]
    branch, changes = parse_status(run([*git, 'status', '--porcelain=v2', '--branch', '-z', '--untracked-files=normal']).stdout)
    worktrees = parse_worktrees(run([*git, 'worktree', 'list', '--porcelain', '-z']).stdout)
    raw = {'root': root, 'branch': branch, 'clean': not changes, 'changes_total': len(changes),
           'changes': changes, 'worktrees_total': len(worktrees), 'worktrees': worktrees,
           'instruction_files': instruction_files(path)}
    result = {**raw, 'changes': changes[:args.limit], 'worktrees': worktrees[:args.limit]}
    lines = [f'Repository: {root}', 'Branch: ' + json.dumps(branch),
             f'Changes: {len(changes)}; worktrees: {len(worktrees)}']
    lines += [f"  {c['status']} {json.dumps(c['path'], ensure_ascii=False)}" for c in result['changes']]
    if len(changes) > args.limit:
        lines.append(f'  … {len(changes) - args.limit} more; use --limit or --save')
    lines += [f"Worktree: {w['worktree']} ({w.get('branch', 'detached')})" for w in result['worktrees']]
    if len(worktrees) > args.limit:
        lines.append(f'  … {len(worktrees) - args.limit} more worktrees; use --limit or --save')
    lines += [f'Instructions: {f}' for f in result['instruction_files']]
    emit(args, result, lines, raw=raw)
    return 0


def diff_files(text):
    # With -z, a rename has an empty path followed by the old and new paths.
    records = iter(text.removesuffix('\0').split('\0') if text else [])
    files = []
    for record in records:
        added, deleted, path = record.split('\t', 2)
        row = {'added': None if added == '-' else int(added), 'deleted': None if deleted == '-' else int(deleted)}
        if not path:
            row['old_path'] = next(records)
            path = next(records)
        files.append({**row, 'path': path})
    return files


def repo_check(args):
    path = Path(args.path).expanduser()
    root = run(['git', '-C', str(path), 'rev-parse', '--show-toplevel']).stdout.removesuffix('\n')
    git = ['git', '-C', root]
    scopes = [('staged', ['--cached'])]
    revisions = {}
    if args.rev_range is not None:
        parts = re.fullmatch(r'(.+?)(\.{2,3})([^.].*)', args.rev_range)
        if not parts:
            raise CopsError('--range requires BASE..HEAD or BASE...HEAD')
        base, dots, head = parts.groups()
        for key, rev in [('base', base), ('head', head)]:
            revisions[key] = run([*git, 'rev-parse', '--verify', '--end-of-options', rev + '^{commit}']).stdout.strip()
        scopes = [(args.rev_range, [revisions['base'] + dots + revisions['head']])]
    elif not args.staged:
        scopes.append(('unstaged', []))
    groups, raw_groups, lines = [], [], []
    for name, spec in scopes:
        diff = [*git, 'diff', '--no-color', '--no-ext-diff', '--no-textconv', '--no-relative']
        files = diff_files(run([*diff, '--numstat', '-z', *spec, '--']).stdout)
        check = run([*diff, '--check', *spec, '--'], check=False)
        if check.returncode not in (0, 2) or (check.returncode and not check.stdout):
            raise CopsError(check.stderr.strip()[:1200] or f'git diff --check exited {check.returncode}')
        group = {'scope': name, 'passed': check.returncode == 0, 'files_total': len(files),
                 'added': sum(f['added'] or 0 for f in files), 'deleted': sum(f['deleted'] or 0 for f in files)}
        raw_groups.append({**group, 'files': files, 'diagnostics': check.stdout})
        preview = '\n'.join(check.stdout.splitlines()[:args.limit])[:2000]
        groups.append({**group, 'files': files[:args.limit], 'diagnostics': preview,
                       'diagnostics_truncated': preview != check.stdout.removesuffix('\n')})
        label = 'PASS' if group['passed'] else 'FAIL'
        lines.append(f"{label}  {name}  {len(files)} files  +{group['added']} -{group['deleted']}")
        for f in files[:args.limit]:
            lines.append('  ' + json.dumps(f['path'], ensure_ascii=False))
        if len(files) > args.limit:
            lines.append(f'  … {len(files) - args.limit} more files')
        if preview:
            lines.append(preview)
            if groups[-1]['diagnostics_truncated']:
                lines.append('  … additional diagnostics available with --save')
    result = {'root': root, 'passed': all(g['passed'] for g in groups), 'revisions': revisions, 'diffs': groups}
    emit(args, result, lines, raw={**result, 'diffs': raw_groups})
    return 0 if result['passed'] else 1


def context_search(args):
    terms = ' '.join(args.terms).casefold().split()
    if not terms:
        raise CopsError('provide at least one nonblank search term')
    base = args.directory
    if base is None:
        base = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config') / 'cops/context'
    if args.topic is not None and (not args.topic or Path(args.topic).name != args.topic):
        raise CopsError('--topic expects a note name without a directory')
    paths = [base / f'{args.topic}.md'] if args.topic else sorted(base.glob('*.md'))
    required = paths.copy() if args.topic else []
    if args.memory:
        memory = Path(os.environ.get('CODEX_HOME', str(Path.home() / '.codex'))).expanduser() / 'memories/MEMORY.md'
        required.append(memory)
        if memory not in paths:
            paths.append(memory)
    for path in required:
        if not path.is_file():
            raise CopsError(f'context source not found: {path}')
    matches, searched = [], []
    for path in paths:
        if not path.is_file():
            continue
        searched.append(str(path))
        paragraph, start = [], 1
        def flush():
            text = '\n'.join(paragraph)
            folded = text.casefold()
            if text and all(term in folded for term in terms):
                matches.append({'file': str(path), 'line': start, 'text': text})
        with path.open() as f:
            for number, line in enumerate(f, 1):
                if not line.strip():
                    flush(); paragraph = []; start = number + 1
                else:
                    paragraph.append(line.rstrip('\n'))
            flush()
    if not searched:
        raise CopsError('no context sources found')
    excerpts = []
    for match in matches[:args.limit]:
        text = match['text']
        folded = text.casefold()
        pos = min(folded.index(term) for term in terms)
        if len(folded) != len(text):
            count = 0
            for index, char in enumerate(text):
                count += len(char.casefold())
                if count > pos:
                    pos = index
                    break
        offset = max(0, pos - args.chars // 4) if len(text) > args.chars else 0
        excerpts.append({**match, 'line': match['line'] + text[:offset].count('\n'),
                         'text': text[offset:offset + args.chars],
                         'truncated': offset > 0 or len(text) > offset + args.chars})
    result = {'query': ' '.join(args.terms), 'searched': searched, 'matches_total': len(matches), 'matches': excerpts}
    lines = [f"{m['file']}:{m['line']}\n{m['text']}" + ('\n[excerpt truncated]' if m['truncated'] else '') for m in result['matches']]
    lines.append(f'{len(matches)} matching passages; showing {len(result["matches"])}')
    emit(args, result, lines, raw={**result, 'matches': matches})
    return 0 if matches else 1


def discussion_read(args):
    if args.since is not None and not args.since.strip():
        raise CopsError('--since cursor must not be empty')
    owner, sep, repo = args.repo.partition('/')
    if not sep or not owner or not repo or '/' in repo:
        raise CopsError('repository must be OWNER/REPO')
    after, comments, info, discussion = args.since, [], {}, None
    target = args.limit if after else (args.last or 5)
    while len(comments) < target:
        count = min(100, target - len(comments))
        paging = 'first:$count, after:$cursor' if args.since else 'last:$count'
        cursor_decl = ', $cursor:String' if args.since else ''
        query = ('query($owner:String!,$repo:String!,$number:Int!,$count:Int!' + cursor_decl + ') {'
                 ' repository(owner:$owner,name:$repo) { discussion(number:$number) { title url'
                 ' comments(' + paging + ') { pageInfo { endCursor hasNextPage hasPreviousPage }'
                 ' nodes { id createdAt updatedAt url author { login } body } } } } }')
        argv = ['gh', 'api', 'graphql', '-f', 'query=' + query, '-f', f'owner={owner}',
                '-f', f'repo={repo}', '-F', f'number={args.number}', '-F', f'count={count}']
        if args.since:
            argv += ['-f', f'cursor={after}']
        response = json.loads(run(argv).stdout)
        if response.get('errors'):
            raise CopsError(json.dumps(response['errors'])[:1200])
        repository = response.get('data', {}).get('repository')
        discussion = repository and repository.get('discussion')
        if not discussion:
            raise CopsError('discussion not found or not accessible')
        connection = discussion['comments']
        comments.extend(connection['nodes'])
        info = connection['pageInfo']
        cursor = info.get('endCursor')
        if not args.since or not info['hasNextPage']:
            break
        if not cursor or cursor == after:
            raise CopsError('GitHub returned a nonadvancing pagination cursor')
        after = cursor
    raw = {'repository': args.repo, 'number': args.number, 'title': discussion['title'], 'url': discussion['url'],
           'comments': comments, 'next_cursor': info.get('endCursor') or args.since,
           'has_more': info.get('hasNextPage', False), 'has_older': info.get('hasPreviousPage', False)}
    result = {**raw, 'comments': [{**c, 'body': c['body'][:args.chars],
                                 'body_truncated': len(c['body']) > args.chars} for c in comments]}
    lines = [f"{result['title']} — {result['url']}"]
    for comment in result['comments']:
        lines += [f"{comment['createdAt']} {(comment['author'] or {}).get('login', '[deleted]')} — {comment['url']}",
                  comment['body'] + ('\n[body truncated; use --save for full comments]' if comment['body_truncated'] else '')]
    lines += [f"Next cursor: {result['next_cursor']}", f"More new comments: {result['has_more']}"]
    emit(args, result, lines, raw=raw)
    return 0


def positive_int(value):
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError('must be positive')
    return number


def positive_float(value):
    number = float(value)
    if not 0 < number < float('inf'):
        raise argparse.ArgumentTypeError('must be finite and positive')
    return number


def output_flags(parser):
    parser.add_argument('--json', action='store_true', default=argparse.SUPPRESS, help='JSON output (watch: JSON lines)')
    parser.add_argument('--save', default=argparse.SUPPRESS, metavar='FILE', help='save full result locally (SSH: log references)')


def remote_flags(parser, *, timeout=True):
    parser.add_argument('--host', help='inspect through SSH using the local cops source; no remote installation needed')
    parser.add_argument('--connect-timeout', type=positive_float, default=8, help='SSH connection seconds (default: 8)')
    parser.add_argument('--no-reuse', action='store_true', help='disable the cops-owned SSH connection sharing profile')
    if timeout:
        parser.add_argument('--timeout', type=positive_float, default=30, help='operation budget seconds (default: 30)')


def parser(command=None):
    from cops_mail import add_mail_parsers
    from cops_codes import add_code_parsers
    from cops_remote import ssh_run
    from cops_inspect import process_inspect, service_inspect, disk_inspect, pr_inspect
    from cops_github import add_github_parsers, add_pr_reads
    from cops_inspect import file_search, remote_tip, repo_contains, search_scope_options, service_timers
    from cops_inspect import process_usage, service_state, service_log
    from cops_local_reads import add_file_shortcuts, add_repo_shortcuts, add_system_shortcuts
    from cops_brief import add_brief_reads
    from cops_lookup import add_lookups
    from cops_reads import add_reads, add_repo_reads
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='''cops [GROUP] lists commands. COMMAND --help lists options.
cops link DIR installs IDs. c id GROUP VERB finds one. +500 for JSON.
cops ssh HOST -- COMMAND ARG...''')
    output_flags(p)
    commands = p.add_subparsers(dest='command', metavar='COMMAND', required=True)
    for register in (add_github_parsers, add_reads, add_brief_reads, add_lookups,
                     add_code_parsers, add_mail_parsers, add_file_shortcuts):
        register(commands)
        # Each registrar completes its branches. Catalog queries inspect every branch.
        if command != 'q' and command in commands.choices:
            return p
    q = commands.add_parser('frame', description='Codex Code Mode recipe for compact full shell results with named or positional metadata')
    q.add_argument('format', nargs='?', choices=('p',), metavar='p', help='positional headers (default: named)')
    output_flags(q); q.set_defaults(handler=shell_frame)
    q = commands.add_parser('files', help='first matching paths from rg --files')
    search_scope_options(q)
    q.add_argument('pattern', nargs='?', help='path regex, optional for glob or hidden traversal')
    q.add_argument('paths', nargs='*', metavar='DIR')
    q.add_argument('-i', '--ignore-case', action='store_true')
    q.add_argument('-n', '--limit', type=positive_int, default=30)
    output_flags(q); q.set_defaults(handler=file_search)
    q = commands.add_parser('pytest', help='compact pytest report')
    q.add_argument('pytest_args', nargs=argparse.REMAINDER, metavar='PYTEST_ARG')
    q.set_defaults(handler=pytest_command)
    ssh = commands.add_parser('ssh', help='run commands/scripts over shared SSH')
    ssh.add_argument('host'); ssh.add_argument('--cwd', help='remote working directory')
    ssh.add_argument('--script', metavar='FILE', help='local Bash script, or - for stdin; otherwise use -- COMMAND ARG...')
    ssh.add_argument('--timeout', type=positive_float, default=60)
    ssh.add_argument('--connect-timeout', type=positive_float, default=8)
    ssh.add_argument('--no-reuse', action='store_true')
    ssh.add_argument('--chars', type=positive_int, default=4000, help='preview bytes per stdout/stderr stream (default: 4000)')
    output_flags(ssh); ssh.set_defaults(handler=ssh_run)
    job = commands.add_parser('job', help='job status and progress watching')
    sub = job.add_subparsers(required=True)
    for name, handler in [('status', job_status), ('watch', job_watch)]:
        q = sub.add_parser(name, help='one snapshot' if name == 'status' else 'poll internally; print meaningful changes')
        q.add_argument('path', help='JSON file or job directory (result.json, status.json, then progress.json)')
        q.add_argument('--pid', type=positive_int, help='check this PID (otherwise use a top-level pid if present)')
        if name == 'watch':
            q.add_argument('--interval', type=positive_float, default=5, help='poll seconds (default: 5)')
            q.add_argument('--timeout', type=positive_float, default=300, help='total seconds (default: 300)')
            q.add_argument('--until', choices=['terminal', 'change'], default='terminal')
        remote_flags(q, timeout=name != 'watch')
        output_flags(q); q.set_defaults(handler=handler)
    discussion = commands.add_parser('discussion', help='GitHub Discussion comments and cursors')
    q = discussion.add_subparsers(required=True).add_parser('read')
    q.add_argument('repo', metavar='OWNER/REPO'); q.add_argument('number', type=positive_int)
    group = q.add_mutually_exclusive_group()
    group.add_argument('--last', type=positive_int, help='last N comments, at most 100 (default: 5)')
    group.add_argument('--since', metavar='CURSOR', help='read comments added after a previous next_cursor')
    q.add_argument('--limit', type=positive_int, default=5, help='maximum new comments with --since (default: 5)')
    q.add_argument('--chars', type=positive_int, default=1200, help='body characters per comment (default: 1200)')
    output_flags(q); q.set_defaults(handler=discussion_read)
    repo = commands.add_parser('repo', help='Git branch, changes, worktrees and diff checks')
    sub = repo.add_subparsers(required=True)
    add_repo_reads(sub)
    add_repo_shortcuts(sub)
    q = sub.add_parser('tip', help='print the full SHA of an exact remote branch')
    q.add_argument('branch')
    q.add_argument('--remote', default='origin')
    output_flags(q); q.set_defaults(handler=remote_tip)
    q = sub.add_parser('contains', help='is ANCESTOR in TIP? Quiet exit 0=yes, 1=no')
    q.add_argument('ancestor', metavar='ANCESTOR')
    q.add_argument('tip', metavar='TIP', nargs='?', default='HEAD')
    output_flags(q); q.set_defaults(handler=repo_contains)
    q = sub.add_parser('inspect')
    q.add_argument('path', nargs='?', default='.')
    q.add_argument('--limit', type=positive_int, default=20, help='maximum changed files/worktrees displayed (default: 20)')
    remote_flags(q)
    output_flags(q); q.set_defaults(handler=repo_inspect)
    q = sub.add_parser('check', help='Git diff statistics and whitespace/conflict-marker checks')
    q.add_argument('path', nargs='?', default='.')
    scope = q.add_mutually_exclusive_group()
    scope.add_argument('--staged', action='store_true', help='check only the staged diff')
    scope.add_argument('--range', dest='rev_range', metavar='BASE...HEAD', help='check BASE..HEAD or BASE...HEAD')
    q.add_argument('--limit', type=positive_int, default=12, help='file rows and diagnostic lines per diff')
    remote_flags(q); output_flags(q); q.set_defaults(handler=repo_check)
    context = commands.add_parser('context', help='find passages in notes/memory')
    q = context.add_subparsers(required=True).add_parser('search', description='Literal, case-insensitive words; all words must occur in the same paragraph.')
    q.add_argument('terms', nargs='+')
    q.add_argument('--dir', dest='directory', type=Path, help='directory of Markdown notes (default: $XDG_CONFIG_HOME/cops/context or ~/.config/cops/context)')
    q.add_argument('--topic', help='search one note by filename without the .md extension')
    q.add_argument('--memory', action='store_true', help='also search the active CODEX_HOME memories/MEMORY.md')
    q.add_argument('--limit', type=positive_int, default=5); q.add_argument('--chars', type=positive_int, default=1200)
    output_flags(q); q.set_defaults(handler=context_search)
    js = commands.add_parser('json', help='select JSON fields')
    q = js.add_subparsers(required=True).add_parser('get')
    q.add_argument('path'); q.add_argument('fields', nargs='+', help='dot paths; numeric components index arrays')
    q.add_argument('--chars', type=positive_int, default=1600, help='maximum serialized characters per field before preview')
    remote_flags(q)
    output_flags(q); q.set_defaults(handler=json_get)
    process = commands.add_parser('process', help='process tree, IO and cgroups')
    sub = process.add_subparsers(required=True)
    add_system_shortcuts(sub, 'process')
    q = sub.add_parser('usage', help='elapsed time, CPU percent and resident KiB of one PID')
    q.add_argument('pid', type=positive_int)
    remote_flags(q); output_flags(q); q.set_defaults(handler=process_usage)
    q = sub.add_parser('inspect')
    q.add_argument('pid', type=positive_int); q.add_argument('--limit', type=positive_int, default=20)
    remote_flags(q); output_flags(q); q.set_defaults(handler=process_inspect)
    service = commands.add_parser('service', help='systemd properties and journal')
    sub = service.add_subparsers(required=True)
    add_system_shortcuts(sub, 'service')
    q = sub.add_parser('state', help='unit ID, active state, substate and main exit status')
    q.add_argument('units', nargs='+', metavar='UNIT')
    q.add_argument('--system', action='store_true')
    remote_flags(q); output_flags(q); q.set_defaults(handler=service_state)
    q = sub.add_parser('log', help='newest journal messages for one unit')
    q.add_argument('unit')
    q.add_argument('-n', '--lines', type=positive_int, default=20)
    q.add_argument('--since', help='journalctl time expression')
    q.add_argument('--system', action='store_true')
    remote_flags(q); output_flags(q); q.set_defaults(handler=service_log)
    q = sub.add_parser('timers', help='matching user timers, one compact schedule per row')
    q.add_argument('patterns', nargs='*', metavar='GLOB')
    q.add_argument('--all', action='store_true', help='include inactive timers')
    q.add_argument('--system', action='store_true')
    remote_flags(q); output_flags(q); q.set_defaults(handler=service_timers)
    q = sub.add_parser('inspect')
    q.add_argument('unit'); q.add_argument('--system', action='store_true', help='inspect the system manager (default: user manager)')
    q.add_argument('--lines', type=positive_int, default=20); q.add_argument('--since', default='1 hour ago')
    q.add_argument('--chars', type=positive_int, default=600, help='message characters per journal entry')
    remote_flags(q); output_flags(q); q.set_defaults(handler=service_inspect)
    disk = commands.add_parser('disk', help='filesystem usage and largest entries')
    q = disk.add_subparsers(required=True).add_parser('inspect')
    q.add_argument('path', nargs='?', default='.'); q.add_argument('--limit', type=positive_int, default=20)
    remote_flags(q); output_flags(q); q.set_defaults(handler=disk_inspect)
    pr = commands.add_parser('pr', help='PR head, checks, reviews and changes')
    sub = pr.add_subparsers(required=True)
    add_pr_reads(sub)
    q = sub.add_parser('inspect')
    q.add_argument('repo', metavar='OWNER/REPO'); q.add_argument('number', type=positive_int)
    q.add_argument('--limit', type=positive_int, default=20); q.add_argument('--timeout', type=positive_float, default=30)
    output_flags(q); q.set_defaults(handler=pr_inspect)
    q = commands.add_parser('check', help='local regression tests; short result + log')
    q.add_argument('--timeout', type=positive_float, default=600, help='test budget seconds (default: %(default)s)')
    output_flags(q); q.set_defaults(handler=self_check)
    return p


def root_help(choices):
    from cops_codes import JSON_OFFSET
    return '\n'.join((
        ' '.join(choices),
        'cops GROUP lists subcommands',
        'cops q KEY... finds signatures (8 KEY... with links)',
        f'cops q ID shows options. ID+{JSON_OFFSET} selects JSON',
        '--json JSON (watch JSONL)  --save FILE full local result (SSH log references)',
        'cops -hh full help',
    ))


def command_index(parser, argv):
    """A bare command group lists its children. Leaf commands retain their normal behavior."""
    if len(argv) > 1:
        return False
    def children(p):
        return next((action.choices for action in p._actions if isinstance(action, argparse._SubParsersAction)), {})
    root = children(parser)
    if argv in (['-h'], ['--help']):
        print(root_help(root))
        return True
    choices = root
    if argv:
        if argv[0] not in root:
            return False
        choices = children(root[argv[0]])
    if not choices:
        return False
    print(' '.join(choices))
    return True


def main(argv=None):
    from cops_codes import expand_command
    try:
        argv = (expand_command(sys.argv[1:], Path(sys.argv[0]).name)
                if argv is None else expand_command(list(argv), ''))
    except CopsError as exc:
        parser().error(str(exc))
    # Reading one definition should not construct the entire command catalog.
    if argv[:1] == ['symbol'] or argv[:2] == ['--json', 'symbol']:
        from cops_symbol import add_symbol
        p = argparse.ArgumentParser(prog='cops')
        output_flags(p)
        add_symbol(p.add_subparsers(dest='command', required=True))
        return execute(p.parse_args(argv))
    # Pass pytest options, plugin arguments and separators literally.
    if argv[:1] == ['pytest'] or argv[:2] == ['--json', 'pytest']:
        from cops_pytest import run
        json_mode = argv[0] == '--json'
        return run(argv[2 if json_mode else 1:], json_mode)
    first = argv[1:2] if argv[:1] == ['--json'] else argv[:1]
    p = parser(first[0] if first else None)
    if command_index(p, argv):
        return 0
    args, extra = p.parse_known_args(argv)
    if args.command == 'ssh':
        if '--' in argv:
            split = argv.index('--')
            args = p.parse_args(argv[:split])
            args.ssh_argv = argv[split + 1:]
        else:
            if extra:
                p.error('put the remote command after --, or use --script FILE')
            args.ssh_argv = []
    elif extra:
        p.error('unrecognized arguments: ' + ' '.join(extra))
    if args.command == 'discussion' and getattr(args, 'last', None) and args.last > 100:
        p.error('--last must be at most 100; use --since with --limit for pagination')
    return execute(args)


def execute(args):
    global OP_DEADLINE
    previous = OP_DEADLINE
    if hasattr(args, 'timeout') and args.handler.__name__ != 'job_watch':
        OP_DEADLINE = time.monotonic() + args.timeout
        if args.handler in (repo_check, repo_inspect):
            native = os.environ.pop('_COPS_NATIVE_REPO_DEADLINE_MS', '')
            if native.isascii() and native.isdecimal() and len(native) <= 20:
                OP_DEADLINE = min(OP_DEADLINE, int(native) / 1000)
    try:
        if getattr(args, 'host', None) is not None and not args.host.strip():
            raise CopsError('SSH host must not be empty')
        if getattr(args, 'host', None) and args.command != 'ssh':
            from cops_remote import remote_dispatch
            return remote_dispatch(args)
        return args.handler(args)
    except BrokenPipeError:
        # A downstream reader such as head can finish before us. Prevent a second
        # broken-pipe exception when Python flushes stdout during shutdown.
        with open(os.devnull, 'w') as sink:
            os.dup2(sink.fileno(), sys.stdout.fileno())
        return 0
    except subprocess.TimeoutExpired as exc:
        print(f'cops: {exc}', file=sys.stderr)
        return 124
    except (CopsError, OSError, ValueError) as exc:
        print(f'cops: {exc}', file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
    finally:
        OP_DEADLINE = previous


if __name__ == '__main__':
    native_argv0 = os.environ.pop('_COPS_NATIVE_ARGV0', None)
    if native_argv0 is None:
        os.environ.pop('_COPS_NATIVE_JOB_RESUME', None)
        os.environ.pop('_COPS_NATIVE_REPO_DEADLINE_MS', None)
    else:
        sys.argv[0] = native_argv0
    # Private, single-use entry point for a gh response already fetched by the C frontend.
    if (len(sys.argv) in (6, 7) and sys.argv[1] == '--_captured-issue'
            and sys.argv[2] in ('body', 'title', 'state', 'labels', 'assignees', 'dates')
            and sys.argv[3] in ('text', 'json') and sys.argv[4] in ('ok', 'error')):
        field, mode, outcome, number, *repo = sys.argv[2:]
        fields = 'createdAt,updatedAt,closedAt' if field == 'dates' else field
        command = ['gh', 'issue', 'view', number] + (['-R', *repo] if repo else []) + ['--json', fields]
        data = sys.stdin.buffer.read()
        failed = outcome == 'error'
        CAPTURED_ISSUE = subprocess.CompletedProcess(command, int(failed),
                                                    b'' if failed else data, data if failed else b'')
        sys.argv[1:] = ['issue', field, number]
        if repo:
            sys.argv.append('--repo=' + repo[0])
        if mode == 'json':
            sys.argv.append('--json')
    sys.exit(main())
