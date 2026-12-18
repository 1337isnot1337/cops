"""Price getting names and nearby source when only the search term is known."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile

from command_previews import run
from scoped_queries import REV
from workflow_tokens import ENCODINGS, ROOT, tokenizers


QUERIES = [('reads', 'per_file'), ('lookup', 'skip_line_blocks'), ('review', 'hunk'),
           ('github_reads', 'api_paths'), ('review', 'errors')]


def query(folder, module, term, encoders):
    path = f'src/cops_{module}.py'
    data = subprocess.check_output(['git', 'show', f'{REV}:{path}'], cwd=ROOT)
    (folder / path).write_bytes(data)
    source = data.decode('utf-8').splitlines()
    hits = {i for i, line in enumerate(source, 1) if term in line}
    first, locations = run(f'10 -Sl {term} {path}', encoders, cwd=folder)
    names, headers, wanted, seen = [], [], [], set()
    for row in locations.splitlines():
        label, name = row.split(' ')
        span, numbers = label.split(':')
        start, end = map(int, span.split('-'))
        matches = set(map(int, numbers.split(',')))
        if seen & matches or not all(start <= i <= end for i in matches):
            raise ValueError('duplicate or out-of-range matches')
        seen.update(matches)
        names.append(name)
        headers.append(f'{span} {name}')
        wanted.extend(source[i - 1] for i in range(start, end + 1)
                      if any(abs(i - n) <= 1 for n in matches))
    if seen != hits:
        raise ValueError(f'wrong matches for {term}')
    second, answer = run(f"29 -C1 -e {term} {','.join(names)} {path}", encoders, cwd=folder)
    rows = [line for line in answer.splitlines() if not line.startswith('@@')]
    if [line for line in rows if line in headers] != headers or [line for line in rows if line not in headers] != wanted:
        raise ValueError(f'wrong source for {term}')
    combined, _ = run(f'10 -SC1 {term} {path}', encoders, answer, cwd=folder)
    plain, _ = run(f'10 -C1 {term} {path}', encoders, cwd=folder)
    return dict(term=term, hits=len(hits), source_lines=len(wanted),
                calls=[r['call'] for r in (first, second, combined, plain)],
                costs={key: dict(discover_then_focus=first[key]['total'] + second[key]['total'],
                                 scoped=combined[key]['total'], context_only=plain[key]['total'])
                       for key in ('utf8_bytes', *encoders)})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='run answer checks without tokenizers')
    check = parser.parse_args().check
    encoders = {} if check else tokenizers()
    if not check and set(encoders) != set(ENCODINGS):
        parser.error('cache both tiktoken encodings or pass --check')
    os.environ.update(COPS_SOURCE_CACHE='0', GIT_NO_LAZY_FETCH='1', GIT_NO_REPLACE_OBJECTS='1')
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        (folder / 'src').mkdir()
        cases = [query(folder, module, term, encoders) for module, term in QUERIES]
    totals = {key: {arm: sum(row['costs'][key][arm] for row in cases)
                    for arm in cases[0]['costs'][key]} for key in cases[0]['costs']}
    for key in encoders:
        if totals[key]['scoped'] >= totals[key]['discover_then_focus']:
            raise ValueError(f'{key}: expected one scoped search to cost less')
    print(json.dumps(dict(revision=REV, totals=totals, cases=cases), indent=2))


if __name__ == '__main__':
    main()
