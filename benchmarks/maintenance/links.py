"""Repeat the opening dotenv request with only the links and short rule enabled."""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile

from grade import command
from run import HERE, PLAN, ROOT, agent_adapter, digest, environment, fixture, save_json, session

ORDER = ('stock', 'links', 'links', 'stock', 'links', 'stock', 'stock', 'links')
REVISION = PLAN['projects']['dotenv'][1]


def setup(cases, private, policy):
    work = private / 'work'
    tree = fixture(cases / 'dotenv', work, REVISION)
    # Both arms get the observer and the same dependency directory. No reporter.
    context = environment(private, 'control', 'dotenv')
    context['links_only'] = True
    arm = 'control' if policy == 'stock' else 'treatment'
    return work, tree, arm, context


def check(cases):
    for policy in ('stock', 'links'):
        with tempfile.TemporaryDirectory() as tmp:
            private = Path(tmp)
            work, _, arm, context = setup(cases, private, policy)
            script = ('set -eu\n'
                      'test -z "${COPS_PYTEST-}"\n'
                      'test "$PYTEST_PLUGINS" = _run_observer\n'
                      'if command -v g; then exit 1; fi\n')
            if policy == 'links':
                script += 'command -v 29 53 114\n53 /bin/true\n'
            else:
                script += 'for cmd in cops 29 53 114; do if command -v "$cmd"; then exit 1; fi; done\n'
            script += 'PYTHONPATH=src python -m pytest -q'
            args, env = agent_adapter.shell_probe(arm, work, private, script, context=context)
            subprocess.run(args, env=env, cwd=work, check=True, timeout=120)
            receipt, = context['receipts'].iterdir()
            data = json.loads(receipt.read_text())
            if data['plugin_loaded'] or data['compact'] or data['status'] or not data['collected']:
                raise ValueError('unexpected pytest configuration')
            print(policy, data, flush=True)


def trial(cases, output, ordinal):
    policy = ORDER[ordinal - 1]
    private = output / str(ordinal)
    private.mkdir(mode=0o700, parents=True)
    work, tree, arm, context = setup(cases, private, policy)
    task = HERE / 'dotenv.txt'
    prompt = task.read_text().split('\n---\n', 1)[0].strip()
    rule = ROOT / 'prompts/cops-rules.md'
    if policy == 'links':
        prompt += '\n\n' + rule.read_text().strip()
    record = dict(ordinal=ordinal, policy=policy, tree=tree, task=digest(task), rule=digest(rule), status='running')
    target = private / 'record.json'
    save_json(target, record)
    print(ordinal, policy, tree, flush=True)
    with session(arm, work, private, PLAN['model'], PLAN['effort'], context=context) as (client, _):
        turn, _ = client.turn(prompt, PLAN['timeout_per_turn'])
    record.update(status=turn['status'], turn=turn)
    save_json(target, record)
    if record['status'] != 'completed':
        raise RuntimeError('incomplete session')
    with tempfile.TemporaryDirectory() as tmp:
        clean = Path(tmp) / 'release'
        if fixture(cases / 'dotenv', clean, REVISION) != tree:
            raise ValueError('release mismatch')
        for mode in ('upstream', 'acceptance'):
            args = command(clean, work, 'dotenv', mode)
            if mode == 'acceptance':
                args += ['-k', 'test_1_']
            with (private / (mode + '.log')).open('wb') as log:
                result = subprocess.run(args, env={}, cwd=tmp, timeout=120, stdin=subprocess.DEVNULL,
                                        stdout=log, stderr=subprocess.STDOUT)
                record[mode] = result.returncode
    save_json(target, record)
    print(turn['inputTokens'] + turn['outputTokens'], turn['cachedInputTokens'], turn['tool_calls'],
          turn['dispatches'], record['upstream'], record['acceptance'], flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('cases', type=Path)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--ordinal', type=int, choices=range(1, len(ORDER) + 1))
    args = parser.parse_args()
    if args.ordinal is None and args.output is None:
        check(args.cases.resolve())
    elif args.ordinal and args.output:
        trial(args.cases.resolve(), args.output.resolve(), args.ordinal)
    else:
        parser.error('supply both --output and --ordinal for a live session')
