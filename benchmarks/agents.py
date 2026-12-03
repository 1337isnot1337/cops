"""Run serial, paired fresh CLI sessions. Plan and per-arm rows survive interruption.

A trusted local tasks module exports TASKS, build(task, directory, seed) -> prompt,
and grade(task, directory, final, *, seed) -> (bool, reason). Stateful fixtures may
also provide attempt(task, arm, directory, private_directory, seed), a context
manager, and grade_attempt(..., seed=seed, context=context).

A trusted local adapter exports launch(arm, directory, private_directory, prompt,
model, effort) -> (argv, env) and parse(private_directory, stdout_path) -> dict.
Stateful attempts pass context= to launch. The adapter owns provider isolation
and native usage extraction. Only whitelisted counters enter results.jsonl.
"""
import argparse
from contextlib import nullcontext
import fcntl
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import random
import shutil
import signal
import subprocess
import sys
import time
import traceback

HERE = Path(__file__).resolve().parent
PRIMER = 'Shell has cops. Run 8 KEYWORDS to find compact operations, 8 ID for operands. Use when helpful.'
ARMS = ('control', 'treatment')
COUNTERS = ('input_tokens', 'cached_input_tokens', 'output_tokens', 'tool_calls',
            'command_count', 'successful_shell_calls', 'cops_commands')


def load_module(path):
    path = path.resolve()
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[path.stem] = module
    sys.path.insert(0, str(path.parent))
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.pop(0)
    return module


def atomic_write(path, data):
    temp = path.with_suffix(path.suffix + '.tmp')
    temp.write_text(data, encoding='utf-8')
    temp.replace(path)


def save_json(path, value):
    atomic_write(path, json.dumps(value, ensure_ascii=False, indent=2) + '\n')


def fixture_hash(directory):
    digest = hashlib.sha256()
    for path in sorted(directory.rglob('*')):
        mode = path.lstat().st_mode
        if path.is_symlink():
            value = os.readlink(path)
        elif path.is_file():
            with path.open('rb') as contents:
                value = hashlib.file_digest(contents, 'sha256').hexdigest()
        elif path.is_dir():
            value = ''
        else:
            raise ValueError('fixture contains an unsupported file type')
        entry = [path.relative_to(directory).as_posix(), mode, value]
        digest.update(json.dumps(entry, ensure_ascii=True).encode() + b'\n')
    return digest.hexdigest()


def make_plan(args, tasks):
    names = list(tasks.TASKS) if args.tasks is None else args.tasks
    if len(set(names)) != len(names) or any(name not in tasks.TASKS for name in names):
        raise ValueError('unknown or duplicate task')
    if not names or len(set(args.seeds)) != len(args.seeds):
        raise ValueError('specify tasks and distinct fixture seeds')
    rng = random.Random(args.order_seed)
    order = list(names)
    rng.shuffle(order)
    first = rng.randrange(2)
    pairs = []
    for index, seed in enumerate(args.seeds):
        # An even-length block needs a rotation to reverse each task's order
        # next seed while still alternating every consecutive pair.
        rotation = index % 2 if len(order) % 2 == 0 else 0
        for task in order[rotation:] + order[:rotation]:
            which = (len(pairs) + first) % 2
            pairs.append(dict(pair=len(pairs) + 1, task=task, seed=seed,
                              arms=[ARMS[which], ARMS[1 - which]]))
    primer_bytes = (args.treatment_primer_file.read_bytes() if args.treatment_primer_file is not None
                   else PRIMER.encode('utf-8'))
    primer = primer_bytes.decode('utf-8')
    if not primer.strip() or '\0' in primer:
        raise ValueError('treatment primer must contain nonempty UTF-8 prompt text without NUL')
    files = dict(runner=Path(__file__), tasks=args.tasks_module, adapter=args.adapter)
    return dict(format=1, model=args.model, effort=args.effort, timeout=args.timeout,
                order_seed=args.order_seed, primer=primer, primer_sha256=hashlib.sha256(primer_bytes).hexdigest(),
                primer_bytes=len(primer_bytes), pairs=pairs,
                source_sha256={k: hashlib.sha256(p.read_bytes()).hexdigest() for k, p in files.items()})


