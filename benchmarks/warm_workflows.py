"""Run paired, same-thread practice and graded long workflows on a Linux host."""

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import shutil
import traceback

import agents
from warm_session import session
import warm_tasks as tasks


def file_sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def schedule(seeds):
    for i, seed in enumerate(seeds):
        for j, scene in enumerate(tasks.SCENARIOS):
            arms = ['control', 'treatment'] if (i + j) % 2 == 0 else ['treatment', 'control']
            yield dict(pair=2 * i + j + 1, scenario=scene, seed=seed, arms=arms)


def ops(private):
    file = private / 'dispatch-meter/operations'
    return [line.split() for line in file.read_text().splitlines()] if file.exists() else []


def record_turn(agent, prompt, stage, arm, row, private, timeout):
    before = len(ops(private))
    metrics, final = agent.turn(prompt, timeout)
    observed = ops(private)[before:]
    if arm == 'treatment' and len(observed) != metrics['dispatches']:
        raise RuntimeError('dispatch records disagree')
    metrics.update(
        stage=stage,
        operations=dict(Counter(n for n, _ in observed)),
        passed_operations=sorted({n for n, rc in observed if rc == '0'}),
    )
    row['turns'].append(metrics)
    (private / f'{stage}-answer.txt').write_text(final)
    return metrics, final


def conduct(agent, row, pairdir, private, work, args):
    scene, seed, arm = row['scenario'], row['seed'], row['arm']
    prompt, expected = tasks.practice(work, scene, seed, arm)
    for attempt in range(2):
        note = (
            '' if not attempt else 'The practice answer or operations were incomplete. Repeat the exercise. '
        )
        metrics, final = record_turn(
            agent, note + prompt, f'practice{attempt+1}', arm, row, private, args.timeout
        )
        try:
            right = tasks.read_answer(final) == expected
        except (ValueError, TypeError):
            right = False
        metrics['correct'] = (
            metrics['status'] == 'completed'
            and right
            and metrics['successful_shell_calls'] > 0
            and (arm == 'control' or tasks.IDS[scene] <= set(metrics['passed_operations']))
        )
        if metrics['correct']:
            row['practice_passed'] = True
            break
    if not row['practice_passed']:
        row['status'] = 'practice_failed'
        return
    # Keep the mounted workspace inode but discard all scratch files from practice.
    for item in work.iterdir():
        if item.is_dir() and not item.is_symlink():
            shutil.rmtree(item)
        else:
            item.unlink()
    template = pairdir / 'base'
    shutil.copytree(template, work, dirs_exist_ok=True, symlinks=True)
    row['base_sha256'] = agents.fixture_hash(work)
    if row['base_sha256'] != agents.fixture_hash(template):
        raise RuntimeError('initial scored workspace differs from the paired fixture')
    for stage in (1, 2, 3):
        if scene == 'incident':
            if stage > 1:
                wave = f'wave-{stage}'
                shutil.copytree(pairdir / wave, work / wave)
                if agents.fixture_hash(work / wave) != agents.fixture_hash(pairdir / wave):
                    raise RuntimeError('new wave failed fixture hash check')
            prompt = tasks.INCIDENT_PROMPTS[stage - 1]
        else:
            prompt = tasks.INVENTORY_PROMPTS[stage - 1]
        if args.practiced_route:
            read_work = (
                'read the active state fields and extract the failed-run log evidence'
                if scene == 'incident'
                else 'locate the relevant Python definitions and inspect the source you will change'
            )
            prompt += (
                ' For this milestone use the shell operations you demonstrated in practice to '
                + read_work
                + '. Use them on substantive task inputs. Batch or loop over files freely, '
                'and use ordinary commands or scripts for other parts of the work.'
            )
            if scene == 'incident':
                prompt += ' Write each requested JSON report at the workspace root.'
        metrics, final = record_turn(agent, prompt, f'scored{stage}', arm, row, private, args.timeout)
        try:
            metrics['correct'] = bool(
                final.strip() and metrics['status'] == 'completed' and tasks.grade(scene, stage, work, seed)
            )
        except (ValueError, UnicodeError):
            metrics['correct'] = False
        if metrics['status'] != 'completed':
            row['status'] = 'turn_failed'
            return
        agents.save_json(private / 'progress.json', row)
    row['correct'] = all(t['correct'] for t in row['turns'] if t['stage'].startswith('scored'))
    row['status'] = 'finished'


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--seeds', nargs='+', type=int, default=[4011, 4012])
    ap.add_argument(
        '--practiced-route', action='store_true', help='request the practiced reads during scoring'
    )
    ap.add_argument('--model', default='gpt-6.2-sol')
    ap.add_argument('--effort', default='low')
    ap.add_argument('--timeout', type=int, default=240, help='seconds per turn')
    args = ap.parse_args()
    if len(args.seeds) != len(set(args.seeds)) or args.timeout <= 0:
        ap.error('supply distinct seeds and a positive timeout')
    os.umask(0o077)
    args.out = args.out.resolve()
    args.out.mkdir(parents=True)
    src = Path(__file__).resolve().parent
    runtime = Path(os.environ.get('COPS_BENCH_SOURCE', src.parent)).resolve()
    plan = dict(
        practiced_route=args.practiced_route,
        model=args.model,
        effort=args.effort,
        timeout=args.timeout,
        pairs=list(schedule(args.seeds)),
        source_sha256={
            f: file_sha(src / f)
            for f in (
                'warm_workflows.py',
                'warm_session.py',
                'warm_tasks.py',
                'agents.py',
                'agent_adapter.py',
                'agent_coding_task.py',
            )
        },
        runtime_sha256=file_sha(runtime / 'build/cops'),
    )
    agents.save_json(args.out / 'plan.json', plan)
    for pair in plan['pairs']:
        parent = args.out / f"pair-{pair['pair']}"
        template = parent / 'base'
        template.mkdir(parents=True)
        if pair['scenario'] == 'inventory':
            tasks.inventory.build('inventory_rollup', template, pair['seed'])
        else:
            for i in (1, 2, 3):
                tasks.wave(pair['seed'], i, template if i == 1 else parent)
        for position, arm in enumerate(pair['arms'], 1):
            private = parent / arm
            work = private / 'work'
            work.mkdir(parents=True)
            row = {k: pair[k] for k in ('pair', 'scenario', 'seed')}
            row.update(
                arm=arm,
                position=position,
                status='starting',
                practice_passed=False,
                correct=False,
                turns=[],
                startup_seconds=None,
                base_sha256=None,
            )
            try:
                with session(arm, work, private, args.model, args.effort) as (agent, startup):
                    row.update(startup_seconds=startup, thread_id=agent.thread)
                    conduct(agent, row, parent, private, work, args)
            except TimeoutError:
                row['status'] = 'timeout'
                (private / 'error.log').write_text(traceback.format_exc())
            except Exception:
                (private / 'error.log').write_text(traceback.format_exc())
                row['status'] = 'infrastructure_error'
            agents.save_json(private / 'row.json', row)
            with (args.out / 'results.jsonl').open('a') as report:
                print(json.dumps(row, separators=(',', ':')), file=report)
            print(
                pair['pair'],
                pair['scenario'],
                arm,
                row['status'],
                row['practice_passed'],
                row['correct'],
                flush=True,
            )


if __name__ == '__main__':
    main()
