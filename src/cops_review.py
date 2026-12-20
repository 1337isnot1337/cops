"""A single, read-only view of the branch, index, working tree and diff checks."""
import json
from pathlib import Path
import re
import stat

from cops import (CopsError, diff_files, diff_paths, diff_scopes, emit, output_flags, parse_status, positive_float,
                  positive_int, read_diff, run, show_pathspecs, overwrites_input)


def add_review(sub):
    p = sub.add_parser('review', help='compact Git status, diff statistics, whitespace checks and optional patch')
    p.add_argument('path', nargs='?', default='.', help='repository directory (default current)')
    p.add_argument('-p', '--patch', action='store_true', help='include patch hunks with two lines of context')
    p.add_argument('-L', '--locations', action='store_true', help='list deleted and added line ranges without patch text')
    p.add_argument('-S', '--symbols', action='store_true', help='group changed line ranges by enclosing declaration')
    p.add_argument('-U', '--unified', type=int, metavar='N', help='include patch hunks with N lines of context')
    p.add_argument('-u', '--untracked', action='store_true',
                   help='check nonignored new files and show bytes and lines (summary only, no source text)')
    scope = p.add_mutually_exclusive_group()
    scope.add_argument('--staged', action='store_true', help='only staged changes')
    scope.add_argument('--range', dest='rev_range', metavar='BASE...HEAD', help='compare two commits as in repo check')
    diff_paths(p)
    p.add_argument('-n', '--limit', type=positive_int, default=20, help='rows per group (default 20)')
    p.add_argument('-l', '--log', type=positive_int, metavar='N',
                   help='newest N commits on the reviewed head, excluding the range base and its ancestors')
    p.add_argument('-s', '--short', action='store_true',
                   help='show only short worktree status when whitespace checks pass')
    p.add_argument('-q', '--quiet', action='store_true',
                   help='show only clean and requested history for a clean scope unless --full')
    p.add_argument('-f', '--full', action='store_true', help='show full commit IDs in the heading and history')
    p.add_argument('--timeout', type=positive_float, default=30)
    output_flags(p)
    p.set_defaults(handler=review)


def display(path):
    if not path.isprintable() or path != path.strip() or path.startswith('"'):
        return json.dumps(path, ensure_ascii=False)
    return path


def compact_patch(patch, files):
    # Split only at a Git file boundary. Hunk lines (even '+++ text') are
    # literal and always begin with a context, added or removed line marker.
    parts = re.split(r'(?m)^diff --git ', patch)
    if parts[0] or len(parts) != len(files) + 1:
        return None  # Combined diffs and unmerged files need their original headers.
    result = []
    for part in parts[1:]:
        header, marker, body = part.partition('\n@@ ')
        metadata = [line for line in header.split('\n')[1:]
                    if not line.startswith(('index ', '--- ', '+++ ', 'rename from ', 'rename to '))]
        if marker:
            metadata.append('@@ ' + body.removesuffix('\n'))
        result.append('\n'.join(metadata).rstrip('\n'))
    return result


def changed_lines(patch, row, start, end):
    """Read only Git's zero-context headers. A zero-length span is an anchor."""
    if row['added'] is None:
        return None
    old, new = [], []
    header = re.compile(rb'\n@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@')
    for hunk in header.finditer(patch, start, end):
        for ranges, offset in ((old, 1), (new, 3)):
            first, length = int(hunk[offset]), int(hunk[offset + 1] or '1')
            if length:
                ranges.append([first, first + length - 1])
    if any(sum(b - a + 1 for a, b in ranges) != total
           for ranges, total in ((old, row['deleted']), (new, row['added']))):
        return None
    return dict(old=old, new=new)


