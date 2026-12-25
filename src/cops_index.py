"""Bounded, disposable declaration locations in a private runtime directory."""
from _imp import extension_suffixes
import os
import stat
import sys
try:
    # Avoid loading all of OpenSSL for a short-lived parser on CPython.
    from _sha2 import sha256
except ImportError:
    from hashlib import sha256

# Small records share a slot. At most 256 x 8 KiB, no eviction pass.
SLOT = 8192
ROW_LIMIT = 32768
COMPACT_LIMIT = 98304
COMPACT_ROWS = 4096
COMPACT_MIN = 16384
HEADER_LIMIT = 64
DIRECTORY = 'cops-spans-v6-' + str(sys.implementation.cache_tag)
PARSER_CORE = 'tree_sitter/_binding' + extension_suffixes()[0]


def parser_identity(lang):
    # A source file can parse differently under another grammar or after an
    # installer swap. Require both the core and the language library to exist.
    root = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), 'build', 'grammars')
    core = os.stat(os.path.join(root, PARSER_CORE))
    package = 'tree_sitter_' + ('typescript' if lang == 'tsx' else lang)
    binding = os.path.join(root, package, '_binding.abi3.so')
    try:
        parser = os.stat(binding + '.zst')
    except FileNotFoundError:
        parser = os.stat(binding)
    tag = f'{lang}:{core.st_ino}:{core.st_ctime_ns}:{parser.st_ino}:{parser.st_ctime_ns}'
    return tag.encode()


def cache_directory():
    root = os.environ.get('XDG_RUNTIME_DIR')
    if (os.name != 'posix' or not root or not os.path.isabs(root) or os.environ.get('COPS_SOURCE_CACHE') == '0'
            or sys.warnoptions or os.environ.get('PYTHONINTMAXSTRDIGITS')):
        return None
    directory = os.path.join(root, DIRECTORY)
    try:
        if not private_directory(root):
            return None
        try:
            os.mkdir(directory, 0o700)
        except FileExistsError:
            pass
        return directory if private_directory(directory) else None
    except OSError:
        return None


class Batch:
    """Read each slot once per query and replace only modified slots."""
    def __init__(self, filters=()):
        self.directory = cache_directory()
        # Dots in qualified names can come from the parser rather than the file.
        self.literals = () if any('.' in term for term in filters) else filters
        self.slots = {}
        self.dirty = set()
        self.parsers = {}
        self.checked = set()

    def parser(self, lang):
        if lang not in self.parsers:
            self.parsers[lang] = parser_identity(lang)
        return self.parsers[lang]

    def current(self, path):
        if path not in self.slots:
            self.slots[path] = read_slot(path)
        return self.slots[path]

    def flush(self):
        for path in self.dirty:
            store(path, self.slots[path])
        self.slots.clear()
        self.dirty.clear()


def location(data, lang='python', batch=None):
    directory = batch.directory if batch else cache_directory()
    if not directory or len(data) > 4 * 1024 * 1024:
        return None
    try:
        key = sha256(data).digest()
        if lang != 'python':
            # A .h lookup depends on both grammars, even if a .c file
            # with the same bytes already has a cached result.
            grammars = ('c', 'cpp') if lang == 'header' else (lang,)
            for grammar in grammars:
                tag = batch.parser(grammar) if batch else parser_identity(grammar)
                key = sha256(key + tag).digest()
        path = os.path.join(directory, key[:1].hex())
        return path, key, batch.current(path) if batch else read_slot(path), batch
    except OSError:
        return None


def symbol_location(slot, name):
    """A complete answer for one selector in the same bounded slot.

    Full-document keys always begin with their slot number. Flip that
    byte to keep partial answers out of outline and reference lookups.
    A bare Python selector is exact (27), '?' marks a casefolded outline
    substring (28), ':' a qualified suffix with references off (29),
    '=' a Python index including module assignments (29),
    '!tests' the indexed Python functions without classes (52), and
    '@' the exact sorted line ranges for a scope query (10, 51, 114).
    None of these prefixes can appear in a Python identifier.
    """
    path, key, current, batch = slot
    digest = sha256(key + name.encode()).digest()
    return path, bytes([key[0] ^ 128]) + digest[1:], current, batch


