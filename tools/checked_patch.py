"""Apply a complete text proposal at the root of a trusted Git checkout."""
from difflib import diff_bytes, unified_diff
import os
from pathlib import Path
import stat
import subprocess
from unicodedata import normalize


class ProposalWriteError(ValueError):
    """The checkout may have changed. Do not retry automatically."""


def _git(*args, data=b'', statuses=(0,), umask=-1):
    process = subprocess.run(['git', *args], input=data, capture_output=True, umask=umask)
    if process.returncode not in statuses or process.stderr:
        raise ValueError(process.stderr.decode(errors='replace').strip()[:1200] or 'Git failed')
    return process.stdout


def _close_literals(lines):
    """For the retry prompt only, show where consistently missing file ends would go."""
    if (lines[0] != '*** Begin Patch' or lines[-1] != '*** End Patch'
            or '*** End File' in lines):
        return None
    closed, literal = [], False
    for line in lines:
        if literal and line.lstrip().startswith(('```', '~~~')):
            return None  # A new document might contain an example patch.
        if literal and line.startswith('*** '):
            if line != '*** End Patch' and not line.startswith(
                    ('*** New File: ', '*** Add File: ', '*** Update File: ')):
                return None
            closed.append('*** End File')
            literal = False
        if line.startswith('*** New File: '):
            literal = True
        closed.append(line)
    if len(closed) != len(lines):
        return '\n'.join(closed).encode()
    return None


def retry_proposal(reply, previous):
    """Show all retained edits on a further retry, without a chain of references."""
    try:
        summary, sections = _sections(reply, previous)
    except ValueError:
        # Only an explicit retry can select edits from a rejected response.
        if previous or len(reply) > 65536:
            return reply, False
        try:
            if reply.startswith((b'*** New File: ', b'*** Add File: ', b'*** Update File: ')):
                block = b'*** Begin Patch\n' + reply
                _, sections = _sections(block)
                return (block, True) if len(block) <= 65536 and len(sections) > 1 else (reply, False)
            lines = reply.decode().replace('\r\n', '\n').removesuffix('\n').split('\n')
            closed = _close_literals(lines)
            if closed is not None and len(closed) <= 65536:
                _sections(closed)
                return closed, True
            start = lines.index('*** Begin Patch')
            stop = lines.index('*** End Patch', start + 1)
            for line in lines[:start] + lines[stop + 1:]:
                if any(ord(c) < 32 and c != '\t' for c in line):
                    return reply, False
                text = line.lstrip()
                if text.startswith(('***', '```', '~~~', '@@', 'diff --git', '+')):
                    return reply, False
                if text.startswith('-') and not text.startswith('- '):
                    return reply, False
            block = '\n'.join(lines[start:stop + 1]).encode()
            _, sections = _sections(block)
        except ValueError:
            return reply, False
        return (block, True) if len(sections) > 1 else (reply, False)
    if previous and b'\n*** Reuse Edit: ' in reply:
        lines = [summary, '*** Begin Patch'] if summary else ['*** Begin Patch']
        for name, (adding, body) in sections.items():
            lines.append(('*** Add File: ' if adding else '*** Update File: ') + name)
            lines.extend(body)
        reply = '\n'.join([*lines, '*** End Patch']).encode()
    return reply, len(reply) <= 65536 and len(sections) > 1


def _sections(reply, previous=b''):
    lines = reply.decode().replace('\r\n', '\n').removesuffix('\n').split('\n')
    if any(ord(c) < 32 and c != '\t' for line in lines for c in line):
        raise ValueError('expected UTF-8 text with LF or CRLF line endings')
    original_length = len(lines)
    summary = ''
    if lines[0] != '*** Begin Patch':
        summary = lines.pop(0).strip()
        if summary.startswith(('***', '```', '@@', 'diff --git', '---', '+++')):
            raise ValueError('expected one summary line or *** Begin Patch')
        if lines and not lines[0]:
            lines.pop(0)
    if len(lines) < 3 or lines[0] != '*** Begin Patch' or lines[-1] != '*** End Patch':
        raise ValueError('require a complete *** Begin Patch through *** End Patch with no suffix')
    sections = {}
    reusable = None
    body = None
    literal = False
    for number, line in enumerate(lines[1:-1], original_length - len(lines) + 2):
        if literal:
            if line == '*** End File':
                if not body:
                    raise ValueError(f'{name}: expected literal file content')
                literal, body = False, None
            elif line.startswith('*** '):
                raise ValueError(f'{name}: expected *** End File before line {number} ({line[:120]!r})')
            else:
                body.append('+' + line)
        elif line.startswith('*** '):
            operation, _, name = line.partition(': ')
            if name in sections:
                raise ValueError(f'{name}: group all hunks under one file header')
            if operation == '*** Reuse Edit':
                if not previous or len(previous) > 65536 or len(reply) + len(previous) > 262144:
                    raise ValueError(f'{name}: cannot reuse this edit, return a complete proposal')
                if reusable is None:
                    _, reusable = _sections(previous)
                if name not in reusable:
                    raise ValueError(f'{name}: no matching previous edit')
                sections[name] = reusable[name]
                body = None
                continue
            if operation not in ('*** Update File', '*** Add File', '*** New File') or not name:
                raise ValueError(f'invalid file header: {line[:120]}')
            body = []
            literal = operation == '*** New File'
            sections[name] = operation != '*** Update File', body
        elif body is not None:
            body.append(line)
        else:
            raise ValueError('expected a file header')
    if literal:
        raise ValueError(f'{name}: missing *** End File')
    return summary, sections