def locate_files(patch, files, rows, working, requests):
    # Visit headers in place. Don't copy large patches or parse hidden rows.
    # A literal newline prefix lets the regex engine skip whole lines.
    offsets = [0, *(m.start() + 1 for m in re.finditer(rb'\ndiff --git ', patch))]
    if patch[:11] != b'diff --git ' or len(offsets) != len(files):
        for row in rows:
            row['lines'] = None
        return
    offsets.append(len(patch))
    # Symlinks and gitlinks can have source-looking names. Their blobs are
    # link targets or commit references, never source text.
    index = re.compile(rb'(?m)^index ([0-9a-f]{40,64})\.\.([0-9a-f]{40,64})(?: 100[0-7]{3})?$')
    link = re.compile(rb'(?m)^(?:new|deleted) file mode 1[26]0000$')
    for i, row in enumerate(rows):
        start, end = offsets[i], offsets[i + 1]
        row['lines'] = changed_lines(patch, row, start, end)
        if requests is not None and row['lines']:
            ids = index.search(patch, start, end)
            if ids and link.search(patch, start, ids.start()):
                ids = None
            requests.append((row, (ids[1].decode(), ids[2].decode()) if ids else (None, None), working))


def render_changes(changes):
    if changes is None:
        return 'line ranges unavailable'
    def span(first, last):
        return str(first) if first == last else f'{first}-{last}'
    return ' '.join(sign + ','.join(span(*pair) for pair in changes[key])
                    for sign, key in (('-', 'old'), ('+', 'new')) if changes[key])


def cat_files(root, option, keys, *, proc=None):
    if proc is not None:
        if option == '--batch-check':
            # Only small batches of full object IDs use this pipe.
            proc.stdin.write(b''.join(f'info {key}\n'.encode() for key in keys))
            proc.stdin.flush()
            headers = [proc.stdout.readline(128) for _ in keys]
            if not headers[-1]:
                raise EOFError
            if not all(line.endswith(b'\n') for line in headers):
                raise CopsError('incomplete Git object listing')
            return b''.join(headers)
        request = b''.join(f'contents {key}\n'.encode() for key in keys)
        proc.stdin.write(request)
        proc.stdin.close()
        # Use the same buffered reader for both phases, including any read-ahead.
        length = sum(len(f'{key} blob {size}\n') + size + 1 for key, size in keys.items())
        raw = proc.stdout.read(length + 1)
        if len(raw) > length:
            raise CopsError('unexpected data after Git objects')
        return raw

    return run(['git', '-C', root, 'cat-file', option],
               input_bytes=''.join(k + '\n' for k in keys).encode(), binary=True).stdout


def blob_sizes(root, ids, limit, *, require_all=False, proc=None):
    """Check the entire selection before reading any source."""
    if not ids:
        return {}
    sizes = {}
    expected = set(ids) if require_all else None
    for line in cat_files(root, '--batch-check', ids, proc=proc).splitlines():
        fields = line.split()
        if len(fields) != 3 or fields[1] != b'blob':
            if require_all:
                raise CopsError('Git could not read an indexed file')
            continue
        oid = fields[0].decode()
        if require_all:
            if oid not in expected:
                raise CopsError('unexpected Git object in index')
            expected.remove(oid)
        if not fields[2].isdigit() or len(fields[2]) > 20:
            raise CopsError('invalid Git object size')
        size = int(fields[2])
        if size <= limit:
            sizes[oid] = size
    if expected:
        raise CopsError('incomplete Git object listing')
    return sizes


def checked_contents(keys, raw):
    offset = 0
    # Validate every boundary before handing any data from this batch to a caller.
    spans = []
    for key, size in keys.items():
        header = f'{key} blob {size}\n'.encode()
        if not raw.startswith(header, offset):
            raise CopsError('unexpected Git object in review')
        offset += len(header)
        end = offset + size
        if raw[end:end + 1] != b'\n':
            raise CopsError('incomplete Git object')
        spans.append((key, offset, end))
        offset = end + 1
    if offset != len(raw):
        raise CopsError('unexpected data after Git objects')
    for key, start, end in spans:
        yield key, raw[start:end]


def read_blobs(root, sizes, batch_bytes):
    """Read the objects checked by blob_sizes in size-bounded batches."""
    def contents(keys):
        return checked_contents(keys, cat_files(root, '--batch', keys))
    chunk, used = {}, 0
    for oid, size in sizes.items():
        if used + size > batch_bytes:
            yield from contents(chunk)
            chunk, used = {}, 0
        chunk[oid] = size
        used += size
    if chunk:
        yield from contents(chunk)


