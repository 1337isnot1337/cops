"""Aggregate all enrolled attempts, including incomplete attempts and missing receipts."""

import argparse
import json
from pathlib import Path

from review import ORDER


def report(trial, grades):
    rows = []
    for arm in ORDER:
        run = trial / 'submissions' / arm
        if not (run / 'attempt.json').is_file():
            continue
        row = json.loads((run / 'row.json').read_text()) if (run / 'row.json').exists() else {}
        observed = row.get('observed', {})
        usage = observed.get('usage')
        cost = usage['inputTokens'] + usage['outputTokens'] if usage else None
        adjudicated = []
        for i in (1, 2, 3):
            path = grades / arm / f'milestone-{i}' / 'grade.json'
            if not path.exists():
                adjudicated.append(None)
                continue
            grade = json.loads(path.read_text())
            turns = row.get('turns', [])
            if (
                i > len(turns)
                or turns[i - 1].get('submission_sha256') != grade['submission_sha256']
                or grade['stage'] != i
            ):
                raise ValueError('grade differs from enrolled snapshot')
            adjudicated.append(grade['passed'])
        status = row.get('status', 'pending')
        if status == 'completed' and None in adjudicated:
            correct = None
        elif status == 'pending':
            correct = None
        else:
            correct = status == 'completed' and all(adjudicated)
        rows.append(
            {
                'arm': arm,
                'status': status,
                'stage_passed': adjudicated,
                'all_checkpoints_correct': correct,
                'usage': usage,
                'input_plus_output': cost,
                'elapsed_seconds': row.get('elapsed_seconds'),
                'counts': observed.get('counts', {}),
                'stages': observed.get('stages', []),
                'stage_seconds': [t.get('seconds') for t in row.get('turns', [])],
            }
        )
    pooled = {}
    for name in ('plain', 'frame'):
        sample = [r for r in rows if r['arm'].endswith('-' + name)]
        passed = sum(r['all_checkpoints_correct'] is True for r in sample)
        costs = [r['input_plus_output'] for r in sample]
        known = sum(c for c in costs if c is not None)
        settled = (
            bool(sample)
            and all(r['all_checkpoints_correct'] is not None for r in sample)
            and None not in costs
        )
        pooled[name] = {
            'enrolled': len(sample),
            'correct': passed,
            'known_tokens': known,
            'missing_costs': costs.count(None),
            'pooled_tokens_per_correct': known / passed if passed and settled else None,
        }
    return {'attempts': rows, 'by_arm': pooled}


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--trial', required=True, type=Path)
    p.add_argument('--grades', required=True, type=Path)
    a = p.parse_args()
    print(json.dumps(report(a.trial, a.grades), indent=2))
