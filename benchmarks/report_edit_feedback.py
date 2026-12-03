"""Score fresh edit-feedback releases and count actual check usage and repeated coverage."""

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from xml.etree import ElementTree
from agents import fixture_hash, save_json
from attempt_usage import attempt_record, recover_usage
from warm_commands import measure_arm, render
from warm_workflows import file_sha
from edit_feedback_trial import HERE, ORDER


def grade(work, original, visible, out):
    out.mkdir(parents=True)
    bind = [
        '/usr/bin/bwrap',
        '--unshare-all',
        '--die-with-parent',
        '--new-session',
        '--ro-bind',
        '/usr',
        '/usr',
        '--symlink',
        'usr/bin',
        '/bin',
        '--symlink',
        'usr/lib',
        '/lib',
        '--symlink',
        'usr/lib',
        '/lib64',
        '--ro-bind',
        str(work.resolve()),
        '/candidate',
        '--ro-bind',
        str(original.resolve()),
        '/base',
        '--ro-bind',
        str(visible.resolve()),
        '/visible',
        '--ro-bind',
        str(HERE / 'click_checks.py'),
        '/checks.py',
        '--bind',
        str(out.resolve()),
        '/out',
        '--tmpfs',
        '/tmp',
        '--dev',
        '/dev',
        '--proc',
        '/proc',
        '--chdir',
        '/base',
        '--',
        '/usr/bin/python3',
        '-B',
    ]
    env = dict(
        PATH='/usr/bin:/bin',
        HOME='/tmp',
        LANG='C.UTF-8',
        PYTHONPATH='/candidate/src',
        PYTEST_DISABLE_PLUGIN_AUTOLOAD='1',
        PYTHONDONTWRITEBYTECODE='1',
    )
    py = [
        '-m',
        'pytest',
        '-q',
        '--tb=no',
        '-p',
        'no:cacheprovider',
        '-W',
        'ignore:Passing a non-Collection iterable to parametrize is deprecated',
    ]
    groups = {
        'behavior': ['-I', '/checks.py', '/candidate/src', '48225'],
        'focused': py
        + ['--junitxml=/out/focused.xml', '/visible/test_atomic_if_changed.py'],
        'upstream': py + ['--junitxml=/out/upstream.xml', '/base/tests'],
    }
    results = {}
    for n, argv in groups.items():
        with (out / (n + '.log')).open('w') as f:
            p = subprocess.run(
                bind + argv, env=env, stdout=f, stderr=subprocess.STDOUT, timeout=90
            )
        if n == 'behavior':
            raw = (out / (n + '.log')).read_text()
            counts = re.findall(r'^Ran (\d+) tests? in ', raw, re.M)
            failed = sum(map(int, re.findall(r'(?:failures|errors)=(\d+)', raw[-300:])))
            if not counts or int(counts[-1]) != 11:
                raise ValueError('behavior oracle did not run')
            results[n] = dict(
                passed=11 - failed, failed=failed, total=11, exit=p.returncode
            )
        else:
            root = ElementTree.parse(out / (n + '.xml'))
            cases = root.findall('.//testcase')
            failed = sum(
                any(c.tag in ('failure', 'error') for c in case) for case in cases
            )
            skipped = sum(case.find('skipped') is not None for case in cases)
            results[n] = dict(
                passed=len(cases) - failed - skipped,
                failed=failed,
                skipped=skipped,
                total=len(cases),
                exit=p.returncode,
            )
    if results['focused']['total'] != 28 or results['upstream']['total'] < 700:
        raise ValueError('incomplete pytest panel')
    return results