def _update(name, before, body):
    eol = b'\r\n' if b'\r\n' in before else b'\n'
    rest = before.replace(eol, b'')
    if b'\0' in rest or b'\r' in rest or b'\n' in rest:
        raise ValueError(f'{name}: expected plain text with consistent line endings')
    # Surround whole lines, including an unterminated final line, with LF.
    text = '\n' + before.decode().replace('\r\n', '\n').removesuffix('\n') + '\n'
    if not body or body[0] != '@@':
        raise ValueError(f'{name}: start each update hunk with a bare @@')
    edits = []
    starts = [i for i, line in enumerate(body) if line == '@@'] + [len(body)]
    for n, (first, last) in enumerate(zip(starts, starts[1:]), 1):
        label = f'{name} hunk {n}'
        lines = body[first + 1:last]
        for i, line in enumerate(lines, 1):
            if not line.startswith((' ', '+', '-')):
                kind = 'blank line' if not line else 'line'
                raise ValueError(f'{label} {kind} {i}: prefix with a space for context, + to add or - to remove')
        old = [line[1:] for line in lines if line[0] != '+']
        new = [line[1:] for line in lines if line[0] != '-']
        if not lines:
            raise ValueError(f'{label}: empty hunk, remove the extra @@')
        if not old:
            raise ValueError(f'{label}: include an exact context line starting with a space to anchor the insertion')
        needle = '\n' + '\n'.join(old) + '\n'
        pos = text.find(needle)
        if pos < 0 or not before:
            raise ValueError(f'{label}: missing exact old lines {needle[1:121]!r}')
        if text.find(needle, pos + 1) >= 0:
            raise ValueError(f'{label}: ambiguous old lines, include unique surrounding context')
        deletes_last = old != new and lines[-1].startswith('-')
        edits.append((pos, pos + len(needle) - 1, n, new, deletes_last))

    # All positions refer to the original file, even when a replacement creates a match.
    result, cursor = [], 0
    for pos, end, n, new, deletes_last in sorted(edits):
        if pos < cursor:
            raise ValueError(f'{name} hunk {n}: combine overlapping edits')
        result.append(text[cursor:pos])
        result.extend('\n' + line for line in new)
        cursor = end
    updated = (''.join(result) + text[cursor:])[1:]
    # Deleting an unterminated last row leaves the preceding newline intact.
    deleted_tail = cursor == len(text) - 1 and deletes_last
    if not before.endswith(b'\n') and not deleted_tail:
        updated = updated.removesuffix('\n')
    after = updated.encode().replace(b'\n', eol)
    if after == before:
        raise ValueError(f'{name}: no change, drop this file or include the intended edit')
    return after


def _check_visible(paths):
    ignored = _git('check-ignore', '-z', '--stdin', data=b'\0'.join(paths) + b'\0', statuses=(0, 1))
    if ignored:
        raise ValueError('ignored path: ' + ignored.split(b'\0')[0].decode())


def _expect_checkout_bytes(paths, expected, modes):
    """Predict explicit Git checkout conversions before writing any files."""
    keys = ('text', 'crlf', 'eol', 'working-tree-encoding')
    data = _git('check-attr', '-z', '--stdin', *keys, data=b'\0'.join(paths) + b'\0')
    fields = iter(data.decode().split('\0')[:-1])
    attrs = {}
    for name, key, value in zip(fields, fields, fields, strict=True):
        attrs.setdefault(Path(name), {})[key] = value
    if attrs.keys() != expected.keys() or any(row.keys() != set(keys) for row in attrs.values()):
        raise ValueError('Git did not report the requested checkout attributes')
    for path, content in expected.items():
        row = attrs[path]
        if row['working-tree-encoding'].lower() not in ('unspecified', 'unset', 'utf-8', 'utf8'):
            raise ValueError(f'{path}: unsupported Git working-tree-encoding')
        text = row['text'] if row['text'] != 'unspecified' else row['crlf']
        if text != 'unset' and row['eol'] == 'crlf' and b'\n' in content and b'\r\n' not in content:
            if path in modes:
                raise ValueError(f'{path}: Git eol=crlf conflicts with existing LF line endings')
            expected[path] = content.replace(b'\n', b'\r\n')


