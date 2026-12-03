"""Grade every cold pytest trial milestone and compute provider/call totals."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import json
import os
import re
from pathlib import Path
import subprocess
import sys

from agent_commands import unwrapped
from agents import fixture_hash, save_json
from attempt_usage import attempt_record, recover_usage
from warm_workflows import file_sha
from warm_commands import measure_arm, render


HERE = Path(__file__).resolve().parent
CHECKS = (187, 201, 221)


SUMMARY = r'(?:\d+ (?:passed|failed|errors?|skipped|warnings?|xfailed|xpassed|deselected)(?:, )?)+'
COMPACT = re.compile(r'^' + SUMMARY + r'$')
RAW = re.compile(r'^(?:=+ )?(?:' + SUMMARY + r'|no tests ran) in [\d.:]+s(?: =+)?$')


def pytest_args(node):
    name = node.child_by_field_name('name')
    if not name:
        return None
    args = [word.text.decode() for word in node.named_children
            if word.type not in ('variable_assignment', 'command_name', 'heredoc_redirect', 'file_redirect')]
    name = name.text.decode().strip('\'"').split('/')[-1]
    if name in ('pytest', 'py.test'):
        return args
    if re.fullmatch(r'python(?:3(?:\.\d+)?)?', name) and args[:2] == ['-m', 'pytest']:
        return args[2:]
    return None


def trace_stats(events, thread_id, parser):
    first = None
    observations = defaultdict(Counter)
    seen = set()
    with events.open() as stream:
        for line in stream:
            event = json.loads(line)
            params = event.get('params')
            if not isinstance(params, dict) or params.get('threadId') != thread_id:
                continue
            if first is None and event.get('method') == 'thread/tokenUsage/updated':
                first = params['tokenUsage']['last']['inputTokens']
            item = params.get('item', {})
            if event.get('method') != 'item/completed' or item.get('type') != 'commandExecution':
                continue
            key = params['turnId'], item['id']
            if key in seen:
                raise ValueError('duplicate completed shell item')
            seen.add(key)
            script = unwrapped(item['command']).encode()
            tree = parser.parse(script).root_node
            counts = observations[params['turnId']]
            if tree.has_error:
                counts['unparsed_shell_items'] += 1
                continue
            todo = [tree]
            tests = []
            while todo:
                node = todo.pop()
                if node.type == 'command':
                    args = pytest_args(node)
                    if args is not None:
                        tests.append(args)
                todo.extend(node.named_children)
            if not tests:
                continue
            counts['literal_pytest_commands'] += len(tests)
            runs = [args for args in tests if not set(args).intersection({'-V','--version','-h','--help'})]
            counts['help_or_version'] += len(tests) - len(runs)
            if not runs:
                continue
            counts['with_quiet_flag'] += sum(any(a == '--quiet' or re.fullmatch(r'-q+', a) for a in args)
                                             for args in runs)
            lines = item.get('aggregatedOutput', '').splitlines()
            compact = sum(bool(COMPACT.fullmatch(x.strip())) for x in lines)
            raw = sum(bool(RAW.fullmatch(x.strip())) for x in lines)
            # Multiple pytest invocations or unrelated command output can make a
            # summary ambiguous. Only attribute lines when every call is matched.
            if compact + raw == len(runs):
                counts['compact_status_lines'] += compact
                counts['timed_ordinary_status_lines'] += raw
            else:
                counts['unclassified_outputs'] += len(runs)
    return first, observations


def grade(args, private, name, index, digest):
    snapshot = private/f'milestone-{index}'
    if fixture_hash(snapshot) != digest:
        raise ValueError(f'{name} milestone {index} differs from the saved submission')
    target = args.grade_dir/name/str(index)
    command = [sys.executable, str(HERE/'dotenv_lifecycle/verify.py'), '--snapshot', str(snapshot),
               '--stage', str(index), '--deps', str(args.deps), '--upstream', str(args.upstream),
               '--python-prefix', str(args.python_prefix), '--out', str(target)]
    reply = subprocess.run(command, capture_output=True, text=True)
    if reply.returncode not in (0, 1) or not (target/'summary.json').is_file():
        raise ValueError(f'{name} milestone {index} grader failed: {reply.stderr[-600:]}')
    result = json.loads((target/'summary.json').read_text())
    if sum(v['total'] for v in result.values()) != CHECKS[index-1]:
        raise ValueError('grader returned an unexpected number of applicable tests')
    return result


def summarize(args, name, parser):
    private = args.out/'submissions'/name
    row = attempt_record(private)
    usage = recover_usage(private, row)
    result = dict(status=row['status'], startup_seconds=row.get('startup_seconds'), stages=[], provider_usage=usage)
    if not row.get('turns'):
        return result
    intact = row['status'] == 'completed' and not usage['malformed_records'] and (private/'events.jsonl').is_file()
    counts = measure_arm(private, row['turns'], parser, row['thread_id']) if intact else {}
    first, observations = trace_stats(private/'events.jsonl', row['thread_id'], parser) if intact else (None, {})
    result['initial_request_input_tokens'] = first
    for index, phase in enumerate(row['turns'],1):
        calls = render(counts[phase['stage']]) if counts else {}
        receipts = phase.get('pytest', [])
        i, c, o = (phase.get(k) for k in ('inputTokens','cachedInputTokens','outputTokens'))
        fields = dict(seconds=phase['seconds'], provider_tokens=i+o if i is not None and o is not None else None,
                      cached_input=c, uncached_input=i-c if i is not None and c is not None else None,
                      output_tokens=o, requests=calls.get('provider_requests'), tool_calls=calls.get('tool_calls'),
                      shell_calls=calls.get('shell_calls'), written_commands=calls.get('simple_commands'),
                      observed_pytests=len(receipts), passed_pytests=sum(x['status']==0 for x in receipts),
                      implicit_filter=sum(x['compact'] for x in receipts))
        tests = grade(args, private, name, index, phase['submission_sha256']) if 'submission_sha256' in phase else None
        result['stages'].append(dict(stage=phase['stage'], tests=tests, pytest=receipts,
                                     observed_shell=dict(observations.get(phase['turn_id'], {})), **fields))
    result['total'] = {key: sum(stage[key] for stage in result['stages'])
                       if all(stage[key] is not None for stage in result['stages']) else None for key in fields}
    result['all_milestones_correct'] = (len(result['stages']) == len(CHECKS) and all(
        s['tests'] and all(v['passed'] == v['total'] for v in s['tests'].values()) for s in result['stages']))
    return result


def arm_totals(arms):
    groups = {}
    for arm in ('plain', 'auto'):
        rows = [row for name,row in arms.items() if name.endswith('-' + arm)]
        completed = sum(bool(row.get('all_milestones_correct')) for row in rows)
        receipts = [row['provider_usage'] for row in rows]
        floor = sum(r['known']['total_tokens'] for r in receipts if r['known'] is not None)
        exact = all(r['exact'] for r in receipts)
        groups[arm] = dict(attempts=len(rows), correct=completed, accounted_provider_tokens=floor if exact else None,
                           known_provider_tokens_lower_bound=floor,
                           tokens_per_correct=floor/completed if completed and exact else None,
                           tokens_per_correct_lower_bound=floor/completed if completed else None)
    return groups


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('out', 'upstream', 'deps', 'python-prefix'):
        p.add_argument('--'+name, type=Path, required=True)
    p.add_argument('--panel', choices=('primary','uniform'), default='primary',
                   help='save a complete independent grading panel without replacing an existing one')
    args = p.parse_args()
    args.grade_dir = args.out / ('grades' if args.panel == 'primary' else 'grades-uniform')
    started = datetime.now(timezone.utc).isoformat()
    from tree_sitter import Language, Parser
    import tree_sitter_bash
    parser = Parser(Language(tree_sitter_bash.language()))
    plan = json.loads((args.out/'plan.json').read_text())
    try:
        # Each grading run has its own receipts, preventing stale grades from
        # being reused accidentally after snapshots or dependencies change.
        args.grade_dir.mkdir()
        summary = dict(plan_sha256=file_sha(args.out/'plan.json'), model=plan['model'], effort=plan['effort'],
                       order=plan['order'], fixture_sha256=plan['fixture_sha256'], module_sha256=plan['module_sha256'],
                       grader_sha256=file_sha(HERE/'dotenv_lifecycle/verify.py'),
                       arms={name:summarize(args, name, parser) for name in plan['order']})
        summary['groups'] = arm_totals(summary['arms'])
        summary['grading'] = dict(panel=args.panel, started_utc=started,
                                  completed_utc=datetime.now(timezone.utc).isoformat(),
                                  cpu_affinity=sorted(os.sched_getaffinity(0)), nice=os.getpriority(os.PRIO_PROCESS,0))
        output = args.out/('summary.json' if args.panel == 'primary' else 'summary-uniform.json')
        save_json(output, summary)
        print(output)
    except (OSError, ValueError) as exc:
        p.exit(2, f'{p.prog}: {exc}\n')


if __name__ == '__main__':
    main()