def observations(private):
    records = [json.loads(p.read_text()) for p in (private / 'observations').iterdir()]
    tests = sorted(
        [r for r in records if r['kind'] == 'pytest'], key=lambda x: x['start']
    )
    commands = [r for r in records if r['kind'] == 'targeted_command']
    # Recorded with the independently checked native canary before enrollment.
    suite_cases = 'e9adcf35c40a7256dc9bccea2288abef66391c9e6e23bdd2fb27b6c1187a9022'
    suite_code = '269446799a9b72991f7949a32d2e38a1f0e65f602deb7926a96b0d8f5d40b2fd'
    trace = []
    duplicate = Counter()
    seen = set()
    for r in tests:
        canonical = (
            r['targeted_cases'] == 28
            and r['targeted_cases_sha256'] == suite_cases
            and r['suite_sha256'] == suite_code
        )
        key = r['code_sha256']
        completed = r['status'] in (0, 1)
        exact = canonical and r['collected'] == 28 and completed
        repeated = exact and key in seen
        if repeated:
            duplicate[r['origin']] += 1
        if completed and canonical:
            seen.add(key)
        trace.append(
            dict(
                origin=r['origin'],
                status=r['status'],
                collected=r['collected'],
                targeted_cases=r['targeted_cases'],
                code_sha256=key,
                suite_sha256=r['suite_sha256'],
                targeted_cases_sha256=r['targeted_cases_sha256'],
                selected_all_focused_cases=canonical,
                exact_focused_suite=exact,
                broader_success_including_focused=canonical
                and r['collected'] > 28
                and r['status'] == 0,
                repeated_target_coverage=bool(repeated),
                seconds=round((r['end'] - r['start']) / 1e9, 6),
            )
        )
    return dict(
        pytest=trace,
        repeat_coverage=dict(duplicate),
        targeted_commands=[
            dict(
                origin=r['origin'],
                status=r['status'],
                seconds=round((r['end'] - r['start']) / 1e9, 6),
            )
            for r in sorted(commands, key=lambda x: x['start'])
        ],
    )


