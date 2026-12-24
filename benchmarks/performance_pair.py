"""Compare fresh COPS processes, alternating versions on identical inputs.

Pass built checkout paths. Compile benchmarks/resource_run.c with cc -O2 for
--measure. Stop on any disagreement in status, stdout or stderr before
reporting per-case samples in microseconds and maximum resident KiB (Linux).
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shlex
import shutil
from statistics import median, quantiles
import subprocess
import sys
import tempfile


def builds(roots):
    """Reject stale native targets and record the exact code used, including uncommitted changes."""
    result = {}
    for label, root in zip(('before', 'after'), roots):
        targets = ['build/cops', 'build/cops-read']
        if subprocess.run(['make', '-q', *targets], cwd=root).returncode:
            raise ValueError(f'run make {" ".join(targets)} in {root} before comparing')
        subprocess.run(['sha256sum', '--status', '-c', 'build/cops.o.sha256', 'build/cops.sha256'],
                       cwd=root, check=True)
        source = hashlib.sha256()
        for pattern in ('Makefile', 'cops.py', 'src/*.py', 'native/*.py', 'native/*.inc', 'native/*.h', 'native/*.c'):
            for path in sorted(root.glob(pattern)):
                source.update(str(path.relative_to(root)).encode() + b'\0' + hashlib.sha256(path.read_bytes()).digest())
        result[label] = dict(source_sha256=source.hexdigest(),
                             binaries={t: hashlib.sha256((root / t).read_bytes()).hexdigest() for t in targets},
                             flags={t: (root / (t + '.flags')).read_text().strip() for t in targets},
                             native_ids=subprocess.check_output([root / targets[0], '--native-ids'], text=True).split())
    if result['before']['flags'] != result['after']['flags']:
        raise ValueError('build flags differ')
    return result


def benchmark_env(home):
    """Confine Git writes and client state to the disposable fixture."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(('GIT_', 'COPS_', '_COPS_', 'XDG_'))}
    env.update(HOME=str(home), GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull, NO_COLOR='1')
    return env


def fixtures(root, before):
    for folder in ('src', 'tests', 'native'):
        dest = root / folder
        dest.mkdir()
        for path in (before / folder).iterdir():
            if path.suffix in ('.py', '.c', '.inc'):
                shutil.copyfile(path, dest / path.name)
    env = benchmark_env(root)

    def git(*args):
        subprocess.run(['git', '-c', 'core.hooksPath=/dev/null', '-c', 'user.name=Benchmark',
                        '-c', 'user.email=bench@example.invalid', *args], cwd=root, env=env, check=True)

    git('init', '--template=', '-q', '-b', 'main')
    git('add', 'src', 'tests', 'native')
    git('commit', '-qm', 'Source', '--no-gpg-sign')
    (root / 'status.json').write_text('{"status":"done","rows":[{"id":1}]}\n')
    git('add', 'status.json')
    git('commit', '-qm', 'Fixture', '--no-gpg-sign')
    with (root / 'trace.jsonl').open('w') as trace:
        for i in range(12000):
            content = {'type': 'text', 'text': f'step {i}: ' + 'checked the build\n' * 40,
                       'meta': {'k': [i, i + 1, None, True]}}
            row = {'id': i, 'type': 'tool' if i % 3 else 'usage', 'usage': {'input': i * 7, 'output': i % 900},
                   'message': {'role': 'assistant', 'content': [content, content]}}
            print(json.dumps(row), file=trace)
    block = ''.join(f'2026-12-24 worker {i} exchanged render number eager\n' for i in range(5000))
    for name, prefix in [('ascii.log', ''), ('utf8.log', '✓ ok — '), ('localized.log', '1\u202f000 ms ')]:
        with (root / name).open('w') as log:
            for _ in range(80):
                log.write(block + prefix + 'ERROR timeout\n')
    (root / 'dense.log').write_bytes(b'error: worker process failed\n' * 200000)
    (root / 'near.log').write_bytes((b'exxxr' + b'.' * 34 + b'\n') * 200000 + b'ERROR\n')
    (root / 'wide.log').write_bytes((b'x' * 8191 + b'\n') * 1024)
    with (root / 'events.jsonl').open('w') as output:
        for i in range(40000):
            print(json.dumps(dict(id=i, status=(200, 404, 500)[i % 3], level=('info', 'error')[i % 2])), file=output)
    body = ''.join(f'## Part {i}\n```yaml\nkey: {i}\n---\n```\n' for i in range(200))
    (root / 'fenced.md').write_text(body)
    (root / 'control.md').write_text(body.replace('---\n', ''))


