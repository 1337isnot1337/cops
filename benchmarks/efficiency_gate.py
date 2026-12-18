"""Check 40% savings on pooled input (including cache) plus output tokens.

Supply the exact task names chosen before the trial. Both arms of every task
need a successful exit, positive recorded usage and an independent ok.txt
grade of 1. Exit 0 meets the target, 1 misses it, 2 rejects the evidence
or arguments.
"""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

from paired_usage import ARMS, report


def summary(n, baseline, actual, cached, calls):
    saved = baseline - actual
    return dict(tasks=n, target_pct=40, passed=100 * saved >= 40 * baseline,
                shell_tokens=baseline, cops_tokens=actual, saved_tokens=saved,
                savings_pct=100 * saved / baseline, cached_input_delta=cached,
                exec_tool_call_delta=calls)


def check(root, tasks, *, require_launches=False):
    from paired_attempts import attempts
    data = report(root)
    if len(set(tasks)) != len(tasks) or set(tasks) != data['tasks'].keys():
        raise ValueError('planned tasks must be unique and match all trial directories')
    for task, pair in data['tasks'].items():
        for arm, row in pair.items():
            if not row['success']:
                raise ValueError('missing or unsuccessful exit')
            if row['usage_missing'] or row.get('zero_usage_turns') or not row['total_tokens']:
                raise ValueError('missing, incomplete or zero token usage')
            if not row['correct']:
                raise ValueError('missing or unsuccessful independent grade')
            # A lost first receipt can otherwise look like a cheap successful retry.
            lane = root / task / arm
            if require_launches and not (lane / 'model1.exit').is_file():
                raise ValueError('missing launch records')
            if require_launches or any(lane.glob('model*.exit')) or any(lane.glob('model*.jsonl')):
                attempts(lane)

    shell, cops = data['totals']['shell'], data['totals']['cops']
    return summary(len(tasks), shell['total_tokens'], cops['total_tokens'],
                   cops['cached_input_tokens'] - shell['cached_input_tokens'],
                   cops['exec_tool_calls'] - shell['exec_tool_calls'])


def check_plan(root, manifest):
    """Pool raw token counts after checking each study's frozen enrollment."""
    plans = json.loads(manifest.read_bytes())
    if not isinstance(plans, list) or not plans:
        raise ValueError('expected one or more studies')
    groups, totals = {}, Counter()
    for entry in plans:
        name, tasks = entry['study'], entry['tasks']
        if (not isinstance(name, str) or not name.isidentifier() or name in groups
                or not isinstance(tasks, list) or not tasks or not all(isinstance(t, str) for t in tasks)):
            raise ValueError('expected unique study names and nonempty task lists')
        folder = root / name
        data = (folder / 'plan.json').read_bytes()
        if hashlib.sha256(data).hexdigest() != entry['plan_sha256']:
            raise ValueError('enrollment fingerprint mismatch')
        plan = json.loads(data)
        enrolled = Counter((item['task'], item['arm']) for item in plan['attempts'])
        if plan['name'] != name or enrolled != Counter((task, arm) for task in tasks for arm in ARMS):
            raise ValueError('study or paired enrollment mismatch')
        result = groups[name] = check(folder, tasks, require_launches=True)
        for key in ('tasks', 'shell_tokens', 'cops_tokens', 'cached_input_delta', 'exec_tool_call_delta'):
            totals[key] += result[key]
    result = summary(totals['tasks'], totals['shell_tokens'], totals['cops_tokens'],
                     totals['cached_input_delta'], totals['exec_tool_call_delta'])
    return dict(result, studies=groups)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--tasks', nargs='+', metavar='TASK')
    group.add_argument('--plan', type=Path, help='pool checked studies from a manifest of enrollment hashes')
    args = parser.parse_args()
    try:
        result = check_plan(args.root, args.plan) if args.plan else check(args.root, args.tasks)
    except OSError:
        parser.error('expected a readable trial root')
    except (KeyError, TypeError, RecursionError):
        parser.error('malformed enrollment')
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result['passed'] else 1)
