"""Compare scored stages from two raw session dirs or results.json#ARM references.

For example: python3 benchmarks/request_costs.py benchmarks/results/runtime-lifecycle.json#plain benchmarks/results/runtime-lifecycle.json#candidate
Count contribution = extra requests times candidate mean tokens/request, within each stage.
Size contribution = control requests times the change in that stage's mean. These add to
the observed token delta; neither arithmetic component establishes why an agent acted.
"""
import argparse
from collections import Counter
from fractions import Fraction
import json
from pathlib import Path


def raw_stages(folder):
    phases = json.loads((folder / 'row.json').read_text())['turns']
    turn_ids = {p['turn_id'] for p in phases}
    previous = None
    counts = Counter()
    tokens = Counter()
    with (folder / 'events.jsonl').open() as stream:
        for line in stream:
            event = json.loads(line)
            if event.get('method') != 'thread/tokenUsage/updated':
                continue
            params = event['params']
            turn = params['turnId']
            usage = params['tokenUsage']
            if turn not in turn_ids or usage['total'] == previous:
                continue
            previous = usage['total']
            counts[turn] += 1
            tokens[turn] += usage['last']['inputTokens'] + usage['last']['outputTokens']
    result = []
    for phase in phases:
        turn = phase['turn_id']
        total = phase['inputTokens'] + phase['outputTokens']
        if phase['status'] != 'completed' or tokens[turn] != total:
            raise ValueError(f"incomplete or inconsistent receipts for {phase['stage']}")
        result.append(dict(stage=phase['stage'], requests=counts[turn], provider_tokens=total))
    return result


def load_arm(reference, include_practice):
    path = Path(reference)
    if path.is_dir():
        rows = raw_stages(path)
    else:
        file, sep, arm = reference.rpartition('#')
        if not sep:
            raise ValueError('expected a raw session directory or a results.json#ARM reference')
        result = json.loads(Path(file).read_text())['arms'][arm]
        if result['status'] != 'completed':
            raise ValueError(f'{arm} did not complete')
        rows = result['stages']
    stages = {}
    for row in rows:
        stage = row['stage']
        if stage.startswith('practice') and not include_practice:
            continue
        count, total = row['requests'], row['provider_tokens']
        if stage in stages or count <= 0 or total < 0:
            raise ValueError(f'invalid receipts for {stage}')
        stages[stage] = count, total
    return stages


def compare(control, candidate):
    if not control or control.keys() != candidate.keys():
        raise ValueError('arms require matching measured stages')
    for stage, (n0, t0) in control.items():
        n1, t1 = candidate[stage]
        mean0, mean1 = Fraction(t0, n0), Fraction(t1, n1)
        yield (stage, n0, n1, mean0, mean1, (n1 - n0) * mean1, n0 * (mean1 - mean0), t1 - t0)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('control')
    parser.add_argument('candidate')
    parser.add_argument('--include-practice', action='store_true')
    args = parser.parse_args()
    try:
        arms = [load_arm(v, args.include_practice) for v in (args.control, args.candidate)]
        rows = list(compare(*arms))
    except (OSError, KeyError, ValueError, TypeError) as error:
        parser.exit(2, f'{parser.prog}: {error}\n')
    print('stage\tcontrol_requests\tcandidate_requests\tcontrol_mean\tcandidate_mean\tcount_effect\tsize_effect\ttoken_delta')
    for name, n0, n1, m0, m1, count, size, delta in rows:
        print(f'{name}\t{n0}\t{n1}\t{float(m0):.2f}\t{float(m1):.2f}\t{float(count):.2f}\t{float(size):.2f}\t{delta}')
    n0, n1, count, size, delta = (sum(row[i] for row in rows) for i in (1, 2, 5, 6, 7))
    print(f'TOTAL\t{n0}\t{n1}\t-\t-\t{float(count):.2f}\t{float(size):.2f}\t{delta}')


if __name__ == '__main__':
    main()