def indexed_batch(root, ids, limit):
    """Reuse Git for small index selections whose requests fit in a pipe."""
    from cops import git_stream
    cmd = ['git', '-C', root, 'cat-file', '--batch-command']
    with git_stream(cmd, writable=True) as (proc, errors):
        try:
            sizes = blob_sizes(root, ids, limit, require_all=True, proc=proc)
            split = sum(sizes.values()) > 2 * limit
            raw = cat_files(root, '--batch', {} if split else sizes, proc=proc)
        except (BrokenPipeError, EOFError):
            if proc.wait() == 129:  # Git versions without --batch-command
                return None
            raise CopsError('incomplete Git object listing') from None
        if proc.wait():
            errors.seek(0)
            raise CopsError(errors.read(1200).decode(errors='replace').strip() or 'git cat-file failed')
    return read_blobs(root, sizes, 2 * limit) if split else checked_contents(sizes, raw)


def review_blobs(root, ids, limit, *, require_all=False):
    if require_all and 0 < len(ids) <= 16:
        result = indexed_batch(root, ids, limit)
        if result is not None:
            yield from result
            return
    sizes = blob_sizes(root, ids, limit, require_all=require_all)
    yield from read_blobs(root, sizes, 2 * limit)


def changed_scopes(ranges, symbols):
    """Split ranges at declaration boundaries, preferring the smallest scope."""
    from heapq import heappop, heappush
    active, i = [], 0
    for first, last in ranges:
        while first <= last:
            while i < len(symbols) and symbols[i]['start'] <= first:
                s = symbols[i]
                if s['end'] >= first:
                    heappush(active, (s['end'] - s['start'], -i, s))
                i += 1
            while active and active[0][2]['end'] < first:
                heappop(active)
            current = active[0][2] if active else {}
            end = min(last, current.get('end', last))
            if i < len(symbols):
                end = min(end, symbols[i]['start'] - 1)
            yield first, end, current
            first = end + 1


def working_source(path, oid, limit):
    """Skip a concurrent edit, symlink or Git conversion rather than mislabel it."""
    from hashlib import sha1, sha256
    try:
        if path.is_symlink() or not path.is_file():
            return
        with path.open('rb') as stream:
            data = stream.read(limit + 1)
    except OSError:
        return
    if len(data) <= limit:
        digest = (sha1 if len(oid) == 40 else sha256)(f'blob {len(data)}\0'.encode())
        digest.update(data)
        if digest.hexdigest() == oid:
            return data


def attach_symbols(root, requests):
    import cops_index
    from cops_source import language, source_document, MAX_BYTES
    batch, pending, resolved = cops_index.Batch(), {}, []

    def parse(data, languages):
        for lang, uses in languages.items():
            path = uses[0][0]
            try:
                ranges = uses[0][3] if len(uses) == 1 else [p for use in uses for p in use[3]]
                lines, symbols = source_document(path, data, set(), batch, ranges=ranges)
            except (SyntaxError, ValueError, OSError, RecursionError):
                continue
            if lang == 'python' and len(lines) != data.count(b'\n') + 1:
                continue  # Bare CR is a newline to Python but not to Git.
            for _, parts, side, ranges in uses:
                parts[side] = list(changed_scopes(ranges, symbols))

    for row, ids, working in requests:
        old, new = row.get('old_path', row['path']), row['path']
        if not (language(old) or language(new)):
            continue
        parts = {}
        resolved.append((row, parts))
        for side, path, oid in zip(('old', 'new'), (old, new), ids):
            ranges = row['lines'][side]
            if not ranges:
                continue
            parts[side] = None
            lang = language(path)
            if not oid or not lang:
                continue
            use = (path, parts, side, ranges)
            if working and side == 'new':
                data = working_source(Path(root) / path, oid, MAX_BYTES)
                if data is not None:
                    parse(data, {lang: [use]})
            else:
                pending.setdefault(oid, {}).setdefault(lang, []).append(use)
    # A staged blob is also the old side of an unstaged diff. Parse it once.
    for oid, data in review_blobs(root, pending, MAX_BYTES):
        parse(data, pending[oid])
    batch.flush()

    for row, parts in resolved:
        groups = {}
        for side, segments in parts.items():
            if segments is None:
                segments = ((a, b, {'unresolved': True}) for a, b in row['lines'][side])
            for first, last, symbol in segments:
                name = symbol.get('name')
                key = name, symbol.get('unresolved'), symbol.get('incomplete')
                item = groups.setdefault(key, dict(name=name, old=[], new=[]))
                if key[1]:
                    item['unresolved'] = True
                if key[2]:
                    item['incomplete'] = True
                ranges = item[side]
                if ranges and ranges[-1][1] + 1 == first:
                    ranges[-1][1] = last
                else:
                    ranges.append([first, last])
        if groups:
            row['symbols'] = list(groups.values())