def run_process(argv, env, cwd, private, timeout):
    with (private / 'stdout.jsonl').open('wb') as stdout, (private / 'stderr.log').open('wb') as stderr:
        start = time.monotonic_ns()
        timed_out = False
        proc = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                stdout=stdout, stderr=stderr, start_new_session=True)
        try:
            save_json(private / 'started.json', dict(pid=proc.pid))
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
        finally:
            # Include group cleanup in the timer and stop children left by
            # wrappers, including when a signal interrupted wait().
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait()
        elapsed = (time.monotonic_ns() - start) / 1e9
    return dict(exit_code=proc.returncode, timed_out=timed_out, wall_seconds=elapsed)


def set_metrics(row, parsed):
    for key in COUNTERS:
        value = parsed.get(key)
        if value is not None and (type(value) is not int or value < 0):
            raise ValueError(f'invalid {key}')
        row[key] = value
    input_tokens, cached, output = (row[key] for key in COUNTERS[:3])
    if input_tokens is not None and cached is not None:
        if cached > input_tokens:
            raise ValueError('cached input exceeds total input')
        row['uncached_input_tokens'] = input_tokens - cached
    if input_tokens is not None and output is not None:
        row['total_tokens'] = input_tokens + output
    row['usage_complete'] = None not in (input_tokens, cached, output)


def attempt(row, pairdir, private, tasks, adapter, args, prompt, primer):
    which, task, seed = row['arm'], row['task'], row['seed']
    work = private / 'work'
    shutil.copytree(pairdir / 'fixture', work, symlinks=True)
    if fixture_hash(work) != row['fixture_sha256']:
        raise ValueError('working copy differs from the original fixture')
    if which == 'treatment':
        prompt = primer + '\n\n' + prompt
    stateful = hasattr(tasks, 'attempt')
    manager = tasks.attempt(task, which, work, private, seed) if stateful else nullcontext()
    with manager as context:
        extra = {'context': context} if stateful else {}
        argv, env = adapter.launch(which, work, private, prompt, args.model, args.effort, **extra)
        row.update(run_process(argv, env, work, private, args.timeout))
        row['launched'] = True
        save_json(private / 'measurement.json', {k: row[k] for k in ('exit_code', 'timed_out', 'wall_seconds', 'launched')})
        if row['timed_out']:
            row['status'] = 'timeout'
        elif row['exit_code']:
            row['status'] = 'process_error'
        else:
            row['status'] = 'finished'
        parsed = adapter.parse(private, private / 'stdout.jsonl')
        metrics = {}
        try:
            set_metrics(metrics, parsed)
            leakage = parsed.get('baseline_leakage')
            if leakage is not None and type(leakage) is not bool:
                raise ValueError('invalid baseline_leakage')
            row.update(metrics, baseline_leakage=leakage)
        except (TypeError, ValueError):
            (private / 'metrics-error.txt').write_text(traceback.format_exc(), encoding='utf-8')
        final = parsed.get('final')
        if final is not None:
            if not isinstance(final, str):
                raise TypeError('adapter final must be a string or None')
            (private / 'answer.txt').write_text(final, encoding='utf-8')
            if hasattr(tasks, 'grade_attempt'):
                passed, reason = tasks.grade_attempt(task, work, final, seed=seed, context=context)
            else:
                passed, reason = tasks.grade(task, work, final, seed=seed)
            if type(passed) is not bool:
                raise TypeError('grader must return a boolean')
            row['answer_correct'] = passed
            (private / 'grade.txt').write_text(str(reason), encoding='utf-8')
        if row['status'] == 'finished' and not (final and final.strip()):
            row['status'] = 'incomplete'
        row['correct'] = row['status'] == 'finished' and row['answer_correct'] is True


def result_rows(out):
    paths = sorted((out / 'pairs').glob('*/*/row.json'))
    rows = [json.loads(path.read_text()) for path in paths]
    return sorted(rows, key=lambda row: (row['pair'], row['position']))