def private_directory(path):
    st = os.lstat(path)
    return stat.S_ISDIR(st.st_mode) and st.st_uid == os.getuid() and not st.st_mode & 0o077


def read_slot(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return b''
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
            raise PermissionError(path)
        return os.read(fd, SLOT) if st.st_size <= SLOT else b''
    finally:
        os.close(fd)


def entries(data):
    # Little-endian size (including itself), key, coordinate rows, SHA256(key + rows).
    start = 0
    while start + 66 <= len(data):
        size = int.from_bytes(data[start:start + 2], 'little')
        if size < 66 or start + size > len(data):
            break
        yield data[start:start + size]
        start += size


def compact_location(location):
    # Keep the same digest in a different slot, distinct from both full
    # (first key byte == slot) and per-query (slot ^ 128) entries.
    path, key, _, batch = location
    path = path[:-2] + f'{key[0] ^ 64:02x}'
    try:
        return path, key, batch.current(path) if batch else read_slot(path), batch
    except OSError:
        return None


def read(location, line_count, *, compact=b''):
    if compact:
        location = compact_location(location)
        if not location:
            return None
    _, key, data, _ = location
    # A cold batch adds many short records to the same slots. A cheap byte
    # search rules out an absent key without walking every older entry.
    pos = data.find(key) - 2
    if pos < 0:
        return None
    # Hop over sizes without copying older entries. A damaged one must stay a
    # miss, as in the native reader, so the next write rebuilds the slot.
    start = 0
    while start < pos:
        size = data[start] | data[start + 1] << 8
        if size < 66:
            return None
        start += size
    size = data[pos] | data[pos + 1] << 8
    if start != pos or size < 66 or pos + size > len(data):
        return None
    entry = data[pos:pos + size]
    try:
        if entry[-32:] != sha256(entry[2:-32]).digest():
            return None
        body = entry[34:-32]
        if body.startswith(b'\0'):
            import zlib
            stream = zlib.decompressobj()
            limit = COMPACT_LIMIT if compact else ROW_LIMIT
            try:
                body = stream.decompress(body[1:], limit + 1)
            except zlib.error:
                return None
            if not stream.eof or stream.unused_data or len(body) > limit:
                return None
        if compact:
            if not body.startswith(b'^'):
                return None
            body = body[1:]
        previous = cursor = 0
        records = []
        for row in body.splitlines():
            first, length, name, *header = row.split(b' ', 3)
            a = int(first)
            if compact:
                if a < 1 or len(records) == COMPACT_ROWS:
                    return None
                previous = a = previous + a - 1
                if b'@' in name:
                    prefix, _, delta = name.partition(b'@')
                    if not 4 <= len(delta) <= 63 or not delta.isdigit() or not (gap := int(delta)):
                        return None
                    start = cursor + gap - 1
                    cursor = start + 1 + len(delta)
                    if cursor > len(compact):
                        return None
                    name = prefix + compact[start:cursor]
            name = name.decode()
            b = a + int(length) - 1
            # Most names are plain identifiers. Only split qualified or $ names.
            if not 1 <= a <= b <= line_count or not (
                    name.isidentifier() or all(map(str.isidentifier, name.replace('$', '_').split('.')))):
                return None
            records.append((name, a, b, header[0] if header else None))
        return records
    except ValueError:
        return None


def read_header(coords, lines, start, end):
    quotes = coords.startswith(b'!')
    parts = []
    for part in coords.removeprefix(b'!').split(b','):
        space = part.startswith(b'+')
        n, pos, length = map(int, part.removeprefix(b'+').split(b':'))
        if not start <= n <= end or pos < 0 or length < 0:
            raise ValueError
        line = lines[n - 1].encode()
        if pos + length > len(line):
            raise ValueError
        if space:
            parts.append(' ')
        parts.append(line[pos:pos + length].decode())
    text = ''.join(parts)
    return text.replace('"', "'") if quotes else text


def symbols(records, lines, wanted, match):
    """After a partial native miss, reuse other files in this read. Recover
    signatures only from checked coordinates in the current source bytes."""
    result = []
    for name, start, end, header in records:
        if header == b'v':
            result.append(dict(name=name, kind='assignment', start=start, end=end, signature=name + ' ='))
            continue
        if (wanted is not None and name.rsplit('.', 1)[-1] not in wanted
                or match and match not in name.casefold()):
            result.append(dict(name=name, start=start, end=end))
            continue
        if not header or header[:1] not in (b'a', b'f', b'c', b'm', b't'):
            return None
        try:
            tag = header[:1]
            signature = read_header(header[1:], lines, start, end)
        except ValueError:
            return None
        kind = 'type' if tag == b't' else 'class' if tag == b'c' else 'function'
        if tag not in (b'm', b't'):
            prefix = 'class ' if tag == b'c' else 'async ' if tag == b'a' else ''
            signature = prefix + name + signature
        result.append(dict(name=name, kind=kind, start=start, end=end, signature=signature))
    return sorted(result, key=lambda item: item['start'])


def header_parts(text, lines, start, end):
    """Find a bounded sequence of source slices for a normalized signature.
    Only keep coordinates that reproduce the parser's exact output."""
    if not 0 < len(text) <= 2048:
        return ''
    for quotes in (False, True):
        if quotes and ("'" not in text or '"' in text):
            break
        parts = []
        matched = 0
        for n in range(start, end + 1):
            line = lines[n - 1][:4096]
            if quotes:
                line = line.replace('"', "'")
            pos = 0
            while len(parts) < HEADER_LIMIT and matched < len(text):
                space = text[matched] == ' '
                i = matched + space
                if i == len(text):
                    break
                col = line.find(text[i], pos)
                if col < 0:
                    break
                pos = col + 1
                matched = i + 1
                while pos < len(line) and matched < len(text) and line[pos] == text[matched]:
                    pos += 1
                    matched += 1
                prefix = '+' if space else ''
                parts.append(f'{prefix}{n}:{len(line[:col].encode())}:{len(line[col:pos].encode())}')
                if matched == len(text):
                    coords = ('!' if quotes else '') + ','.join(parts)
                    if read_header(coords.encode(), lines, start, end) == text:
                        return coords
                    break
    return ''


def header_span(item, lines, python):
    """Verified slices of this file, never the signature itself."""
    if item.get('kind') == 'assignment':
        return ' v'
    text = item.get('signature')
    if not text:
        return ''
    kind = 't' if item['kind'] == 'type' else 'm'
    if python:
        prefix = 'class ' if text.startswith('class ') else 'async ' if text.startswith('async ') else ''
        kind = 'c' if prefix == 'class ' else 'a' if prefix else 'f'
        text = text[len(prefix) + len(item['name']):]
    start = item['start']
    end = min(item['end'], start + HEADER_LIMIT - 1)
    # The AST formatter normally uses single quotes for string defaults.
    # Replacing ASCII quotes preserves both offsets and byte lengths.
    quotes = python and "'" in text and '"' not in text
    for i in range(start - 1, end):
        line = lines[i]
        column = line.find(text)
        marker = ''
        if column < 0 and quotes and '"' in line:
            column = line.replace('"', "'").find(text)
            marker = '!'
        if column >= 0:
            return f" {kind}{marker}{i + 1}:{len(line[:column].encode())}:{len(text.encode())}"
    coords = header_parts(text, lines, start, end)
    return f' {kind}{coords}' if coords else ''


def oversize(records):
    # Even single-digit starts and lengths take five bytes with separators.
    # Skip this estimate on small lists. write() still enforces the exact cap.
    return len(records) > 512 and sum(5 + len(row[0]) for row in records) > ROW_LIMIT


def write_compact(location, records, data):
    """Share Python locations across filters when headers no longer fit.

    A relative start repeats for equally spaced declarations. Add one to
    keep fields positive even when two declarations share a source line.
    """
    if not 512 < len(records) <= COMPACT_ROWS:
        return
    body = bytearray(b'^')
    previous = cursor = 0
    for name, start, end, _ in sorted(records, key=lambda row: row[1]):
        # Reference a matching spelling in the hashed source. Pad its
        # relative offset to the token width for in-place native decoding.
        prefix, dot, token = name.rpartition('.')
        if 5 <= len(token) <= 64 and token.isascii():
            pos = data.find(token.encode(), cursor, cursor + 9999)
            if pos >= 0:
                name = prefix + dot + '@' + str(pos - cursor + 1).zfill(len(token) - 1)
                cursor = pos + len(token)
        body.extend(f'{start - previous + 1} {end - start + 1} {name}\n'.encode())
        if len(body) > COMPACT_LIMIT:
            return
        previous = start
    import zlib
    packed = b'\0' + zlib.compress(body, 1)
    if len(packed) <= SLOT - 66:
        dest = compact_location(location)
        if dest:
            put(dest, packed)


def write(location, records, previous=None, *, hints=()):
    """Return whether the entire list can be represented in this slot."""
    # No paths, source text, signatures, default arguments or serialized ASTs.
    rows = []
    required = 0
    for name, start, end, header in records:
        if not name.isidentifier() and not all(part.isidentifier() for part in name.replace('$', '_').split('.')):
            return False
        # Lengths are usually short and repeat across adjacent declarations.
        row = f'{start} {end - start + 1} {name}'.encode()
        hint = header.encode()
        # A different filter may have verified another header in this file.
        # Reuse only coordinates from the same key and declaration.
        if not hint and previous and len(rows) < len(previous):
            prior = previous[len(rows)]
            if prior[3] and prior[:3] == (name, start, end):
                hint = b' ' + prior[3]
        # This type marker is mandatory even when signature hints do not fit.
        if hint == b' v':
            row, hint = row + hint, b''
        required += len(row) + 1
        if required > ROW_LIMIT:
            return False
        rows.append((row, hint))

    # Optional coordinates for a body lookup cost time to compute. Reserve
    # every name and range before taking any from the priority iterator.
    remaining = ROW_LIMIT - required
    for index, header in hints:
        if len(header) > remaining:
            break
        if header:
            rows[index] = (rows[index][0], header.encode())
            remaining -= len(header)

    # Optional header coordinates never evict a useful declaration list.
    def encode(budget):
        body = bytearray()
        for row, header in rows:
            body.extend(row)
            if len(header) <= budget:
                body.extend(header)
                budget -= len(header)
            body.append(10)
        return body

    body = encode(ROW_LIMIT - required)
    if len(body) > 2048:
        import zlib
        packed = b'\0' + zlib.compress(body, 1)
        if len(packed) < len(body):
            body = packed
        if len(body) > SLOT - 66:
            budget = SLOT - 66 - required
            if budget >= 0:
                body = encode(budget)
            else:
                # Large lists can still fit compressed without header hints.
                if not any(hint for _, hint in rows):
                    return False
                body = b'\0' + zlib.compress(encode(0), 1)
                if len(body) > SLOT - 66:
                    return False
    return put(location, body)


def put(location, body):
    path, key, current, batch = location
    content = key + body
    record = (len(body) + 66).to_bytes(2, 'little') + content + sha256(content).digest()
    if len(record) + len(current) <= SLOT and key not in current:
        payload = record + current
    else:
        payload = bytearray(record)
        for older in entries(current):
            if older == record:
                return True
            if older[2:34] != key and len(payload) + len(older) <= SLOT:
                payload.extend(older)
    if batch:
        batch.slots[path] = payload
        batch.dirty.add(path)
    else:
        store(path, payload)
    return True


def store(path, payload):
    try:
        tmp = path + '.' + os.urandom(8).hex()
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            try:
                if os.write(fd, payload) != len(payload):
                    raise OSError('short index write')
            finally:
                os.close(fd)
            os.replace(tmp, path)
        except BaseException:
            os.unlink(tmp)
            raise
    except OSError:
        pass
