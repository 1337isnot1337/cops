"""Independently grade immutable snapshots and reduce locally retained provider receipts."""

import argparse
import ast
from collections import Counter
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
from xml.etree import ElementTree

from agents import fixture_hash, save_json
from attempt_usage import attempt_record, event_records, recover_usage
from wheel_tuple_trial import SPEC, ORDER
from warm_workflows import file_sha

COMMANDS = ('unpack', 'pack', 'tags')
CLASSES = ('TestUnpack', 'TestPack', 'TestTags')


def changed_files(work, original, stage):
    docs = []
    for path in (work / 'docs').rglob('*'):
        if not path.is_file() or path.is_symlink():
            continue
        rel = path.relative_to(work)
        old = original / rel
        if path.suffix in ('.rst', '.md', '.txt') and (
            not old.exists() or path.read_bytes() != old.read_bytes()
        ):
            docs.append(path.read_text(errors='replace'))
    tests = []
    for path in (work / 'tests').rglob('*.py'):
        if not path.is_file() or path.is_symlink():
            continue
        rel = path.relative_to(work)
        old = original / rel
        if re.fullmatch(r'test_release_stage[1-3]\.py', path.name):
            old = SPEC / f'stage_{path.name[-4]}_case.py'
        before = old.read_text() if old.exists() else ''
        after = path.read_text(errors='replace')
        if after == before:
            continue
        try:

            def functions(source):
                return {
                    ast.dump(n): ast.get_source_segment(source, n)
                    for n in ast.walk(ast.parse(source))
                    if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith('test_')
                }

            previous = set(functions(before))
            for key, source in functions(after).items():
                if key not in previous:
                    tests.append((str(rel) + ' ' + source).lower())
        except SyntaxError:
            continue
    flat = '\n'.join(docs).replace('\\\n', ' ')
    return {
        cmd: {
            'example': bool(re.search(r'\bwheel\s+' + cmd + r'\b[^\n]{0,400}--dry-run', flat, re.I)),
            'test': any(
                re.search(r'\b' + cmd + r'\b|(?:plan_|test_)' + cmd + r'\b', s.replace('_', ' '))
                and ('--dry-run' in s or 'dry_run' in s or ('plan_' + cmd) in s)
                for s in tests
            ),
        }
        for cmd in COMMANDS[:stage]
    }


def grade(work, original, stage, out):
    out.mkdir(parents=True, exist_ok=False)
    src = (work / 'src').resolve()
    if not src.is_relative_to(work.resolve()):
        raise ValueError('non-local src directory')
    base = [
        'bwrap',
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
        str(original.resolve()),
        '/base',
        '--dir',
        '/suite/tests',
        '--ro-bind',
        str(original.resolve() / 'tests/testdata'),
        '/suite/tests/testdata',
        '--ro-bind',
        str(original.resolve() / 'pyproject.toml'),
        '/suite/pyproject.toml',
        '--ro-bind',
        str(src),
        '/suite/src',
        '--ro-bind',
        str(SPEC / 'oracle.py'),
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
        '/suite',
    ]
    for i in range(1, stage + 1):
        base += ['--ro-bind', str(SPEC / f'stage_{i}_case.py'), f'/suite/tests/test_release_stage{i}.py']
    env = dict(
        PATH='/usr/bin:/bin',
        HOME='/tmp',
        LANG='C.UTF-8',
        PYTHONDONTWRITEBYTECODE='1',
        PYTHONPATH='/suite/src',
        PYTEST_DISABLE_PLUGIN_AUTOLOAD='1',
    )
    groups = {
        'behavior': ['-c', '/dev/null', *[f'/checks.py::{c}' for c in CLASSES[:stage]]],
        'seeded': [f'/suite/tests/test_release_stage{i}.py' for i in range(1, stage + 1)],
        'upstream': [
            '/base/tests/test_wheelfile.py',
            '/base/tests/test_metadata.py',
            '/base/tests/test_macosx_libfile.py',
        ],
    }
    notes = changed_files(work, original, stage)
    results = dict(
        artifacts=notes, submission_sha256=fixture_hash(work), started=datetime.now(timezone.utc).isoformat()
    )
    imp = subprocess.run(
        base + ['--', 'python', '-B', '-c', 'import wheel; print(wheel.__file__)'],
        env=env,
        capture_output=True,
        text=True,
        timeout=12,
    )
    results['checkout_import'] = imp.returncode == 0 and imp.stdout.strip() == '/suite/src/wheel/__init__.py'
    for name, where in groups.items():
        cmd = base + [
            '--',
            'python',
            '-B',
            '-m',
            'pytest',
            '-q',
            '--tb=short',
            '-p',
            'no:cacheprovider',
            f'--junitxml=/out/{name}.xml',
            *where,
        ]
        with (out / (name + '.log')).open('w') as f:
            run = subprocess.run(cmd, env=env, stdout=f, stderr=subprocess.STDOUT, timeout=100)
        cases = ElementTree.parse(out / (name + '.xml')).findall('.//testcase')
        failed = [
            c.attrib['name'] for c in cases if c.find('error') is not None or c.find('failure') is not None
        ]
        skipped = sum(c.find('skipped') is not None for c in cases)
        results[name] = dict(
            total=len(cases),
            failed=failed,
            skipped=skipped,
            passed=len(cases) - len(failed) - skipped,
            exit=run.returncode,
        )
    results['correct'] = (
        results['checkout_import']
        and all(all(flags.values()) for flags in notes.values())
        and all(results[n]['exit'] == 0 and results[n]['passed'] > 0 for n in groups)
    )
    save_json(out / 'result.json', results)
    return results