def check_untracked(git, root, names):
    """Compare regular files with the empty side, without touching the index."""
    if len(names) > 256:
        raise CopsError('over 256 untracked files; narrow the review with -g')
    snapshots, messages = {}, {name: [] for name in names}
    remaining = diagnostic_budget = 32 * 1024 * 1024
    root = Path(root).resolve()
    for name in names:
        path = root / name
        before = path.lstat()
        label = display(name)
        if not stat.S_ISREG(before.st_mode) or path.resolve() != path:
            raise CopsError(f'{label}: untracked review requires a regular file in the worktree')
        remaining -= before.st_size
        if remaining < 0:
            raise CopsError('over 32 MiB of untracked files; narrow the review with -g')
        snapshots[name] = before

    counts = {}

    def compare(batch, pair):
        nonlocal diagnostic_budget
        options = ['--literal-pathspecs'] if len(batch) > 1 else []
        diff = [*git, *options, 'diff', '--no-index', '--no-ext-diff', '--no-textconv', '--no-color']
        stats = run([*diff, '--numstat', '-z', *pair], check=False)
        rows = diff_files(stats.stdout) if stats.returncode == 1 else []
        by_path = {row['path']: row['added'] for row in rows}
        if len(rows) != len(batch) or by_path.keys() != {'./' + name for name in batch}:
            if len(batch) > 1:
                return False  # Older Git lacks --no-index directory pathspecs.
            raise CopsError(f'{display(batch[0])}: Git could not count untracked changes')
        # Git repeats the path for every bad line. Bound diagnostic expansion too.
        for name in batch:
            counts[name] = by_path['./' + name]
            diagnostic_budget -= (counts[name] or 0) * (len(name.encode('utf-8', 'surrogateescape')) + 96)
            if diagnostic_budget < 0:
                raise CopsError(f'{display(name)}: too many untracked lines to check; narrow the review with -g')
        check = run([*diff, '--check', *pair], check=False)
        # --no-index sets exit bit 1 for the new file and bit 2 for check errors.
        if check.returncode == 3:
            # Match exact paths at physical line starts, never the '+' source lines.
            paths = '|'.join(map(re.escape, sorted(batch, key=len, reverse=True)))
            header = re.compile(r'(?m)^\./(' + paths + r'):(\d+: [^\n]*)')
            if not header.match(check.stdout):
                raise CopsError('unexpected Git whitespace diagnostic for untracked files')
            for match in header.finditer(check.stdout):
                messages[match[1]].append(f'{display(match[1])}:{match[2]}')
        elif check.returncode != 1 or check.stdout:
            raise CopsError('Git could not check untracked changes')
        return True

    # Compare with a private empty directory. Literal paths keep wildcard names
    # from pulling ignored or tracked files into the review. Keep ambiguous
    # multiline diagnostics and very long command lines on the single-file path.
    done = False
    if (len(names) > 1 and not any('\n' in name for name in names)
            and sum(len(name.encode('utf-8', 'surrogateescape')) for name in names) <= 16000):
        import tempfile
        with tempfile.TemporaryDirectory() as empty:
            done = compare(names, ['--', empty, '.', *names])
    if not done:
        for name in names:
            compare([name], ['--', '/dev/null', './' + name])

    files, diagnostics = [], []
    for name, before in snapshots.items():
        after = (root / name).lstat()
        if any(getattr(before, key) != getattr(after, key)
               for key in ('st_dev', 'st_ino', 'st_mode', 'st_size', 'st_mtime_ns', 'st_ctime_ns')):
            raise CopsError(f'{display(name)}: changed during untracked review')
        lines = counts[name]
        files.append(dict(path=name, added=lines, deleted=0 if lines is not None else None, bytes=before.st_size))
        diagnostics.extend(messages[name])
    return files, '\n'.join(diagnostics)