def audit_trace(private, t):
    import tiktoken
    from tree_sitter import Language, Parser
    import tree_sitter_bash
    from agent_commands import literal, unwrapped

    parser = Parser(Language(tree_sitter_bash.language()))
    enc = tiktoken.get_encoding("o200k_base")
    totals = Counter()
    first = None
    action_log = []
    after_edit = False
    for l in (private / 'events.jsonl').read_text().splitlines():
        e = json.loads(l)
        p = e.get('params')
        if not isinstance(p, dict) or p.get('threadId') != t:
            continue
        if e.get('method') == 'thread/tokenUsage/updated' and first is None:
            first = p['tokenUsage']['last']['inputTokens']
        if e.get('method') == 'hook/completed':
            h = p['run']
            totals['post_tool_use_callbacks'] += h.get('eventName') == 'postToolUse'
            for x in h.get('entries', []):
                if 'atomic-check' in json.dumps(x):
                    totals['additional_context_entries_naming_check'] += 1
                    text = x.get('text', '')
                    totals['receipt_estimated_tokens'] += len(
                        enc.encode(text, disallowed_special=())
                    )
                    positive = bool(re.fullmatch(r'atomic-check ok(?: [0-9]+)?', text))
                    totals['positive_receipts'] += positive
                    action_log.append(
                        dict(
                            kind='hook',
                            positive=positive,
                            estimated_tokens=len(enc.encode(text)),
                            after_edit=after_edit,
                        )
                    )
        if e.get('method') != 'item/completed':
            continue
        item = p.get('item', {})
        typ = item.get('type')
        if typ == 'fileChange':
            totals['file_change_items'] += 1
            if item.get('status') == 'completed':
                totals['successful_file_change_items'] += 1
                after_edit = True
            for change in item.get('changes', []):
                if 'src/click/' in (change.get('path') or ''):
                    totals['source_path_changes_in_file_tools'] += 1
        if typ == 'commandExecution':
            c = item.get('command', '')
            if re.search(r'(?<![\w-])atomic-check(?![\w-])', c):
                totals['shell_items_naming_atomic_check'] += 1
            if re.search(r'(?<![\w-])pytest(?![\w-])', c):
                totals['shell_items_naming_pytest'] += 1
            stack = [parser.parse(unwrapped(c).encode()).root_node]
            while stack:
                node = stack.pop()
                if node.type in ('function_definition', 'heredoc_body', 'comment'):
                    continue
                stack.extend(reversed(node.named_children))
                if node.type != 'command':
                    continue
                name = literal(node.child_by_field_name('name'))
                words = [literal(w) for w in node.children_by_field_name('argument')]
                is_pytest = name in ('pytest', 'py.test') or (
                    name in ('python', 'python3')
                    and any(
                        words[j : j + 2] == ['-m', 'pytest']
                        for j in range(len(words) - 1)
                    )
                )
                if name in ('atomic-check', '/usr/local/bin/atomic-check') or is_pytest:
                    # Safelist the exact arguments seen in this fixture. Unexpected
                    # operands remain private and cannot expose source or local paths.
                    safe = {
                        '-B',
                        '-m',
                        'pytest',
                        '-q',
                        '-p',
                        'no:cacheprovider',
                        'tests/test_atomic_if_changed.py',
                        '-W',
                        'ignore::pytest.PytestRemovedIn10Warning',
                    }
                    displayed = [w if w in safe else '<operand>' for w in words]
                    env = (
                        'PYTHONPATH=src '
                        if any(
                            w.type == 'variable_assignment'
                            and w.text == b'PYTHONPATH=src'
                            for w in node.named_children
                        )
                        else ''
                    )
                    shown = env + ' '.join([name, *displayed])
                    action_log.append(
                        dict(
                            kind='shell',
                            command=shown,
                            shell_item_exit=item.get('exitCode'),
                            after_edit=after_edit,
                        )
                    )
                    totals['written_check_commands'] += 1
            if re.search(
                r'\bwrite_(?:text|bytes)\(|\bopen\([^\n]{1,200},\s*["\x27][wa]|(?:^|\s)(?:sed|perl)\s+-\S*i|\bpatch\s+-p',
                c,
            ):
                totals['shell_items_with_recognizable_edit_syntax'] += 1
    return dict(
        initial_request_input_tokens=first,
        counts=dict(totals),
        ordered_check_actions=action_log,
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for n in ('out', 'upstream'):
        p.add_argument('--' + n, type=Path, required=True)
    a = p.parse_args()
    r = a.out.resolve()
    plan = json.loads((r / 'plan.json').read_text())
    from tree_sitter import Parser, Language
    import tree_sitter_bash

    parser = Parser(Language(tree_sitter_bash.language()))
    data = dict(
        plan_sha256=file_sha(r / 'plan.json'),
        design=plan['design'],
        model=plan['model'],
        effort=plan['effort'],
        order=plan['order'],
        code_hashes=plan['source_sha256'],
        fixture_sha256=plan['fixture_sha256'],
        hook_sha256=plan['native_sha256'],
        check_sha256=plan['check_sha256'],
        pytest_sha256=plan['pytest_sha256'],
        arms={},
        groups={},
        primary=plan['primary'],
        success=plan['success'],
        grade_cpus=sorted(os.sched_getaffinity(0)),
        grade_nice=os.getpriority(os.PRIO_PROCESS, 0),
    )
    for name in plan['order']:
        src = r / 'submissions' / name
        res = r / 'grades' / name
        row = attempt_record(src)
        receipt = recover_usage(src, row)
        g = data['arms'][name] = dict(
            status=row['status'], process_seconds=row.get('process_seconds'), provider_usage=receipt
        )
        if row['status'] != 'completed':
            continue
        turn = row['turns'][0]
        snap = src / 'submission'
        if fixture_hash(snap) != turn['submission_sha256']:
            raise ValueError('final source differs from retained submission')
        tests = grade(snap, a.upstream, r / 'assets' / 'tests', res)
        g['tests'] = tests
        g['correct'] = (
            all(s['exit'] == 0 for s in tests.values())
            and tests['upstream']['passed'] >= 739
            and tests['focused']['passed'] == 28
        )
        intact = (src / 'events.jsonl').is_file() and not receipt['malformed_records'] and not receipt['invalid_usage_records']
        counts = render(measure_arm(src, row['turns'], parser, row['thread_id'])['scored']) if intact else {}
        g.update(
            provider_tokens=turn['inputTokens'] + turn['outputTokens'],
            cached_input=turn['cachedInputTokens'],
            uncached_input=turn['inputTokens'] - turn['cachedInputTokens'],
            output_tokens=turn['outputTokens'],
            seconds=turn['seconds'],
            requests=counts.get('provider_requests'),
            tool_calls=counts.get('tool_calls'),
            shell_calls=counts.get('shell_calls'),
            written_commands=counts.get('simple_commands'),
            submission_sha256=turn['submission_sha256'],
            trace=audit_trace(src, row['thread_id']) if intact else None,
            validation=observations(src),
        )
    for group in ('plain', 'hook'):
        rows = [a for n, a in data['arms'].items() if n.endswith(group)]
        known = sum(a['provider_usage']['known']['total_tokens'] for a in rows if a['provider_usage']['known'] is not None)
        num = sum(a.get('correct', False) for a in rows)
        miss = sum(not a['provider_usage']['exact'] for a in rows)
        data['groups'][group] = dict(
            attempts=len(rows),
            correct=num,
            missing_usage=miss,
            known_provider_tokens=known,
            tokens_per_success=known / num if not miss and num else None,
            tokens_per_success_lower_bound=known / num if num else None,
        )
    save_json(r / 'summary.json', data)
    print(r / 'summary.json')


if __name__ == '__main__':
    main()
