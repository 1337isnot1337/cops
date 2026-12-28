"""Replay selected private context-search records. Print only numerical costs and routes.

Input JSONL contains shell (original shell text), output (retained tool text),
start/end (UTF-8 byte offsets of its literal rg command), and kind (direct/pipeline).
Never execute shell text from input. Defaults match the historical 'g' experiment.
"""
import argparse
from collections import Counter
import io
import json
from pathlib import Path
import re
import shlex
import subprocess


def summarize(rows):
    delta = [c0 + o0 - c1 - o1 for _, _, c0, c1, o0, o1, _ in rows]
    return dict(calls=len(rows), wins=sum(v > 0 for v in delta), ties=delta.count(0),
                losses=sum(v < 0 for v in delta), worst_regression=max([0, *[-v for v in delta]]),
                command=[sum(v[i] for v in rows) for i in (2, 3)],
                output=[sum(v[i] for v in rows) for i in (4, 5)], saving=sum(delta))


def emitted_blocks(packed):
    # Consume the counted literal body so header-shaped source cannot become a new block.
    lines = io.BytesIO(packed)
    path = context = b''
    width = 0
    for line in lines:
        header = line
        if context and re.fullmatch(rb'@@[1-9][0-9]*\n', line):
            header = line[:-1] + b' ' + context + b'\n'
        plain = re.fullmatch(rb'@@([1-9][0-9]*)([: ])(.+)\n', header)
        context = plain[3] if plain and plain[2] == b' ' and header == line else b''
        files = re.fullmatch(rb'@@([1-9][0-9]*)\t(.*/|.*\*\.[a-zA-Z0-9]+)\n', line)
        sparse = re.fullmatch(rb'@@([1-9][0-9]*)\t((?:.+:)?)\n', line)
        if plain or sparse or files:
            width, path = 0, b''
        if files:
            rows = [next(lines) for _ in range(int(files[1]))]
            if files[2].endswith(b'/'):
                source = [files[2] + row for row in rows]
            else:
                stem, suffix = files[2].split(b'*')
                source = []
                for row in rows:
                    name, colon, count = row[:-1].partition(b':')
                    source.append(stem + name + suffix + colon + count + b'\n')
            yield b''.join(source), line + b''.join(rows)
            continue
        if plain:
            rows = [next(lines) for _ in range(int(plain[1]))]
            source = []
            for row in rows:
                if plain[2] == b':':
                    source.append(plain[3] + b':' + row)
                elif row == b'\n':
                    source.append(b'--\n')
                else:
                    prefix = b'' if row.startswith((b':', b'-')) else b'-'
                    source.append(plain[3] + prefix + row)
            yield b''.join(source), line + b''.join(rows)
            continue
        if sparse:
            source, rows, previous = [], [], 0
            prefix, left = b'', 0
            while len(source) < int(sparse[1]):
                row = next(lines)
                rows.append(row)
                if row.startswith(b'*'):
                    rule = re.fullmatch(rb'\*([1-9][0-9]*)\t([\t -~]{1,128})\*\n', row)
                    if (left or not rule or b'*' in rule[2] or
                            not 4 <= int(rule[1]) <= int(sparse[1]) - len(source)):
                        raise ValueError('invalid code prefix')
                    prefix, left = rule[2], int(rule[1])
                    row = next(lines)
                    rows.append(row)
                numbers, body = row.split(b':', 1)
                if left:
                    if b',' in numbers:
                        raise ValueError('multiple hits on a prefixed row')
                    body = prefix + body
                    left -= 1
                for number in numbers.split(b','):
                    previous = int(number) if number else previous + 1
                    source.append(sparse[2] + str(previous).encode() + b':' + body)
            yield b''.join(source), line + b''.join(rows)
            continue
        header = line
        centered = re.fullmatch(rb'@@([1-9][0-9,-]*)(?:\xc2\xb1([1-9][0-9]*))?((?:\t.*)?\n)', line)
        if centered and (centered[2] or width):
            numbers = centered[1]
            width = int(centered[2] or width)
            first = int(numbers.split(b',')[0].split(b'-')[0]) - width
            last = int(numbers.split(b',')[-1].split(b'-')[-1]) + width
            header = b'@@%d-%d:' % (first, last) + numbers + centered[3]
        elif line != b'--\n':
            width = 0
        h = re.fullmatch(rb'@@([1-9][0-9]*)-([1-9][0-9]*):([*=]|[0-9,-]*)(?:\t(.*))?\n', header)
        if h is None:
            if line != b'--\n':
                path = b''
            continue
        if h[4] is not None:
            path = h[4]
        first, last = int(h[1]), int(h[2])
        if h[3] == b'=':
            body = next(lines)
            if not first < last < first + 64 or not body.endswith(b'\n'):
                raise ValueError('invalid repeated hit range')
            prefix = path + b':' if path else b''
            yield b''.join(prefix + b'%d:' % i + body for i in range(first, last + 1)), line + body
            continue
        matches = set()
        if h[3] not in (b'', b'*'):
            for part in h[3].split(b','):
                start, _, end = part.partition(b'-')
                a, b = int(start), int(end or start)
                if not first <= a <= b <= last or b - a >= 64:
                    raise ValueError('hit range outside context block')
                matches.update(range(a, b + 1))
        source, emitted = [], [line]
        for i in range(first, last + 1):
            body = next(lines)
            sep = b':' if h[3] == b'*' or i in matches else b'-'
            source.append((path + sep if path else b'') + str(i).encode() + sep + body)
            emitted.append(body)
        yield b''.join(source), b''.join(emitted)


def replay(records, binary):
    import tiktoken
    enc = tiktoken.get_encoding('o200k_base')

    def count(value):
        return len(enc.encode_ordinary(value.decode() if isinstance(value, bytes) else value))

    block_counts = Counter()
    rows = []
    for i, record in enumerate(records, 1):
        script, route = record['shell'], record['kind']
        raw = record['output'].encode()
        old = script.encode()
        start, end = record['start'], record['end']
        assert old[start:end].split(maxsplit=1)[0] == b'rg'
        if route == 'direct':
            compact_call = (old[:start] + b'g' + old[start + 2:]).decode()
        elif route == 'pipeline':
            compact_call = 'g --exec bash -c ' + shlex.quote(script)
        else:
            raise ValueError('unknown selection route')
        compact = subprocess.check_output([binary, '--pack'], input=raw)
        assert subprocess.check_output([binary, '--unpack'], input=compact) == raw
        args = shlex.split(old[start:end].decode())
        flags = args[:args.index('--')] if '--' in args else args
        numbered = any(a == '--line-number' or re.fullmatch('-[A-Za-z]*n[A-Za-z]*', a) for a in flags)
        rows.append([i, route, count(script), count(compact_call), count(raw), count(compact), numbered])
        for original, packed in emitted_blocks(compact):
            diff = count(original) - count(packed)
            block_counts['wins' if diff > 0 else 'losses' if diff < 0 else 'ties'] += 1
            block_counts['worst_regression'] = max(block_counts['worst_regression'], -diff)

    return dict(rows=rows, totals=summarize(rows), blocks=dict(block_counts))


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('private_records', type=Path)
    ap.add_argument('binary', type=Path)
    args = ap.parse_args()
    with args.private_records.open() as src:
        result = replay((json.loads(line) for line in src), args.binary.resolve(strict=True))
    print(json.dumps(result, separators=(',', ':')))
