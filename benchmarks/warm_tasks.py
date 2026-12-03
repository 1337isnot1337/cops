"""Seeded practice and three-milestone tasks for the warm workflow comparison."""

import json
from pathlib import Path
import random
import tempfile

import agent_coding_task as inventory

SCENARIOS = ('incident', 'inventory')
IDS = {'incident': {'3', '24', '25'}, 'inventory': {'11', '19', '111'}, 'symbols': {'26', '27'}}


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + '\n')


def read_answer(text):
    text = text.strip()
    if text.startswith('```') and text.endswith('```'):
        text = text.partition('\n')[2].removesuffix('```').strip()
    return json.loads(text)


def practice(root, scenario, seed, arm):
    rng = random.Random(f'practice-{scenario}-{seed}')
    n = rng.randint(18, 79)
    word = rng.choice(['alder', 'robin', 'beech', 'linden'])
    if scenario == 'symbols':
        (root / 'sample.py').write_text(f'def label():\n    return "{word}"\n')
        count = 2 + n % 4
        (root / 'test_sample.py').write_text(
            'import pytest\nfrom sample import label\n\n'
            f'@pytest.mark.parametrize("case", range({count}))\n'
            'def test_label(case):\n    assert label()\n'
        )
        routes = ('27 label sample.py and 26 -q test_sample.py' if arm == 'treatment' else
                  "sed -n '/^def label/,+1p' sample.py and python -m pytest -q test_sample.py")
        return (
            f'Try both commands on this practice fixture: {routes}. You may batch them. '
            'Return only a JSON object with the literal return value (value) and number of '
            'passing tests (passed). Use whichever tools fit the later assignment in this same shell.',
            dict(value=word, passed=count),
        )
    if scenario == 'incident':
        write_json(root / 'sample.json', {'team': word})
        (root / 'sample.log').write_text(
            'warmup\n'
            + 'retry\n' * n
            + 'Traceback (most recent call last):\n  File "worker.py", line 23, in check\n'
            '    validate()\nValueError: expired receipt\n'
        )
        example = (
            '3 sample.json team reads the field; 24 sample.log folds repeated rows with inclusive line numbers; '
            '25 sample.log reads the last traceback.'
            if arm == 'treatment'
            else "jq -r .team sample.json reads the field; uniq -c sample.log folds repeated rows into counts; "
            "tail -n 5 sample.log reads the last traceback."
        )
        goal = (
            'Read the team, the number of consecutive retry lines, and the final exception headline. '
            'Return only a JSON object with keys team, retries and exception.'
        )
        expected = dict(team=word, retries=n, exception='ValueError: expired receipt')
    else:
        fn = f'build_{word}'
        (root / 'sample.py').write_text(f'# revision {n}\n\ndef {fn}():\n    return "{word}"\n')
        example = (
            '11 sample.py 1 2 reads a source range; 111 sample.py lists Python definitions; '
            f'19 sample.py {fn} reads numbered context around a literal.'
            if arm == 'treatment'
            else "sed -n '1,2p' sample.py reads a source range; rg -n '^def ' sample.py lists Python definitions; "
            f'rg -n -C2 {fn} sample.py reads numbered context around a literal.'
        )
        goal = (
            'Read the revision in the header, the function name and its literal return value. '
            'Return only a JSON object with keys revision (integer), function and value.'
        )
        expected = dict(revision=n, function=fn, value=word)
    prompt = (
        'This is a practice exercise before a longer assignment. Try each of the three supplied '
        'read operations on these practice files. You can batch them in one shell call. '
        + example
        + ' '
        + goal
        + ' On the later assignment use whichever commands or scripts you judge most efficient. '
        'You will have the same shell and conversation throughout.'
    )
    return prompt, expected