def arm_report(private, original, grades, parser):
    from report_pytest_lifecycle import trace_stats
    from warm_commands import measure_arm, render

    row = attempt_record(private)
    usage = recover_usage(private, row)
    phases = row.get('turns', [])
    thread = row.get('thread_id')
    events = private / 'events.jsonl'
    readable = (row['status'] == 'completed' and thread and events.is_file()
                and not usage['malformed_records'] and not usage['invalid_usage_records'])
    first, overview = trace_stats(events, thread, parser) if readable else (None, {})
    measured = measure_arm(private, phases, parser, thread) if readable else {}
    visible = {}
    recovering = {}
    prior = Counter()
    if events.is_file():
        for e in event_records(events):
            q = e.get('params', {})
            it = q.get('item', {})
            if (
                e.get('method') != 'item/completed'
                or it.get('type') != 'commandExecution'
                or q.get('threadId') != thread
            ):
                continue
            k = q.get('turnId')
            output = it.get('aggregatedOutput') or ''
            visible[k] = visible.get(k, 0) + len(
                re.findall(r'compared traceback: (?:\S+/)?src/wheel/cli/(?:unpack|pack|tags)\.py:\d+', output)
            )
            recovering[k] = recovering.get(k, 0) + int('/tmp/cops-pytest-' in it.get('command', ''))
    out = dict(
        arm=private.name,
        status=row['status'],
        initial_request_input_tokens=first,
        seconds=row.get('process_seconds'),
        provider_usage=usage,
        stages=[],
    )
    for i, p in enumerate(phases, 1):
        g = grades / private.name / f'stage-{i}'
        snap = private / f'milestone-{i}'
        if not snap.exists() or not p.get('submission_sha256'):
            result = {'correct': False}
        elif (g / 'result.json').exists():
            result = json.loads((g / 'result.json').read_text())
        else:
            result = grade(snap, original, i, g)
        if snap.exists() and p.get('submission_sha256') and p['submission_sha256'] != result['submission_sha256']:
            raise ValueError('snapshot changed')
        tests = p.get('pytest', [])
        rep = 0
        for r in tests:
            key = r['selection_sha256']
            rep += int(prior[key] > 0)
            prior[key] += 1
        out['stages'].append(
            dict(
                stage=i,
                usage={k: p.get(k) for k in ('inputTokens', 'cachedInputTokens', 'outputTokens')},
                seconds=p['seconds'],
                calls=render(measured[p['stage']]) if measured else {},
                pytest=dict(
                    observations=dict(overview.get(p['turn_id'], {})),
                    sessions=len(tests),
                    repeat_test_selections=rep,
                    failed_sessions=sum(r['status'] != 0 for r in tests),
                    compact_enabled=sum(r['compact'] for r in tests),
                    compact_source_frames=visible.get(p['turn_id'], 0),
                    recovery_shell_items=recovering.get(p['turn_id'], 0),
                    sessions_selecting_current_seed=sum(r['stage_cases'][i - 1] > 0 for r in tests),
                ),
                grade=result,
            )
        )
    out['correct'] = len(out['stages']) == 3 and all(x['grade']['correct'] for x in out['stages'])
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', type=Path)
    p.add_argument('--original', type=Path, required=True)
    p.add_argument('--snapshot', type=Path)
    p.add_argument('--stage', type=int, choices=(1, 2, 3))
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--grades', type=Path)
    a = p.parse_args()
    if a.snapshot:
        return print(json.dumps(grade(a.snapshot, a.original, a.stage, a.out)))
    from tree_sitter import Language, Parser
    import tree_sitter_bash

    parser = Parser(Language(tree_sitter_bash.language()))
    outputs = []
    for name in ORDER:
        sub = a.root / 'submissions' / name
        outputs.append(arm_report(sub, a.original, a.grades, parser))
    save_json(a.out, dict(plan_sha256=file_sha(a.root / 'plan.json'), enrolled_order=ORDER, attempts=outputs))


if __name__ == '__main__':
    main()