# No reading a preview artifact or a partial page as if it were the whole input.
CASES = {
    'batch': '55 125 src/cops_core.py :: 11 src/cops_core.py 1 15 :: 54 class,def src/cops_core.py',
    'framed': '55 -f 114 -b src/cops_core.py:1-10,34-46 :: 11 -t5 src/cops_core.py',
    'batch_json': '555 11 src/cops_core.py 1 20 :: 124 src/cops_core.py :: 125 src/cops_core.py',
    'batch_find': '55 10 -Fn1 prompt_start src/cops_batch.py :: 11 src/cops_core.py 1 4',
    'batch_index': '55 111 src/cops_batch.py :: 27 prompt_start src/cops_batch.py',
    'lines_control': '11 src/cops_core.py 1 15',
    'git_commit_files': '40 HEAD',
    'git_control': '39 HEAD',
    'markdown': '613 fenced.md "Part 199"',
    'markdown_control': '613 control.md "Part 199"',
    'preview': '119 dense.log',
    'preview_wide': '119 wide.log',
    'preview_small': '119 status.json',
    'log_ascii': '54 -i error,timeout,failed ascii.log',
    'log_unicode': '54 -i error,timeout,failed utf8.log',
    'log_localized': '54 -i error,timeout,failed localized.log',
    'log_literal': '10 -in0 error ascii.log',
    'log_near': '54 -in0 error near.log',
    'log_dense': '54 -in0 error dense.log',
    'tree_total': '10 -n0 return src tests native',
    'tree_page': '10 -cn4 return src tests native',
    'tree_files': '21 -n0 py src tests native',
    'json_small': '116 trace.jsonl id usage.output',
    'json_boundary': '116 trace.jsonl id usage.output -n40',
    'json_page': '116 trace.jsonl id usage.output -n256',
    'json_head': '616 trace.jsonl id usage.output -n12000',
    'json_tail': '616 trace.jsonl id usage.output -tn5000',
    'json_count': '117 trace.jsonl type',
    'portable_check': 'python 50',
    'portable_branch': 'python 34',
    'portable_review': 'python 51',
    'portable_get': 'python 3 status.json status',
    'portable_table': 'python 116 status.json id -p rows',
    'portable_int': 'python 117 events.jsonl status',
    'portable_string': 'python 117 events.jsonl level',
    'portable_group': 'python 118 events.jsonl id -g status',
    'portable_count': 'python 117 events.jsonl',
    'portable_control': 'python 114 status.json:1',
}


def paired(before, after):
    changes = [b - a for a, b in zip(before, after)]
    q1, _, q3 = quantiles(changes, method='inclusive') if len(changes) > 1 else changes * 3
    return dict(delta=median(changes), q1=q1, q3=q3, wins=sum(d < 0 for d in changes))


def pair(roots, measure, work, command, rounds, *, envs=(None, None), cold=False):
    args = shlex.split(command)
    portable = args[0] == 'python'
    if portable:
        args = args[1:]
    samples = [[], []]
    reference = None
    for i in range(rounds + 2):
        for arm in (i % 2, 1 - i % 2):
            root = roots[arm]
            target = [sys.executable, root / 'cops.py'] if portable else [root / 'build/cops']
            env = envs[arm]
            if cold:
                cache = Path(tempfile.mkdtemp(dir=env['XDG_RUNTIME_DIR']))
                env = dict(env, XDG_RUNTIME_DIR=str(cache))
            p = subprocess.run([measure, *target, *args], cwd=work, stdin=subprocess.DEVNULL, env=env,
                               capture_output=True, timeout=60)
            err, sep, metrics = p.stderr.rpartition(b'\nCOPS-MEASURE ')
            if not sep or p.returncode or err or not p.stdout or b'Full text: ' in p.stdout:
                raise ValueError((command, root, p.returncode, p.stderr[:500], p.stdout[:120]))
            current = p.returncode, p.stdout, err
            if reference is None:
                reference = current
            if reference != current:
                raise ValueError(f'different result for {command} in {root}')
            if i >= 2:
                wall, cpu, rss = map(int, metrics.split())
                samples[arm].append((wall, cpu, rss))
    result = dict(command=command, bytes=len(reference[1]), sha256=hashlib.sha256(reference[1]).hexdigest())
    for label, rows in zip(('before', 'after'), samples):
        result[label] = dict(zip(('wall_us', 'cpu_us', 'rss_kib'), map(median, zip(*rows))), samples=rows)
    result['paired'] = {key: paired([row[i] for row in samples[0]], [row[i] for row in samples[1]])
                        for i, key in enumerate(('wall_us', 'cpu_us'))}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('before', type=Path)
    parser.add_argument('after', type=Path)
    parser.add_argument('--measure', type=Path, required=True)
    parser.add_argument('--rounds', type=int, default=21)
    parser.add_argument('--case', action='append', choices=CASES)
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error('rounds must be positive')
    roots = [args.before.resolve(), args.after.resolve()]
    identity = builds(roots)
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        fixtures(work, roots[0])
        envs = []
        for i in range(2):
            runtime = work / f'cache{i}'
            runtime.mkdir(mode=0o700)
            envs.append(dict(benchmark_env(work), XDG_RUNTIME_DIR=str(runtime), COPS_SOURCE_CACHE='1'))
        cases = {}
        for name in args.case or CASES:
            result = pair(roots, args.measure.resolve(), work, CASES[name], args.rounds, envs=envs)
            print(name, result['before']['wall_us'], result['after']['wall_us'], file=sys.stderr, flush=True)
            cases[name] = result
        print(json.dumps(dict(python=platform.python_version(), kernel=platform.release(),
                              rounds=args.rounds, builds=identity, cases=cases)))


if __name__ == '__main__':
    main()
