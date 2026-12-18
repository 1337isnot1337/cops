"""One Bash call per arm on Linux, with complete output. Needs Git history, rg and jq.
Run python benchmarks/mixed_reads.py [--check]. Costs exclude fixture setup,
grading, prompts and tool framing. Only the four input files are materialized.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile

from workflow_tokens import ENCODINGS, ROOT, measure, tokenizers


REV = '9906db825356ad3cedf08c8dce043b5d8d439a38'


def fixture(tmp):
    root = tmp / 'inputs'
    root.mkdir()
    for number in ('10', '11', '51', '116'):
        (tmp / number).symlink_to(ROOT / 'cops.py')
    objects = subprocess.check_output(
        ['git', 'rev-parse', '--path-format=absolute', '--git-path', 'objects'], cwd=ROOT, text=True)
    env = dict(PATH=f"{tmp}:{os.environ['PATH']}", HOME=str(tmp), TMPDIR=str(tmp),
               LC_ALL='C', GIT_CONFIG_NOSYSTEM='1', PYTHONDONTWRITEBYTECODE='1',
               GIT_ALTERNATE_OBJECT_DIRECTORIES=objects.strip())

    def git(*args):
        return subprocess.check_output(['git', *args], cwd=root, env=env, text=True)

    git('init', '-q', '--template=', '--object-format=sha1', '-b', 'main')
    git('config', 'core.abbrev', '7')
    git('update-ref', 'HEAD', REV)
    git('restore', '--source=HEAD', '--staged', '--worktree', 'Makefile', 'pyproject.toml',
        'benchmarks/workloads.md', 'benchmarks/results/scale.jsonl')
    return root, env


def cases(root):
    # Release check: path status, two recent changes, version line and build defaults.
    history = ('9906db8 Measure one-line recovery and prepare COPS 0.14.1\n'
               '262e8fc Prepare COPS 0.14.0 and document new commands and portable downloads\n')
    version = '7:version = "0.14.1"\n'
    defaults = 'CC ?= cc\nCPPFLAGS ?=\nCFLAGS ?= -O2\nBINDIR ?= $(HOME)/.local/bin\n'
    yield 'release', root, {
        'shell': ('git status -s pyproject.toml;git log -2 --oneline pyproject.toml;'
                  'rg -n version pyproject.toml;head -4 Makefile', history + version + defaults),
        'cops': ('51 -l2 -g pyproject.toml;10 version pyproject.toml;11 Makefile 1 4',
                 'paths ["pyproject.toml"]\nmain@9906db82 clean\n' + history + version + defaults),
        'compact': ('51 -q -l2 -g pyproject.toml;10 version pyproject.toml;11 Makefile 1 4',
                    'clean\n' + history + version + defaults),
    }

    # Find the methodology and compare wall times for every scale case.
    bench = root / 'benchmarks'
    method = ''.join(f'{n}:{line}' for n, line in enumerate(
        (bench / 'workloads.md').read_text().splitlines(True), 1) if 'scale runs' in line)
    rows = [json.loads(line) for line in (bench / 'results/scale.jsonl').read_text().splitlines()]
    times = ''.join(f"{r['case']}\t{r['before']['wall_ms']}\t{r['after']['wall_ms']}\n" for r in rows)
    yield 'scale', bench, {
        'shell': ("rg -n 'scale runs' workloads.md;jq -r '[.case,.before.wall_ms,.after.wall_ms]|@tsv' "
                  "results/scale.jsonl", method + times),
        'cops': ("10 'scale runs' workloads.md;116 results/scale.jsonl case before.wall_ms after.wall_ms",
                 method + 'case\tbefore.wall_ms\tafter.wall_ms\n' + times),
        'compact': ("10 'scale runs' workloads.md;116 -b results/scale.jsonl case before.wall_ms after.wall_ms",
                    method + times),
    }

    # Control: same two short reads without any repository metadata.
    yield 'defaults', root, {
        'shell': ('rg -n version pyproject.toml;head -4 Makefile', version + defaults),
        'cops': ('10 version pyproject.toml;11 Makefile 1 4', version + defaults),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    check = parser.parse_args().check
    encoders = {} if check else tokenizers()
    if not check and set(encoders) != set(ENCODINGS):
        parser.error('install tiktoken and cache both encodings or pass --check')
    report = {}
    with tempfile.TemporaryDirectory() as directory:
        root, env = fixture(Path(directory))
        for name, cwd, arms in cases(root):
            report[name] = {}
            for arm, (command, expected) in arms.items():
                result = subprocess.run(['bash', '-eo', 'pipefail', '-c', command], env=env, cwd=cwd, timeout=30,
                                        check=True, capture_output=True, text=True)
                if result.stderr or result.stdout != expected:
                    raise ValueError(f'unexpected response to {command}: {result.stdout!r} {result.stderr!r}')
                record = dict(command=command, stdout=result.stdout, stderr=result.stderr)
                report[name][arm] = dict(call=command, **measure([record], encoders))
            task = report[name]
            for encoding in encoders:
                if 'compact' in task and task['compact'][encoding]['total'] >= task['cops'][encoding]['total']:
                    raise ValueError(f'{name}: compact flags no longer save tokens with {encoding}')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
