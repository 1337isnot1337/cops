"""Replay the existing wheel groups with cold and warm native COPS processes.

Supply the wheel 0.45.1 source distribution. Only the pinned local archive is
accepted. No installation, network, or execution of project code is needed.
"""
import argparse
import hashlib
import io
import json
from pathlib import Path
import shlex
import subprocess
import sys
import tarfile
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from performance_pair import benchmark_env, builds, pair
from read_batch import GROUPS, SDIST
sys.path.pop(0)


def check_frames(root, work, env, requests):
    """The length-prefixed rows must be the individual portable replies in order."""
    expected = bytearray()
    for request in requests:
        words = shlex.split(request)
        p = subprocess.run([sys.executable, root / 'cops.py', *words], cwd=work, env=env, capture_output=True,
                           stdin=subprocess.DEVNULL, timeout=30, check=True)
        if p.stderr or b'\nFull text: ' in p.stdout:
            raise ValueError(f'unexpected diagnostics or clipping in {request}')
        expected.extend(f'@{words[0]} 0 {len(p.stdout)} 0\n'.encode() + p.stdout)
    args = shlex.split(' :: '.join(requests))
    p = subprocess.run([root / 'build/cops', '55', '-f', *args], cwd=work, env=env,
                       stdin=subprocess.DEVNULL, capture_output=True, timeout=30, check=True)
    if p.stdout != expected or p.stderr:
        raise ValueError(f'frame length, status, order or bytes changed for {requests}')
    return hashlib.sha256(expected).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('before', type=Path)
    parser.add_argument('after', type=Path)
    parser.add_argument('--measure', required=True, type=Path)
    parser.add_argument('--sdist', required=True, type=Path)
    parser.add_argument('--rounds', type=int, default=21)
    args = parser.parse_args()
    data = args.sdist.read_bytes()
    if args.rounds < 1 or hashlib.sha256(data).hexdigest() != SDIST:
        parser.error('expected positive rounds and the wheel 0.45.1 sdist')
    roots = [args.before.resolve(), args.after.resolve()]
    identity = builds(roots)
    frames, cases = {}, {}
    with tempfile.TemporaryDirectory() as tmp:
        with tarfile.open(fileobj=io.BytesIO(data)) as archive:
            archive.extractall(tmp, filter='data')
        work = Path(tmp, 'wheel-0.45.1')
        env = benchmark_env(tmp)
        for cmd in (['git', 'init', '-q', '--template='], ['git', 'add', '.']):
            subprocess.run(cmd, env=env, cwd=work, check=True, stdin=subprocess.DEVNULL)
        for case, requests in GROUPS.items():
            envs = [dict(env, XDG_RUNTIME_DIR=tempfile.mkdtemp(dir=tmp)) for root in roots]
            hashes = [check_frames(root, work, arm, requests) for root, arm in zip(roots, envs)]
            if hashes[0] != hashes[1]:
                raise ValueError(f'different standalone outputs for {case}')
            frames[case] = hashes[0]
            for condition in ('cold', 'warm'):
                command = '55 ' + ' :: '.join(requests)
                cases[f'{case}_{condition}'] = pair(roots, args.measure.resolve(), work, command, args.rounds,
                                                    envs=envs, cold=condition == 'cold')
    print(json.dumps(dict(sdist_sha256=SDIST, frames=frames, builds=identity, rounds=args.rounds, cases=cases)))


if __name__ == '__main__':
    main()
