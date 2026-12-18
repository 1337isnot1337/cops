"""Check scoped source queries on COPS v0.14.2 with Git history, Bash, awk and rg."""
import argparse
import ast
import json
import os
from pathlib import Path
import shlex
import subprocess
import tempfile

from command_previews import run
from workflow_tokens import ENCODINGS, ROOT, measure, tokenizers


REV = 'ed79a2c1c856d3e72dc494f63eff919c1c777c30'
CASES = {
    'windows': ('lookup', 'read_windows,windows', 'limit|gaps|skip'),
    'review': ('review', 'review', 'errors|partial|return'),
    'paths': ('github_reads', 'repo_contents,api_paths', 'limit|total|skip'),
    'short': ('lookup', 'display', 'isprintable'),
}


def query(root, encoders, module, names, pattern):
    path = f'src/cops_{module}.py'
    source = root / path
    if not source.exists():
        source.write_bytes(subprocess.check_output(['git', 'show', f'{REV}:{path}'], cwd=ROOT, timeout=15))
    data = source.read_text(encoding='utf-8')
    lines = [''] + data.splitlines()
    requested = names.split(',')
    nodes = [n for n in ast.parse(data).body if isinstance(n, ast.FunctionDef) and n.name in requested]
    if sorted(n.name for n in nodes) != sorted(requested):
        raise ValueError(f'expected one definition per name in {path}')

    # All four patterns are unions of literal substrings. Check each line without a regex.
    hits = [i for i, line in enumerate(lines) if any(term in line for term in pattern.split('|'))]
    numbered = {i: f'{i}:{line}\n' for i, line in enumerate(lines)}
    selected, headers, focused, locations, context = [], [], [], [], []
    for node in nodes:
        header = f'{node.lineno}-{node.end_lineno} {node.name}\n'
        headers.append(header)
        focused.append(header)  # windows has no matching lines and still needs a header.
        group = [i for i in hits if node.lineno <= i <= node.end_lineno]
        selected.extend(group)
        focused.extend(numbered[i] for i in group)
        locations.append(header.rstrip() + ':' + ','.join(map(str, group)) + '\n')
        context.append(header)
        # Scan the definition independently for consecutive runs of neighbors.
        included = [i for i in range(node.lineno, node.end_lineno + 1) if any(abs(i - j) <= 1 for j in group)]
        while included:
            start = included[0]
            size = next((n for n, pos in enumerate(included) if pos != start + n), len(included))
            block, included = included[:size], included[size:]
            label = ','.join(str(i) for i in block if i in group)
            context.append(f'@@{start}-{block[-1]}:{label}\n')
            context.extend(lines[i] + '\n' for i in block)

    def check(*calls):
        steps = []
        for command, expected in calls:
            _, reply = run(command, {}, expected, cwd=root)
            steps.append(dict(command=command, stdout=reply, stderr=''))
        return dict(calls=[cmd for cmd, _ in calls], **measure(steps, encoders))

    def rows(numbers):
        return ''.join(numbered[i] for i in numbers)

    # These awk expressions assume undecorated, top-level Python functions.
    target = '(' + names.replace(',', '|') + ')' if ',' in names else names
    start = "awk '/^def /{s=/^def " + target + r"\(/}s&&/"
    end = "/{print NR\":\"$0}' " + path
    with_headers = sorted(set(selected).union(n.lineno for n in nodes))
    terms = shlex.quote(pattern) + ' ' + path
    return dict(
        awk=check((start + pattern + end, rows(selected))),
        awk_headers=check((start + '^def |' + pattern + end, rows(with_headers))),
        rg=check(('rg -n ' + terms, rows(hits))),
        match=check((('10 ' if len(hits) <= 20 else '10 -n999 ') + terms, rows(hits))),
        ranges=check((f'29 -lr0 {names} {path}', ''.join(headers)),
                     ('10 -ln999 ' + terms, path + ':' + ','.join(map(str, hits)) + '\n'),
                     (f"114 -b {path}:" + ','.join(map(str, selected)), ''.join(lines[i] + '\n' for i in selected))),
        grep=check((f'29 -e {shlex.quote(pattern)} {names} {path}', ''.join(focused))),
        locations=check((f'29 -le {shlex.quote(pattern)} {names} {path}', ''.join(locations))),
        context=check((f'29 -C1 -e {shlex.quote(pattern)} {names} {path}', ''.join(context))))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='validate answers without tiktoken')
    check = parser.parse_args().check
    encoders = {} if check else tokenizers()
    if not check and set(encoders) != set(ENCODINGS):
        parser.error('cache both tiktoken encodings or pass --check')
    os.environ.update(GIT_NO_LAZY_FETCH='1', GIT_NO_REPLACE_OBJECTS='1', COPS_SOURCE_CACHE='0',
                      LC_ALL='C', RIPGREP_CONFIG_PATH=os.devnull)
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        (root / 'src').mkdir()
        cases = {key: query(root, encoders, *args) for key, args in CASES.items()}
    totals = {unit: {method: sum(case[method][unit]['total'] for case in cases.values())
                     for method in cases['short']} for unit in ('utf8_bytes', *encoders)}
    for unit in encoders:
        cost = totals[unit]
        if 100 * cost['grep'] > 65 * cost['ranges'] or cost['locations'] >= cost['grep']:
            raise ValueError(f'{unit}: scoped matches exceeded the regression budget')
    print(json.dumps(dict(revision=REV, totals=totals, cases=cases), indent=2))


if __name__ == '__main__':
    main()
