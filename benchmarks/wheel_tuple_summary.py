"""Aggregate registered wheel trial results and count actual displayed diagnostic text."""

import argparse
from collections import Counter
import json
from pathlib import Path
import re

from agents import save_json
from attempt_usage import attempt_record, event_records, recover_usage
from warm_workflows import file_sha


def counts(row):
    totals = Counter()
    usage = row['provider_usage']
    totals.update(planned_assignments=1, assignments=int(row['status'] != 'not_started'),
                  complete_releases=int(row['correct']), attempts_with_complete_usage=int(usage['exact']))
    if row['seconds'] is not None:
        totals['wall_seconds'] = row['seconds']
    if usage['known'] is not None:
        u = usage['known']
        totals.update(input=u['input_tokens'], cached_input=u['cached_input_tokens'],
                      uncached_input=u['uncached_input_tokens'], output=u['output_tokens'], total=u['total_tokens'])
    for stage in row['stages']:
        totals['correct_stages'] += int(stage['grade']['correct'])
        totals.update(
            {
                n: stage['calls'][n]
                for n in ('provider_requests', 'tool_calls', 'shell_calls', 'simple_commands')
                if stage['calls'].get(n) is not None
            }
        )
        totals.update({k: v for k, v in stage['pytest'].items() if k != 'observations'})
    return dict(totals)


def summarize_group(group):
    successes = group['complete_releases']
    lower = group['total'] / successes if successes else None
    exact = bool(group['planned_assignments'] == group['assignments'] == group['attempts_with_complete_usage'])
    return {**group, 'tokens_per_success': lower if exact else None,
            'tokens_per_success_lower_bound': lower, 'tokens_per_success_upper_bound': lower if exact else None}


def extra_output(private, enc):
    """Count only rendered tuple failure lines, and outputs carrying a printed recovery path."""
    counts = Counter()
    for event in event_records(private / 'events.jsonl'):
        item = event.get('params', {}).get('item', {})
        if event.get('method') != 'item/completed' or item.get('type') != 'commandExecution':
            continue
        output = item.get('aggregatedOutput') or ''
        counts['all_shell_output_tokens'] += len(enc.encode(output, disallowed_special=()))
        counts['all_shell_output_bytes'] += len(output.encode())
        if re.search(r'^log /tmp/cops-pytest-[\w-]+$', output, re.M):
            counts['shell_items_with_compact_failure'] += 1
            counts['whole_output_tokens_in_those_items'] += len(enc.encode(output, disallowed_special=()))
            for rendered in output.splitlines():
                if re.search(r'(?:compared traceback:|AssertionError:.*assert \()', rendered):
                    counts['rendered_comparison_lines'] += 1
                    counts['comparison_line_tokens_including_newline'] += len(
                        enc.encode(rendered + '\n', disallowed_special=())
                    )
    return dict(counts)


def main():
    import tiktoken

    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', type=Path, required=True)
    p.add_argument('--canaries', type=Path, required=True)
    p.add_argument('--invariance', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    report = json.loads((a.root / 'report.json').read_text())
    plan = json.loads((a.root / 'plan.json').read_text())
    aggregate = {'base': Counter(), 'tuple': Counter()}
    canaries = json.loads(a.canaries.read_text())
    for rows in canaries.values():
        for series in rows.values():
            for entry in series:
                # The public text excludes random temporary paths and capture text.
                entry['renders_project_line'] = bool(entry.pop('project_frame'))
    enc = tiktoken.get_encoding('o200k_base')
    previous = {arm['arm']: arm for arm in report['attempts']}
    report['attempts'] = []
    for name in plan['order']:
        private = a.root / 'submissions' / name
        record = attempt_record(private)
        arm = previous.get(name)
        if arm is None:
            if record.get('turns'):
                raise ValueError(f'{name} has stages absent from the grading report')
            arm = dict(arm=name, status=record['status'], seconds=record.get('process_seconds'), stages=[], correct=False)
        arm['provider_usage'] = recover_usage(private, record)
        report['attempts'].append(arm)
        arm['totals'] = counts(arm)
        aggregate[arm['arm'].split('-')[1]].update(arm['totals'])
        arm['failure_output'] = extra_output(a.root / 'submissions' / arm['arm'], enc)
    groups = {k: summarize_group(v) for k, v in aggregate.items()}
    invariance = json.loads(a.invariance.read_text())
    assert invariance['base'] == invariance['tuple']
    report.update(
        groups=groups,
        plan=plan,
        canaries=canaries,
        isolation=dict(
            same_settings_sha256=invariance['base']['settings_sha256'],
            stages_checked_per_arm=3,
            identical_shell_env_and_import_paths=True,
            grader_future_briefs_and_private_root_exposed=False,
            report_source_deliberately_inspectable=True,
        ),
        output_tokenizer='o200k_base. Entire command result text for items containing a printed compact-failure recovery path. A single item can also contain unrelated command output. Diagnostic lines measured with terminating newline.',
        provider_unit='Input (inclusive of cached input) + output; uncached input = input minus cached input.',
    )
    save_json(a.out, report)


if __name__ == '__main__':
    main()
