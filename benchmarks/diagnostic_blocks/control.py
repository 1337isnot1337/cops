"""Check installed Lean diagnostics and exact byte recovery with the optional native formatter."""
import argparse
import json
from pathlib import Path
import random
import statistics
import subprocess
import tempfile
import time


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('formatter', type=Path)
    p.add_argument('lean', type=Path)
    a = p.parse_args()
    formatter, lean = a.formatter.resolve(), a.lean.resolve()
    rng = random.Random(341)
    measures = {}
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        names = ' '.join(f'x{i}' for i in range(16))
        hypotheses = ' '.join(f'(hyp{i} : x{i} = {i})' for i in range(16))
        for label, proof in [
            ('fail', f'example ({names} : Nat) {hypotheses} : False := by\n  skip\n'),
            ('pass', 'example (n : Nat) : n = n := by rfl\n'),
        ]:
            source = root / f'Proof{label}.lean'
            source.write_text(proof * 5)
            wall = {'raw': [], 'folded': []}
            for i in range(8):
                outputs = {}
                forms = list(wall)
                rng.shuffle(forms)
                for form in forms:
                    cmd = [lean, source]
                    if form == 'folded':
                        cmd = [formatter, '--blocks', *cmd]
                    start = time.perf_counter_ns()
                    result = subprocess.run(cmd, cwd=root, capture_output=True, timeout=10)
                    wall[form].append((time.perf_counter_ns() - start) / 1e6)
                    assert result.returncode == (1 if label == 'fail' else 0) and result.stderr == b''
                    outputs[form] = result.stdout
                decoded = subprocess.check_output([formatter, '--unpack'], input=outputs['folded'])
                assert decoded == outputs['raw']
            measures[label] = {k + '_median_ms': statistics.median(t[1:]) for k, t in wall.items()}
            measures[label].update({k + '_bytes': len(value) for k, value in outputs.items()})
    print(json.dumps(measures, indent=2))


if __name__ == '__main__':
    main()
