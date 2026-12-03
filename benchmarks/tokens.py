"""Run with Python and tiktoken. Production commands use only the standard library."""
import contextlib
from datetime import datetime, timezone
import io
import json
import os
from pathlib import Path
import shlex
import sys
import tempfile
from unittest.mock import patch

import tiktoken

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cops
from cops_codes import COMMANDS, JSON_OFFSET


def output(line):
    words = shlex.split(line)
    argv = words[1:] if words[0] == 'cops' else words
    stdout, stderr = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        status = cops.main(argv)
    return status, stdout.getvalue(), stderr.getvalue()


cases = [
    ('cops job watch job.json --until terminal --timeout 300 --json', '502 job.json'),
    ('cops job watch job.json --json', '502 job.json'),
    ('cops json get job.json status --json', '503 job.json status'),
    ('cops fs size note.md', '124 note.md'),
    ('cops text headings note.md', '110 note.md'),
    ('cops lines note.md 1 2', '11 note.md 1 2'),
    ('cops json get job.json missing', '3 job.json missing'),
]
with tempfile.TemporaryDirectory() as tmp, contextlib.chdir(tmp):
    Path('job.json').write_text('{"status":"done"}')
    Path('note.md').write_text('# Notes\n\ncontents\n')
    os.utime('job.json', (1000, 1000))
    with patch.object(cops, 'datetime', wraps=datetime) as clock, patch.object(cops.time, 'time', return_value=2000):
        clock.now.return_value = datetime.fromtimestamp(2000, timezone.utc)
        for old, new in cases:
            original = output(old)
            assert original[0] == (1 if 'missing' in old else 0), original
            assert original == output(new), (old, new)

for name in ('o200k_base', 'cl100k_base'):
    enc = tiktoken.get_encoding(name)
    def count(s):
        return len(enc.encode(s))
    def envelope(s):
        return json.dumps({'cmd': s}, separators=(',', ':'))
    for number, words in COMMANDS.items():
        for offset in (0, JSON_OFFSET):
            original = shlex.join(['cops', *words, *(['--json'] if offset else [])])
            short = str(number + offset)
            assert count(short) == 1
            assert count(envelope(short)) < count(envelope(original)), (name, short, original)
    print(f'{name}: {len(COMMANDS) * 2} one-token triggers; {len(cases)} equivalent calls')
    for old, new in cases:
        assert count(new) < count(old) and count(envelope(new)) < count(envelope(old))
        print(f'  {count(old):2} -> {count(new):2}  {new}')
