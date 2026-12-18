"""Check 40% savings on pooled input (including cache) plus output tokens.

Supply the exact task names chosen before the trial. Both arms of every task
need a successful exit, positive recorded usage and an independent ok.txt
grade of 1. Exit 0 meets the target, 1 misses it, 2 rejects the evidence
or arguments.
"""
import argparse
import json
from pathlib import Path

from paired_usage import report


def check(root, tasks):
    data = report(root)
    if len(set(tasks)) != len(tasks) or set(tasks) != data['tasks'].keys():
        raise ValueError('planned tasks must be unique and match all trial directories')
    for pair in data['tasks'].values():
        for row in pair.values():
            if not row['success']:
                raise ValueError('missing or unsuccessful exit')
            if row['usage_missing'] or row.get('zero_usage_turns') or not row['total_tokens']:
                raise ValueError('missing, incomplete or zero token usage')
            if not row['correct']:
                raise ValueError('missing or unsuccessful independent grade')

    shell, cops = data['totals']['shell'], data['totals']['cops']
    baseline, actual = shell['total_tokens'], cops['total_tokens']
    saved = baseline - actual
    return dict(tasks=len(tasks), target_pct=40, passed=100 * saved >= 40 * baseline,
                shell_tokens=baseline, cops_tokens=actual, saved_tokens=saved,
                savings_pct=100 * saved / baseline,
                cached_input_delta=cops['cached_input_tokens'] - shell['cached_input_tokens'],
                exec_tool_call_delta=cops['exec_tool_calls'] - shell['exec_tool_calls'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, usage='%(prog)s ROOT --tasks TASK [TASK ...]')
    parser.add_argument('root', type=Path)
    parser.add_argument('--tasks', nargs='+', metavar='TASK', required=True)
    args = parser.parse_args()
    try:
        result = check(args.root, args.tasks)
    except OSError:
        parser.error('expected a readable trial root')
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result['passed'] else 1)
