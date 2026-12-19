"""Run one matched maintenance trial on Linux using the existing Codex benchmark adapter."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))
import agent_adapter
from agents import save_json
from warm_session import session

PLAN = json.loads((HERE / 'plan.json').read_text())


def git(work, *args):
    return subprocess.check_output(['git', *args], cwd=work, text=True,
                                   env=dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")).strip()


def fixture(repo, target, revision):
    """Both arms see the corresponding release tree, without history or a remote."""
    if git(repo, 'rev-parse', revision + '^{commit}') != revision:
        raise ValueError('fixture revision mismatch')
    target.mkdir()
    git(target, 'init', '-q')
    objects = git(repo, 'rev-parse', '--path-format=absolute', '--git-path', 'objects')
    # Materialize the exact tree, including files with export-ignore attributes.
    alt = target / '.git/objects/info/alternates'
    alt.write_text(objects + '\n')
    tree = git(repo, 'rev-parse', revision + '^{tree}')
    git(target, 'read-tree', tree)
    git(target, 'checkout-index', '--all')
    git(target, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
        '-c', 'commit.gpgsign=false', 'commit', '-qm', 'Release snapshot')
    git(target, 'repack', '-adq')
    alt.unlink()
    if git(target, 'rev-parse', 'HEAD^{tree}') != tree or git(target, 'status', '--porcelain'):
        raise ValueError('prepared fixture differs from release')
    return tree


def environment(private, arm, project):
    overlay, receipts = private / 'overlay', private / 'pytest-results'
    deps = Path(os.environ['COPS_BENCH_DEPS']) / project
    if deps.is_dir():
        shutil.copytree(deps, overlay)
    else:
        overlay.mkdir()
    receipts.mkdir()
    shutil.copyfile(HERE.parent / 'pytest_observer.py', overlay / '_run_observer.py')
    if arm == 'treatment':
        for name in ('cops_pytest.py', 'cops_pytest_optin.py', 'cops_pytest_agent.py'):
            shutil.copyfile(ROOT / 'src' / name, overlay / name)
    return dict(kind='maintenance', overlay=overlay, receipts=receipts, durable_events=True)


def probe(repo, revision, arm, command):
    with tempfile.TemporaryDirectory() as tmp:
        private = Path(tmp)
        work = private / 'project'
        print(fixture(repo, work, revision), flush=True)
        context = environment(private, arm, repo.name)
        checks = 'set -eu\n'
        if arm == 'treatment':
            checks += 'command -v 29 53 114 g\n53 /bin/true\n'
        else:
            checks += 'for cmd in cops 29 53 114 g; do if command -v "$cmd";then exit 99;fi;done\n'
        args, env = agent_adapter.shell_probe(arm, work, private, checks + command, context=context)
        result = subprocess.run(args, env=env, cwd=work, timeout=180, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        sys.stdout.buffer.write(result.stdout)
        print('receipts', [json.loads(p.read_text()) for p in context['receipts'].iterdir()])
        return result.returncode


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def profile_rule(policy='usual'):
    short = (ROOT / 'prompts/cops-rules.md').read_text().strip()
    if policy == 'batch':
        prefix = 'Keep simple built-in reads and edits.'
        if not short.startswith(prefix):
            raise ValueError('expected the original profile rule for the batching comparison')
        short = 'Batch related checks in one shell call.' + short[len(prefix):]
    return short + '\nUse g for numbered searches and g --paths for file lists.\n'


def run(project, ordinal, cases, output, *, profile_source=None, opening=False, batching=False):
    repo, revision, _ = PLAN['projects'][project]
    if batching and (opening or profile_source is None):
        raise ValueError('batching requires --profile-source and all five requests')
    if opening and (project != 'dotenv' or profile_source is None):
        raise ValueError('the opening trial requires dotenv and --profile-source')
    order = PLAN['batch_order'] if batching else PLAN['order'] * (4 if opening else 1)
    if not 1 <= ordinal <= len(order):
        raise ValueError('ordinal outside trial order')
    policy = order[ordinal - 1]
    arm = 'control' if policy == 'stock' else 'treatment'
    rules = ROOT / 'prompts/cops-rules.md'
    task = HERE / (project + '.txt')
    prompts = task.read_text().strip().split('\n---\n')
    if len(prompts) != PLAN['turns']:
        raise ValueError('unexpected number of turns')
    if opening:
        prompts = prompts[:1]
    if arm == 'treatment' and profile_source is None:
        prompts[0] += '\n\n' + rules.read_text().strip()

    engine = Path(os.environ['COPS_BENCH_CODEX']).resolve(strict=True)
    version = subprocess.check_output([engine, '--version'], text=True).strip().split()[-1]
    expected = PLAN['source'] if profile_source is None else profile_source
    if version != PLAN['client'] or git(ROOT, 'rev-parse', 'HEAD') != expected:
        raise ValueError('wrong client or source revision')
    if Path(os.environ['COPS_BENCH_SOURCE']).resolve() != ROOT:
        raise ValueError('adapter points at a different source tree')
    folder = output / project
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    paths = [HERE / 'plan.json', HERE / 'run.py', task, HERE / (project + '_check.py'),
             rules, HERE.parent / 'agent_adapter.py', HERE.parent / 'pytest_observer.py',
             HERE.parent / 'warm_session.py', ROOT / 'build/cops', ROOT / 'build/cops-context']
    inputs = {path.name: digest(path) for path in paths}
    if profile_source is not None:
        inputs['profile_source'] = profile_source
    if opening or batching:
        inputs['opening' if opening else 'batching'] = True
        inputs['grade.py'] = digest(HERE / 'grade.py')
    deps = Path(os.environ['COPS_BENCH_DEPS']) / project
    inputs['dependencies'] = {str(p.relative_to(deps)): digest(p) for p in sorted(deps.rglob('*'))
                              if p.is_file() and p.suffix != '.pyc'}
    if ordinal > 1:
        previous = json.loads((folder / str(ordinal - 1) / 'record.json').read_text())
        if previous['inputs'] != inputs or previous['status'] == 'running':
            raise ValueError('unfinished previous arm or inputs changed')
    private = folder / str(ordinal)
    private.mkdir(mode=0o700)
    work = private / 'work'
    tree = fixture(cases / project, work, revision)
    context = environment(private, arm, project)
    if profile_source is not None:
        context['profile_rule'] = profile_rule(policy)
    record = dict(project=project, repo=repo, tree=tree, ordinal=ordinal, policy=policy,
                  inputs=inputs, status='running', turns=[])
    target = private / 'record.json'
    save_json(target, record)
    print(project, ordinal, policy, tree, flush=True)
    try:
        with session(arm, work, private, PLAN['model'], PLAN['effort'], context=context) as (client, startup):
            record['startup'] = startup
            for index, prompt in enumerate(prompts, start=1):
                row, _ = client.turn(prompt, PLAN['timeout_per_turn'])
                record['turns'].append(row)
                save_json(target, record)
                print('turn', index, row['status'], round(row['seconds'], 1),
                      row.get('inputTokens'), row.get('cachedInputTokens'), row.get('outputTokens'),
                      row['tool_calls'], row['dispatches'], flush=True)
                if row['status'] != 'completed':
                    record['status'] = row['status']
                    break
            else:
                record['status'] = 'completed'
    except BaseException as exc:
        record['status'] = type(exc).__name__
        raise
    finally:
        save_json(target, record)
    if record['status'] != 'completed':
        raise RuntimeError('incomplete arm, inspect private event record')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project', choices=PLAN['projects'])
    parser.add_argument('ordinal', type=int)
    parser.add_argument('--opening', action='store_true',
                        help='run only the opening dotenv request with the saved rule, ordinals 1 to 16')
    parser.add_argument('--batching', action='store_true',
                        help='compare two saved rules with the same tools in both sessions')
    parser.add_argument('--cases', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--profile-source', metavar='COMMIT',
                        help='use this full source revision and the saved user rule with compact search')
    args = parser.parse_args()
    run(args.project, args.ordinal, args.cases.resolve(), args.output.resolve(),
        profile_source=args.profile_source, opening=args.opening, batching=args.batching)
