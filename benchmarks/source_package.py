"""One fresh ordinary-shell versus optional native grouped-reader package pair."""
import argparse
from functools import partial
import hashlib
import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import tempfile

import agent_adapter
import pytest_lifecycle as lifecycle
from agents import save_json
from source_refs_lifecycle import install
from warm_workflows import file_sha

HERE = Path(__file__).resolve().parent
SEED = 20261203
GUIDE = 'Optionally batch source reads with `r FILE [FIRST [LAST]] ...` (1-based inclusive) and recover an omitted span with `r @ID`.'
READER_SHA = '54f84af86a6bb934bb2b32a0edf93f2d08921822f3ab788fe20ee79312606e01'
CPU = {0, 1, 2, 3}


def make_plan(args):
    plan = lifecycle.make_plan(args)
    order = ['1-plain', '1-auto']
    random.Random(SEED).shuffle(order)
    digest = file_sha(args.reader)
    if digest != READER_SHA:
        raise ValueError('reader differs from the frozen merged production candidate')
    prompts = {name: list(plan['prompts']) for name in order}
    prompts['1-auto'][0] += '\n\n' + GUIDE
    hash_text = lambda text: hashlib.sha256(text.encode()).hexdigest()
    for name in ('source_package', 'source_refs_lifecycle', 'report_source_refs', 'report_pytest_lifecycle'):
        plan['harness_sha256'][name] = file_sha(HERE / (name + '.py'))
    plan.update(
        order=order, order_seed=SEED, prompts_by_arm=prompts, guide=GUIDE,
        prompt_sha256={name: [hash_text(p) for p in texts] for name, texts in prompts.items()},
        source_reader_sha256=digest, cpu_affinity=sorted(CPU),
        grader_sha256={p.name: file_sha(p) for p in sorted((HERE / 'dotenv_lifecycle').glob('*.py'))},
        treatment='Plain has no r executable, state or guide. Optional reader has a private r, private state and one first-stage sentence. Both have the same version 0.6.0 ordinary pytest reporter.',
        stages='Three independent milestone grades in one conversation per arm. One pair, no practice or retries.',
        secondary=['Stage and arm active wall seconds, startup, process wall seconds, provider requests',
                   'Input, cached input and output tokens, tool and shell calls, commands written',
                   'Source reader use, recoveries and returned markers, standalone token cost of the guide'],
        grading='Apply 187, 201 and 221 independent checks per arm after both model sessions. Report all outcomes. Undefined tokens per correct when there are zero correct arms in a group.',
    )
    return plan


def setup(reader, work, private, modules, name):
    ctx = lifecycle.context_for(private, modules, True)
    ctx['durable_events'] = True
    lifecycle.preflight(work, private, ctx)
    if name == '1-auto':
        state = private / 'reader-state'
        state.mkdir(mode=0o700)
        ctx.update(source_reader=reader, source_state=state, source_references=True)
        script = r"""
set -eu
cd "$(mktemp -d)"
seq 60 | sed 's/.*/line & of a byte exact previously seen source file/' > a
printf 'another file\n' > b
{ head -40 a | tail -20; cat b; } > expected
r a 21 40 b | cat > first
cmp first expected
r a 21 40 b | cat > again
grep -Ex '@[1-9][0-9]*' again >/dev/null
test "$(tail -1 again)" = 'another file'
printf 'changed\n' > a
r "$(head -1 again)" > recovered
head -20 expected | cmp recovered -
"""
    else:
        script = r"""
set -eu
for tool in r cops-read; do
    if command -v "$tool" >/dev/null; then exit 99; fi
    for dir in /usr/local/bin /usr/local/cops/build /usr/local/bench-bin "$HOME/.local/bin"; do
        test ! -e "$dir/$tool"
    done
done
test -z "${COPS_READ_SESSION:-}"
test ! -e /tmp/.reader-state
"""
    command, env = agent_adapter.shell_probe('control', work, private, script, context=ctx)
    result = subprocess.run(command, env=env, capture_output=True, timeout=40)
    (private / 'package-preflight.log').write_bytes(result.stdout + result.stderr)
    result.check_returncode()
    if name == '1-auto':
        shutil.rmtree(state)
        state.mkdir(mode=0o700)
    return ctx


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('plan', 'check', 'preflight', 'run'))
    parser.add_argument('--arm', choices=('1-plain', '1-auto'))
    for name in ('fixture', 'candidate', 'reader', 'out'):
        parser.add_argument('--' + name, required=True, type=Path)
    args = parser.parse_args()
    args.model, args.effort, args.timeout = 'gpt-6.2-sol', 'low', 900
    os.umask(0o077)
    for name in ('fixture', 'candidate', 'reader'):
        setattr(args, name, getattr(args, name).resolve(strict=True))
    args.out = args.out.resolve()
    plan = make_plan(args)
    record = args.out / 'plan.json'
    if args.action == 'plan':
        args.out.mkdir(mode=0o700, parents=True, exist_ok=False)
        save_json(record, plan)
        install(args.out, args, plan)
        (args.out / 'submissions').mkdir()
        print(file_sha(record), plan['order'])
        return 0
    if json.loads(record.read_text()) != plan:
        raise ValueError('inputs differ from the registered plan')
    for path, digest in [(args.out / 'reader', plan['source_reader_sha256']),
                         (args.out / 'modules' / '_run_observer.py', plan['harness_sha256']['pytest_observer']),
                         *((args.out / 'modules' / n, h) for n, h in plan['module_sha256'].items())]:
        if file_sha(path) != digest:
            raise ValueError('saved runner input differs from its registered digest')
    if args.action == 'check':
        print('Plan and artifacts verified')
        return 0
    configure = partial(setup, args.out / 'reader')
    if args.action == 'preflight':
        with tempfile.TemporaryDirectory(dir=args.out) as tmp:
            for name in plan['order']:
                private = Path(tmp) / name
                work = private / 'work'
                work.mkdir(parents=True)
                configure(work, private, args.out / 'modules', name)
        print('Both pytest entrypoints, ordinary-shell isolation, grouped reads and historical recovery verified')
        return 0
    if not args.arm or os.sched_getaffinity(0) != CPU:
        raise ValueError('run requires the registered arm and CPU affinity')
    before = plan['order'][:plan['order'].index(args.arm)]
    if any(not (args.out / 'submissions' / name / 'row.json').is_file() for name in before):
        raise ValueError('prior registered enrollment has no final receipt')
    plan['prompts'] = plan['prompts_by_arm'][args.arm]
    status = lifecycle.measure(args.arm, args, plan, args.out / 'modules', setup=configure)
    print(args.arm, status, flush=True)
    return int(status != 'completed')


if __name__ == '__main__':
    raise SystemExit(main())
