"""Plan, check and run a three-arm python-dotenv release lifecycle."""
import argparse
import json
import os
from pathlib import Path

import dotenv_lifecycle as lifecycle
from warm_workflows import file_sha


ROUTES = {
    'baseline': 'For a named Python definition, 111 FILE lists definitions and 11 FILE START END reads the range. '
                'For compact pytest failures use python -m pytest -q --tb=short.',
    'candidate': 'For a named Python definition, 27 NAME FILE... reads its body. '
                 'For compact pytest failures use 26 [pytest args...].',
    'plain': 'For a named Python definition, rg -n locates it and sed -n reads its range. '
             'For compact pytest failures use python -m pytest -q --tb=short.',
}
FIRST = 'Batch independent shell reads when useful. All tools are optional.'
LATER = 'Batch independent shell reads when useful. Choose tools freely.'
HARNESS = ('compare_lifecycle', 'dotenv_lifecycle', 'agents', 'warm_session', 'warm_workflows',
           'warm_tasks', 'agent_coding_task', 'agent_adapter')


def runtime_manifest(root):
    paths = [root / 'build/cops', root / 'cops.py', *root.glob('cops_*.py'), *root.glob('src/cops_*.py')]
    for name in ('build/hash.so', 'build/mail_transport.so', 'Makefile'):
        if (root / name).is_file():
            paths.append(root / name)
    paths.extend(p for p in (root / 'native').glob('*') if p.suffix in ('.c', '.inc', '.py', '.h'))
    return {str(path.relative_to(root)): file_sha(path) for path in sorted(paths)}


def make_plan(args):
    if not ROUTES.keys() <= set(args.order) or len(set(args.order)) != len(args.order):
        raise ValueError('order must include each of baseline, candidate and plain once; practiced is optional')
    if not args.fixture.is_dir() or args.out.is_relative_to(args.fixture):
        raise ValueError('supply a fixture directory with the output directory outside it')
    briefs = [path.read_text().strip() for path in sorted(lifecycle.CASES.glob('*.txt'))]
    if len(briefs) != 3:
        raise ValueError('expected three maintenance briefs')
    return dict(model=args.model, effort=args.effort, seed=args.seed, timeout=args.timeout,
                order=args.order, fixture_sha256=lifecycle.fixture_hash(args.fixture),
                briefs={name: [briefs[0] + '\n\n' + ROUTES.get(name, ROUTES['candidate']) + ' ' + FIRST,
                               *(brief + '\n\n' + LATER for brief in briefs[1:])] for name in args.order},
                practice={name: 'symbols' if name == 'practiced' else 'inventory' for name in args.order},
                runtime_sha256={name: runtime_manifest(getattr(args, name)) for name in ('baseline', 'candidate')},
                harness_sha256={name: file_sha(lifecycle.ROOT / (name + '.py')) for name in HARNESS})


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('plan', 'check', 'run'))
    parser.add_argument('--old', dest='baseline', type=Path, required=True)
    parser.add_argument('--candidate', type=Path, required=True)
    parser.add_argument('--fixture', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--order', nargs='+', choices=[*ROUTES, 'practiced'], default=list(ROUTES))
    parser.add_argument('--model', default='gpt-6.2-sol')
    parser.add_argument('--effort', default='low')
    parser.add_argument('--seed', type=int, default=5301)
    parser.add_argument('--timeout', type=int, default=900)
    args = parser.parse_args(argv)
    args.out, args.fixture = args.out.resolve(), args.fixture.resolve()
    if args.timeout <= 0:
        parser.error('--timeout must be positive')
    os.umask(0o077)
    try:
        plan = make_plan(args)
        target = args.out / 'plan.json'
        if args.mode == 'plan':
            args.out.mkdir(mode=0o700, parents=True, exist_ok=False)
            lifecycle.save_json(target, plan)
            print(target)
            return 0
        if json.loads(target.read_text()) != plan:
            raise ValueError('inputs differ from the registered plan')
        if args.mode == 'check':
            print('Plan verified')
            return 0
        # Claim the whole run atomically. Existing submissions, including incomplete ones, survive a retry.
        submissions = args.out / 'submissions'
        submissions.mkdir(exist_ok=False)
        complete = True
        for name in args.order:
            runtime = 'candidate' if name == 'practiced' else name
            source = getattr(args, runtime, None)
            if source is not None:
                if runtime_manifest(source) != plan['runtime_sha256'][runtime]:
                    raise ValueError(f'{name} runtime changed before launch')
                os.environ['COPS_BENCH_SOURCE'] = str(source.resolve())
            else:
                os.environ.pop('COPS_BENCH_SOURCE', None)
            kind = 'control' if name == 'plain' else 'treatment'
            arm_args = argparse.Namespace(**vars(args))
            arm_args.out = submissions / name
            arm_args.practice_scenario = plan['practice'][name]
            lifecycle.measure(kind, arm_args, {**plan, 'briefs': plan['briefs'][name]})
            if source is not None and runtime_manifest(source) != plan['runtime_sha256'][runtime]:
                raise ValueError(f'{name} runtime changed during measurement')
            row = json.loads((arm_args.out / kind / 'row.json').read_text())
            complete = complete and row['status'] == 'completed'
        return 0 if complete else 1
    except (OSError, ValueError) as error:
        parser.exit(2, f'{parser.prog}: {error}\n')


if __name__ == '__main__':
    raise SystemExit(main())