SERVICES = ('allocator', 'billing', 'catalog', 'dispatch', 'gateway', 'ledger', 'metrics', 'orders')
INCIDENT_BRIEF = (
    'You are maintaining an incident handoff through three updates. Each wave has an active.json mapping '
    'service names to their active run IDs and a runs/ folder with both active and old runs. Each state.json '
    'has summary.status and summary.owner. For a failed active run, examine worker.log. Count only the '
    'consecutive literal retry lines directly before its last Python traceback. Use the innermost file and '
    'line, and the full exception headline. Preserve earlier reports. You may script or batch the work. '
)
INCIDENT_PROMPTS = (
    INCIDENT_BRIEF + 'For wave-1 write triage.json, an object keyed only by currently failed service, with '
    'fields owner, retries (integer), file, line (integer) and exception. Briefly report completion.',
    'wave-2 is now available. Write changes.json keyed by every service failed in either wave 1 or 2. '
    'Each value has action (new, persistent or resolved) and current (the complete wave-2 triage entry '
    'in the earlier format, or null if resolved). Keep triage.json.',
    'wave-3 is now available. Write handoff.json keyed by all services. Each value has failed_waves '
    '(ascending list of integer wave numbers), peak_retries (largest failed run retry count, zero if none), '
    'latest_status (wave-3 status), and next_action (escalate for failure in both waves 2 and 3, investigate '
    'for other wave-3 failures, otherwise clear). Preserve the first two reports.',
)
INVENTORY_PROMPTS = (
    inventory.TASKS['inventory_rollup']
    + ' This is the first milestone of a three-part maintenance assignment.',
    'Extend the repaired CLI with --as-of REV. For each (depot, SKU), consider only observations with '
    'revision <= REV, then use the greatest eligible revision. Omit depots with no eligible observations, '
    'keep observed zero totals, and compose with --depot. Without --as-of preserve current behavior. '
    'Update regression coverage and run the tests.',
    'Add --by-sku, returning nested JSON mapping depot names to SKU names to their current integer units. '
    'Compose it with --as-of, --depot, multiple exports, replayed exports, and CSV quoting. Empty selections '
    'produce {}. Keep ordinary flat output and the prior milestone behavior. Update tests and usage documentation.',
)


def wave(seed, number, directory=None):
    rng = random.Random(f'long-wave-{seed}-{number}')
    active, failures = {}, {}
    # Rotating subsets guarantee persistent, resolved, new and healthy cases.
    order = list(SERVICES)
    random.Random(seed).shuffle(order)
    failed = set(order[number - 1 : number + 3])
    for service in SERVICES:
        for live in (False, True):
            run = f'{service}-{rng.randrange(1000000, 9999999)}'
            owner = rng.choice(['fleet', 'pipeline', 'platform', 'storage'])
            is_failed = (service in failed) == live
            status = 'failed' if is_failed else 'ok'
            retries = rng.randint(45, 260)
            line = rng.randint(17, 286)
            file = f'workers/{service}.py'
            exception = f"ValueError: invalid batch {rng.randrange(10000,99999)}"
            if live:
                active[service] = run
                if is_failed:
                    failures[service] = dict(
                        owner=owner, retries=retries, file=file, line=line, exception=exception
                    )
            if directory is None:
                continue
            folder = directory / f'wave-{number}' / 'runs' / run
            write_json(
                folder / 'state.json',
                {
                    'summary': {'owner': owner, 'status': status},
                    'history': ['scheduled', 'started'],
                    'run': run,
                },
            )
            log = (
                'starting\n'
                + 'Traceback (most recent call last):\n  File "probe.py", line 8, in preflight\n    probe()\nRuntimeError: transient probe\nrecovered\n'
            )
            if is_failed:
                log += (
                    'retry\n' * retries
                    + 'Traceback (most recent call last):\n  File "runner.py", line 11, in main\n'
                    f'    run()\n  File "{file}", line {line}, in consume\n    check_batch()\n{exception}\n'
                )
            (folder / 'worker.log').write_text(log + 'upload complete\n')
    if directory is not None:
        write_json(directory / f'wave-{number}' / 'active.json', active)
    return failures