def review(args):
    if args.untracked and (args.staged or args.rev_range is not None):
        raise CopsError('--untracked cannot be combined with --staged or --range')
    context = args.unified if args.unified is not None else 2 if args.patch else None
    locate = args.locations or args.symbols
    if args.short and (args.staged or args.rev_range is not None or args.full
                       or context is not None or locate):
        raise CopsError('--short requires a worktree review without patches, locations or --full')
    if locate:
        if context is not None:
            raise CopsError('choose line ranges or patch context')
        context = 0
    if context is not None and context < 0:
        raise CopsError('patch context must be nonnegative')
    root = run(['git', '-C', str(Path(args.path).expanduser()), 'rev-parse', '--show-toplevel']).stdout.removesuffix('\n')
    git = ['git', '-C', root]
    scopes, revisions = diff_scopes(git, args)
    branch, changes = {}, []
    if not revisions:
        selection = ['--', *args.pathspec] if args.pathspec else []
        mode = '--untracked-files=all' if args.untracked else '--untracked-files=normal'
        status = run([*git, 'status', '--porcelain=v2', '--branch', '-z', mode, *selection])
        if args.untracked and status.stderr:
            raise CopsError('Git could not list untracked files reliably: ' + status.stderr.strip()[:1200])
        branch, changes = parse_status(status.stdout)
        if args.staged:
            changes = [c for c in changes if c['status'][0] not in '.?']
    untracked = [c['path'] for c in changes if c['status'] == '??']
    conflicts = [c['path'] for c in changes if c['status'] in ('DD', 'AU', 'UD', 'UA', 'DU', 'AA', 'UU')]
    tracked = {c['path']: c['status'] for c in changes if c['status'] != '??'}
    lines, groups, full, inputs = [], [], [], set(tracked) | set(untracked)
    requests = [] if args.symbols else None

    def add_group(scope, files, passed, report):
        info = dict(scope=scope, passed=passed, files_total=len(files),
                    added=sum(f['added'] or 0 for f in files), deleted=sum(f['deleted'] or 0 for f in files))
        if scope == 'untracked':
            info['bytes'] = sum(f['bytes'] for f in files)
        full.append(dict(info, files=files, diagnostics=report))
        diagnostics = '\n'.join(report.splitlines()[:args.limit])[:2000]
        groups.append(dict(info, files=files[:args.limit], diagnostics=diagnostics,
                           diagnostics_truncated=diagnostics != report.removesuffix('\n')))

    for scope, spec in scopes:
        side = int(scope == 'unstaged')
        if not revisions and all(code[side] == '.' for code in tracked.values()):
            continue
        if locate:
            spec = ['--inter-hunk-context=0', *spec]
            if args.symbols:
                spec.insert(0, '--full-index')
        files, check, patch = read_diff(git, spec, context, unmerged=bool(conflicts),
                                        paths=args.pathspec, locations=locate)
        for f in files:
            inputs.add(f['path'])
            if 'old_path' in f:
                inputs.add(f['old_path'])
        add_group(scope, files, not check.returncode, check.stdout)
        if locate:
            rows = files if getattr(args, 'save', None) else groups[-1]['files']
            locate_files(patch, files, rows, scope == 'unstaged', requests)
            patch = ''
        elif context is not None:
            full[-1]['patch'] = groups[-1]['patch'] = patch
    if args.untracked and untracked:
        files, diagnostics = check_untracked(git, root, untracked)
        add_group('untracked', files, not diagnostics, diagnostics)
    if requests:
        attach_symbols(root, requests)
    for group, info in zip(groups, full):
        scope, shown, diagnostics = group['scope'], group['files'], group['diagnostics']
        side = int(scope == 'unstaged')
        files, patch = info['files'], info.get('patch', '')
        hunks = compact_patch(patch, files) if patch else None
        if not files and not diagnostics and not patch:
            continue
        suffix = f"{info['bytes']}B" if scope == 'untracked' else f"-{info['deleted']}"
        lines.append(f"{scope} +{info['added']} {suffix}")
        if diagnostics:
            lines.append(diagnostics)
            if group['diagnostics_truncated']:
                lines.append('... more diagnostics with --save')
        for index, f in enumerate(shown):
            name = display(f['path'])
            if scope == 'untracked':
                counts = 'binary' if f['added'] is None else f"+{f['added']}"
                lines.append(f"?? {counts} {f['bytes']}B {name}")
                continue
            if 'old_path' in f:
                name = display(f['old_path']) + ' -> ' + name
            counts = 'binary' if f['added'] is None else f"+{f['added']} -{f['deleted']}"
            state = tracked.get(f['path'], '..')[side]
            lines.append(('' if state == '.' else state + ' ') + counts + ' ' + name)
            if f.get('symbols'):
                for item in f['symbols']:
                    label = '<unresolved>' if item.get('unresolved') else item['name'] or '<module>'
                    lines.append(render_changes(item) + ' ' + label + ('?' if item.get('incomplete') else ''))
            elif locate and f['added'] is not None:
                ranges = render_changes(f['lines'])
                if ranges:
                    lines.append(ranges)
            if hunks and hunks[index]:
                lines.append(hunks[index])
        if len(files) > len(shown):
            lines.append(f'+{len(files) - len(shown)} files')
        if patch and hunks is None:
            lines.append(patch.removesuffix('\n'))
    if not revisions:
        if not args.untracked:
            for name in untracked[:args.limit]:
                lines.append('?? ' + display(name))
            if len(untracked) > args.limit:
                lines.append(f'+{len(untracked) - args.limit} untracked')
        if conflicts:
            lines.insert(0, 'unmerged ' + ', '.join(map(display, conflicts[:args.limit])))
    passed = not conflicts and all(group['passed'] for group in groups)
    clean = not changes and not any(group['files_total'] for group in groups)
    label = 'clean' if clean else 'check OK' if passed else 'check FAILED'
    if args.full and revisions:
        dots = '...' if '...' in args.rev_range else '..'
        label = revisions['base'] + dots + revisions['head'] + ' ' + label
    elif clean and (args.staged or args.rev_range):
        label = (args.rev_range or 'staged') + ' clean'
    if branch:
        head = branch.get('head', '(detached)')
        oid = branch.get('oid', '')
        if oid == '(initial)':
            oid = 'unborn'
        elif not args.full:
            oid = oid[:8]
        ahead = branch.get('ab', '')
        label = ' '.join(filter(None, [f'{head}@{oid}', ahead, label]))
    lines.insert(0, label)
    if getattr(args, 'save', None):
        dest = Path(args.save).expanduser().resolve()
        if overwrites_input(dest, (Path(root) / p for p in inputs)) or (
            dest.exists() and any(p.endswith('/') and (Path(root) / p).resolve() in dest.parents for p in untracked)
        ):
            raise CopsError('--save must not overwrite an input file')
    result = dict(root=root, branch=branch, clean=clean, passed=passed, revisions=revisions,
                  changes_total=len(changes), changes=changes[:args.limit], conflicts=conflicts, diffs=groups)
    quiet = args.quiet and clean and passed and not args.full
    if quiet:
        lines = ['clean']
    elif args.short and passed and (clean or changes):
        lines = ['clean'] if clean else []
        for change in changes[:args.limit]:
            name = display(change['path'])
            if 'original_path' in change:
                name = display(change['original_path']) + ' -> ' + name
            lines.append(change['status'].replace('.', ' ') + ' ' + name)
        if len(changes) > args.limit:
            lines.append(f'+{len(changes) - args.limit} files')
    if args.log:
        from cops_local_reads import history_rows
        ref = revisions['base'] + '..' + revisions['head'] if revisions else branch['oid']
        rows = [] if ref == '(initial)' else history_rows(git, ref, args.log, args.full, args.pathspec)
        result['commits'] = rows
        reviewed = revisions['head'] if revisions else branch['oid']
        for row in rows:
            key = '@' if args.full and row['sha'] == reviewed else row['sha']
            lines.append(key + ' ' + row['subject'])
    show_pathspecs(result, [] if quiet else lines, args.pathspec)
    emit(args, result, lines, raw=dict(result, changes=changes, diffs=full))
    return 0 if passed else 1