def _apply(reply, previous, added):
    summary, sections = _sections(reply, previous)
    if _git('rev-parse', '--show-prefix') != b'\n':
        raise ValueError('run from the checkout root')
    targets = {normalize('NFC', name).casefold() for name in sections}
    if len(targets) != len(sections) or any(
            parent.as_posix() in targets for target in targets for parent in Path(target).parents):
        raise ValueError('conflicting file names or a file used as a directory')
    patch, modes, expected = [], {}, {}
    for name, (adding, body) in sections.items():
        if (any(ord(c) < 32 or c in '":\\' for c in name)
                or any(not part or part.endswith(('.', ' ')) or part.lower() == '.git'
                       for part in name.split('/'))):
            raise ValueError(f'unsafe path: {name!r}')
        path = Path(name)
        for p in (*reversed(path.parents[:-1]), path):
            try:
                info = p.lstat()
            except FileNotFoundError:
                continue
            if stat.S_ISLNK(info.st_mode) or (os.name == 'nt' and
                                              info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                raise ValueError(f'{name}: symlink or junction')
            if p != path and (not stat.S_ISDIR(info.st_mode) or (p / '.git').exists()):
                raise ValueError(f'{name}: parent is a file or nested repository')
        encoded = name.encode()
        a, b = b'a/' + encoded, b'b/' + encoded
        patch.append(b'diff --git ' + a + b' ' + b + b'\n')
        if adding:
            if path.exists() or not body:
                raise ValueError(f'{name}: add requires a new path and at least one + line')
            for i, line in enumerate(body, 1):
                if not line.startswith('+'):
                    raise ValueError(f'{name} line {i}: prefix added lines with +, including blanks')
            patch.append(b'new file mode 100644\n')
            a, before = b'/dev/null', b''
            after = ''.join(line[1:] + '\n' for line in body).encode()
        else:
            if not path.is_file():
                raise ValueError(f'{name}: update requires a regular file')
            modes[path] = stat.S_IMODE(path.stat().st_mode)
            if modes[path] & 0o7000:
                raise ValueError(f'{name}: special file permissions')
            before = path.read_bytes()
            after = _update(name, before, body)
        expected[path] = after
        # Git receives only locally generated headers, line counts and context.
        for line in diff_bytes(unified_diff, before.splitlines(True), after.splitlines(True), a, b):
            patch.append(line if line.endswith(b'\n') else line + b'\n\\ No newline at end of file\n')
    paths = [name.encode() for name in sections]
    _check_visible(paths)
    entries = _git('--literal-pathspecs', 'ls-files', '-v', '-z', '--', *sections)
    if any(entry and entry[:2] != b'H ' for entry in entries.split(b'\0')):
        raise ValueError('target hidden from Git review or not a normal index entry')
    changes_ignore = any(path.name.casefold() == '.gitignore' for path in expected)
    if changes_ignore:
        untracked = _git('ls-files', '--others', '--exclude-standard', '-z')
    _expect_checkout_bytes(paths, expected, modes)
    data = b''.join(patch)
    args = ('-c', 'core.autocrlf=false', '-c', 'core.eol=lf',
            'apply', '-p1', '--whitespace=nowarn', '--no-ignore-space-change')
    stats = _git(*args, '--check', '--numstat', '-z', '-', data=data)
    if [row.split(b'\t', 2)[-1] for row in stats.split(b'\0') if row] != paths:
        raise ValueError('Git could not verify every proposed file')
    try:
        _git(*args, '-', data=data, umask=0o077 if os.name != 'nt' else -1)
        for path, after in expected.items():
            if path.is_symlink() or not path.is_file() or path.read_bytes() != after:
                raise ValueError(f'{path}: contents differ from proposal')
            if os.name != 'nt' and path in modes:
                path.chmod(modes[path])
        if changes_ignore:
            _check_visible(paths + untracked.split(b'\0')[:-1])
    except (ValueError, OSError) as exc:
        raise ProposalWriteError(f'checkout may have changed: {exc}') from exc
    if added is not None:
        added.update((path.as_posix(), data) for path, data in expected.items() if path not in modes)
    return summary


def apply_proposal(reply: bytes, *, previous: bytes = b'', added=None) -> str:
    """Return the summary and optionally record verified new files after a successful write."""
    try:
        return _apply(reply, previous, added)
    except OSError as exc:
        raise ValueError(str(exc)) from exc