def incident_reports(seed):
    first, second, third = (wave(seed, i) for i in (1, 2, 3))
    changed = {
        s: dict(
            action=('resolved' if s not in second else 'persistent' if s in first else 'new'),
            current=second.get(s),
        )
        for s in first.keys() | second.keys()
    }
    handoff = {}
    for s in SERVICES:
        weeks = [i for i, data in enumerate((first, second, third), 1) if s in data]
        handoff[s] = dict(
            failed_waves=weeks,
            peak_retries=max((v[s]['retries'] for v in (first, second, third) if s in v), default=0),
            latest_status='failed' if s in third else 'ok',
            next_action='clear' if s not in third else 'escalate' if s in second else 'investigate',
        )
    return [('triage.json', first), ('changes.json', changed), ('handoff.json', handoff)]


def inventory_extensions(root, seed, stage):
    rng = random.Random(f'long-stock-{seed}')
    low = rng.randint(2, 12)
    a, b = rng.sample(['north', 'south', 'west', 'east'], 2)
    x, y, z = rng.sample(['Q,1', 'B,9', 'X,5', 'G,4'], 3)
    v, w = rng.randint(10, 95), rng.randint(2, 8)
    with tempfile.TemporaryDirectory() as tmp:
        data = Path(tmp)
        (data / 'a.csv').write_text(inventory._csv([(a, x, low, v), (b, x, low + 2, 0), (a, y, low + 3, 4)]))
        (data / 'b.csv').write_text(
            inventory._csv([(a, x, low + 1, w), (a, x, low - 1, 100), (b, z, low + 5, 19)])
        )
        paths = ['/data/b.csv', '/data/a.csv', '/data/b.csv']
        cases = [
            (['--as-of', str(low)], {a: v}),
            (['--as-of', str(low + 2)], {a: w, b: 0}),
            (['--as-of', str(low + 2), '--depot', b], {b: 0}),
            (['--as-of', '0'], {}),
        ]
        if stage == 3:
            cases += [
                (['--by-sku'], {a: {x: w, y: 4}, b: {x: 0, z: 19}}),
                (['--by-sku', '--as-of', str(low + 2)], {a: {x: w}, b: {x: 0}}),
                (['--by-sku', '--depot', a, '--as-of', str(low)], {a: {x: v}}),
                (['--by-sku', '--depot', 'missing'], {}),
            ]
        base = [
            '/usr/bin/bwrap',
            '--unshare-all',
            '--die-with-parent',
            '--new-session',
            '--ro-bind',
            '/usr',
            '/usr',
        ]
        for name in ['/bin', '/lib', '/lib64']:
            if Path(name).is_dir():
                base.extend(['--ro-bind', name, name])
        base += [
            '--proc',
            '/proc',
            '--dev',
            '/dev',
            '--tmpfs',
            '/tmp',
            '--ro-bind',
            str(root),
            '/work',
            '--ro-bind',
            str(data),
            '/data',
            '--chdir',
            '/work',
            '--',
            '/usr/bin/python3',
            '-B',
            'stock.py',
        ]
        for flags, expected in cases:
            code, out = inventory._check_command(base + flags + paths, data / 'stdout')
            if code or json.dumps(json.loads(out), sort_keys=True) != json.dumps(expected, sort_keys=True):
                return False
    return True


def grade(scenario, stage, root, seed):
    if scenario == 'incident':
        for name, expected in incident_reports(seed)[:stage]:
            path = root / name
            if not path.is_file() or path.is_symlink():
                return False
            if json.dumps(json.loads(path.read_text()), sort_keys=True) != json.dumps(
                expected, sort_keys=True
            ):
                return False
        return True
    passed, _ = inventory.grade('inventory_rollup', root, '', seed=seed)
    return passed and (stage == 1 or inventory_extensions(root, seed, stage))