def run(args, plan, tasks, adapter):
    out = args.out
    planfile = out / 'plan.json'
    if args.resume:
        if json.loads(planfile.read_text()) != plan:
            raise ValueError('resume requires the original plan, options and source file hashes')
    else:
        save_json(planfile, plan)
    for pair in plan['pairs']:
        pairdir = out / 'pairs' / f"{pair['pair']:05d}"
        pairdir.mkdir(parents=True, exist_ok=True)
        prepared = pairdir / 'prepared.json'
        if not prepared.exists():
            # A cancelled fixture build has no recorded arms yet.
            fixture = pairdir / 'fixture'
            if fixture.exists():
                shutil.rmtree(fixture)
            fixture.mkdir()
            prompt = tasks.build(pair['task'], fixture, pair['seed'])
            if not isinstance(prompt, str):
                raise TypeError('fixture build must return a string')
            save_json(prepared, dict(prompt=prompt, fixture_sha256=fixture_hash(fixture)))
        fixture_info = json.loads(prepared.read_text(encoding='utf-8'))
        prompt = fixture_info['prompt']
        for position, arm in enumerate(pair['arms'], start=1):
            private = pairdir / str(position)
            record = private / 'row.json'
            if record.exists():
                continue
            row = {key: pair[key] for key in ('pair', 'task', 'seed')}
            row.update(fixture_sha256=fixture_info['fixture_sha256'], position=position, arm=arm, model=args.model, effort=args.effort,
                       status='interrupted', exit_code=None, timed_out=None, wall_seconds=None,
                       launched=None, baseline_leakage=None, answer_correct=None, correct=False, usage_complete=False,
                       uncached_input_tokens=None, total_tokens=None, **dict.fromkeys(COUNTERS))
            # The directory is a durable attempt marker. An interruption never
            # silently purchases a retry or erases a failed observation.
            if private.exists():
                measurement = private / 'measurement.json'
                if measurement.is_file():
                    row.update(json.loads(measurement.read_text()))
                elif (private / 'started.json').is_file():
                    row['launched'] = True
            else:
                private.mkdir()
                row['launched'] = False
                try:
                    attempt(row, pairdir, private, tasks, adapter, args, prompt, plan['primer'])
                except Exception:
                    (private / 'runner-error.txt').write_text(traceback.format_exc(), encoding='utf-8')
                    row['launched'] = row['launched'] or (private / 'started.json').is_file()
                    if row['status'] not in ('timeout', 'process_error'):
                        row['status'] = 'runner_error'
                    row['correct'] = False
            save_json(record, row)
            print(json.dumps(row, separators=(',', ':')), flush=True)
            write_results(out)
    write_results(out)


def write_results(out):
    lines = (json.dumps(row, separators=(',', ':')) + '\n' for row in result_rows(out))
    atomic_write(out / 'results.jsonl', ''.join(lines))


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--tasks-module', type=Path, default=HERE / 'agent_tasks.py')
    parser.add_argument('--adapter', type=Path, default=HERE / 'agent_adapter.py')
    parser.add_argument('--tasks', nargs='+', help='default: all task IDs in the fixture module')
    parser.add_argument('--treatment-primer-file', type=Path, help='exact UTF-8 text prepended in the treatment arm')
    parser.add_argument('--seeds', type=int, nargs='+', required=True)
    parser.add_argument('--order-seed', type=int, default=0)
    parser.add_argument('--model', required=True)
    parser.add_argument('--effort', required=True)
    parser.add_argument('--timeout', type=float, default=240, metavar='SECONDS')
    parser.add_argument('--out', type=Path, required=True, help='new private results directory')
    parser.add_argument('--resume', action='store_true', help='finish the same plan in --out')
    args = parser.parse_args()
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error('timeout must be positive and finite')
    os.umask(0o077)
    args.out = args.out.resolve()
    tasks, adapter = load_module(args.tasks_module), load_module(args.adapter)
    try:
        plan = make_plan(args, tasks)
        if not args.resume:
            args.out.mkdir(mode=0o700, parents=True)
        if args.out.stat().st_mode & 0o077 or args.out.stat().st_uid != os.getuid():
            raise ValueError('--out must be a private directory owned by the current user')
        with (args.out / 'run.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            run(args, plan, tasks, adapter)
    except (ValueError, OSError) as error:
        parser.exit(2, f'{parser.prog}: {error}\n')


if __name__ == '__main__':
    # A service stop should terminate the measured process group as Ctrl-C does.
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    main()
