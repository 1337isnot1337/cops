"""Offline portable read groups on the pinned wheel 0.45.1 sdist. No shell or network."""
import argparse, hashlib, io, json, os
from pathlib import Path
from statistics import median
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
from time import perf_counter
try:
    import resource
except ImportError:
    resource = None

from workflow_tokens import measure, tokenizers

ROOT = Path(__file__).resolve().parents[1]
# Same release and three read controls as wheel_source_reads.py, plus a mixed discovery sequence.
SDIST = '661e1abd9198507b1409a20c02106d9670b2576e916d58f520316666abca6729'
TEST, DEP = 'tests/cli/test_tags.py', 'src/wheel/wheelfile.py'
GROUPS = {
    'controls': [f'111 {TEST}', f'27 wheelpath {TEST}', f'27 WheelFile.__init__ {DEP}'],
    'mixed': ['52 --prompt -n2 --chars 4000 wheelpath wheel', f'28 -l {TEST}',
              f'29 -l -r3 WheelFile {DEP}', f'10 -n3 parsed_filename {DEP}', f'114 -p3 {DEP}:44-105'],
}


def cpu():
    if resource:
        usage = resource.getrusage(resource.RUSAGE_CHILDREN)
        return usage.ru_utime + usage.ru_stime


def replay(group, cwd, env, rounds, encoders):
    python = [sys.executable, '-I', '-X', f'pycache_prefix={cwd.parent}/cache']
    single = [[ROOT / 'cops.py', *request.split()] for request in group]
    batch = [ROOT / 'tools/read_batch.py', *' :: '.join(group).split()]
    commands = ['; '.join('python cops.py ' + q for q in group), 'python tools/read_batch.py ' + ' :: '.join(group)]

    def run(calls):
        with TemporaryDirectory(dir=cwd.parent) as state:
            local = dict(env, XDG_RUNTIME_DIR=state, XDG_STATE_HOME=state)
            before, start = cpu(), perf_counter()
            rows = [subprocess.run([*python, *args], cwd=cwd, env=local, capture_output=True,
                                   stdin=subprocess.DEVNULL, check=True, timeout=30) for args in calls]
            wall, after = perf_counter() - start, cpu()
            return rows, wall * 1000, (after - before) * 1000 if resource else None

    # Warm bytecode once. Every timed arm still pays for all interpreter startups.
    reference, _, _ = run(single)
    if any(not p.stdout for p in reference):
        raise ValueError('empty reference read')
    stdout = b''.join(p.stdout for p in reference)
    stderr = b''.join(p.stderr for p in reference)
    frames = b''.join(f'@{q.split()[0]} {p.returncode} {len(p.stdout)} {len(p.stderr)}\n'.encode()
                      + p.stdout + p.stderr for q, p in zip(group, reference, strict=True))
    [framed], _, _ = run([[batch[0], '--frame', *batch[1:]]])
    if framed.stdout != frames or framed.stderr:
        raise ValueError('framed bytes or status differed')
    samples = [[], []]
    for i in range(rounds):
        for arm in (i % 2, 1 - i % 2):
            rows, wall, elapsed = run([batch] if arm else single)
            if b''.join(p.stdout for p in rows) != stdout or b''.join(p.stderr for p in rows) != stderr:
                raise ValueError('combined output differed')
            samples[arm].append((wall, elapsed))
    results = {}
    for label, cmd, values in zip(('separate', 'batch'), commands, samples, strict=True):
        wall, elapsed = zip(*values)
        cost = measure([dict(command=cmd, stdout=stdout.decode(), stderr=stderr.decode())], encoders)
        results[label] = dict(command=cmd, wall_ms=round(median(wall), 3),
                              cpu_ms=round(median(elapsed), 3) if resource else None, costs=cost)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sdist', type=Path, required=True)
    parser.add_argument('--rounds', type=int, default=5)
    parser.add_argument('--tokens', action='store_true', help='use cached tokenizers if available')
    args = parser.parse_args()
    data = args.sdist.read_bytes()
    if args.rounds < 1 or hashlib.sha256(data).hexdigest() != SDIST:
        parser.error('expected positive rounds and the wheel 0.45.1 sdist')
    encoders = tokenizers() if args.tokens else {}
    with TemporaryDirectory() as root:
        with tarfile.open(fileobj=io.BytesIO(data)) as archive:
            archive.extractall(root, filter='data')
        cwd = Path(root) / 'wheel-0.45.1'
        env = {k: v for k, v in os.environ.items() if not k.startswith(('GIT_', 'COPS_', '_COPS_'))}
        env.update(HOME=root, GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull, NO_COLOR='1')
        for cmd in (['git', 'init', '-q', '--template='], ['git', 'add', '.']):
            subprocess.run(cmd, env=env, cwd=cwd, check=True, stdin=subprocess.DEVNULL)
        cases = {k: replay(v, cwd, env, args.rounds, encoders) for k, v in GROUPS.items()}
        print(json.dumps(dict(rounds=args.rounds, sdist_sha256=SDIST, cases=cases), indent=2))


if __name__ == '__main__':
    main()
