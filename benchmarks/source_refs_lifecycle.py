"""Compare raw and referential source reads in four cold multi-stage releases."""

import argparse
import fcntl
from functools import partial
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

import agent_adapter
import pytest_lifecycle
from agents import save_json
from warm_workflows import file_sha

HERE = Path(__file__).resolve().parent
GUIDE = (
    "For source reads, prefer `r FILE [FIRST [LAST]]` (1-based inclusive); "
    "`r @ID` expands a returned reference. You can combine reads with other shell commands."
)
PROBE = """
set -eu
cd "$(mktemp -d)"
python -c 'print("".join(f"line {i:04d}: " + "abcdefghijklmnopqrstuvwxyz" * 4 + "\\n" for i in range(100)),end="")' > fixture
head -60 fixture | tail -40 > expected
r fixture 21 60 | cat > first
cmp expected first
r fixture 21 60 | cat > second
"""


def setup(reader, work, private, modules, name):
    enabled = name.endswith('-auto')
    ctx = pytest_lifecycle.context_for(private, modules, True)
    state = private / 'reader-state'
    state.mkdir(mode=0o700)
    ctx.update(source_reader=reader, source_state=state, source_references=enabled)
    pytest_lifecycle.preflight(work, private, ctx)
    # Piping these reads models the agent shell. Save their actual output
    # through a pipe so the native reader sees the same kind of destination.
    script = PROBE
    if enabled:
        script += """
grep -Ex '@[1-9][0-9]*(:[1-9][0-9]*-[1-9][0-9]*)?' second >/dev/null
printf 'changed\\n' > fixture
python - <<'END'
import re, subprocess, sys
from pathlib import Path
parts = []
for line in Path("second").read_bytes().splitlines(True):
    ref = line.rstrip(b"\\r\\n")
    if re.fullmatch(rb"@[1-9][0-9]*(?::[1-9][0-9]*-[1-9][0-9]*)?", ref):
        parts.append(subprocess.check_output(["r", ref.decode("ascii")]))
    else:
        parts.append(line)
if b"".join(parts) != Path("expected").read_bytes():
    raise SystemExit("historical source recovery differs")
END
"""
    else:
        script += 'cmp expected second\n'
    command, env = agent_adapter.shell_probe(
        'control', work, private, script, context=ctx
    )
    check = subprocess.run(command, env=env, capture_output=True, timeout=30)
    (private / 'reader-preflight.log').write_bytes(check.stdout + check.stderr)
    check.check_returncode()
    # Start the paid session with an empty state; mounts and permissions stay
    # identical regardless of group. The probe never touched the target checkout.
    shutil.rmtree(state)
    state.mkdir(mode=0o700)
    return ctx


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=('plan', 'check', 'preflight', 'run'))
    for name in ('fixture', 'candidate', 'reader', 'out'):
        p.add_argument('--' + name, type=Path, required=True)
    p.add_argument('--model', default='gpt-6.2-sol')
    p.add_argument('--effort', default='low')
    p.add_argument('--timeout', type=int, default=900)
    p.add_argument(
        '--arm',
        choices=pytest_lifecycle.ORDER,
        help='run only the next registered arm, useful for persistent per-arm jobs',
    )
    args = p.parse_args()
    if args.arm and args.action != 'run':
        p.error('--arm applies only to run')
    if args.timeout < 1:
        p.error('timeout must be positive')
    os.umask(0o077)
    args.out = args.out.resolve()
    for name in ('fixture', 'candidate', 'reader'):
        setattr(args, name, getattr(args, name).resolve(strict=True))
    plan = pytest_lifecycle.make_plan(args)
    plan['prompts'][0] += '\n\n' + GUIDE
    plan['source_reader_sha256'] = file_sha(args.reader)
    plan['harness_sha256']['source_refs_lifecycle'] = file_sha(Path(__file__))
    for name in ('report_source_refs', 'report_pytest_lifecycle'):
        plan['harness_sha256'][name] = file_sha(HERE / (name + '.py'))
    plan.update(
        treatment='Same native source reader in each arm. Only the enabled arms set COPS_READ_SESSION. '
        'Both groups receive the stable compact pytest plugin and identical reader instructions.',
        stages='Three scored milestones in one conversation. Fresh independent agent and workspace per enrollment, zero practice.',
        secondary=[
            'Active seconds',
            'provider requests and token components',
            'calls and written commands',
            'use of ordinary and compact source readers, visible reference markers and recovery attempts',
            'o200k_base token difference after expanding observed stdout marker lines against saved state',
        ],
        grading='After all four agents finish, grade all 12 saved milestones serially at ordinary priority, '
        'using the held-out verifier with unchanged CLI timeouts. Retain all failures; no model retries.',
    )
    record = args.out / 'plan.json'
    try:
        if args.action == 'plan':
            args.out.mkdir(mode=0o700, parents=True, exist_ok=False)
            save_json(record, plan)
            print(record)
            return 0
        if json.loads(record.read_text()) != plan:
            raise ValueError('inputs differ from the registered plan')
        if args.action == 'check':
            print('Plan verified')
            return 0
        if args.action == 'preflight':
            with tempfile.TemporaryDirectory(dir=args.out) as tmp:
                dst = Path(tmp)
                modules, reader = install(dst, args, plan)
                for n in ('1-plain', '1-auto'):
                    private = dst / n
                    private.mkdir()
                    work = private / 'work'
                    work.mkdir()
                    setup(reader, work, private, modules, n)
            print(
                'Raw, reference, historical recovery and common pytest preflights passed'
            )
            return 0
        with (args.out / 'enrollment.lock').open('a') as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ValueError('enrollment is already running') from None
            submissions = args.out / 'submissions'
            submissions.mkdir(exist_ok=True)
            remaining = [n for n in plan['order'] if not (submissions / n).exists()]
            if args.arm and remaining[:1] != [args.arm]:
                raise ValueError(
                    'the specified arm is not the next unstarted enrollment'
                )
            if not remaining:
                raise ValueError('all arms have already started')
            modules, reader = install(args.out, args, plan)
            statuses = []
            for name in ([args.arm] if args.arm else remaining):
                status = pytest_lifecycle.measure(
                    name, args, plan, modules, setup=partial(setup, reader)
                )
                print(name, status, flush=True)
                statuses.append(status)
            return 0 if all(s == 'completed' for s in statuses) else 1
    except (OSError, ValueError) as exc:
        p.exit(2, f'{p.prog}: {exc}\n')


def install(dst, args, plan):
    modules = dst / 'modules'
    modules.mkdir(exist_ok=True)
    reader = dst / 'reader'
    files = [
        (args.reader, reader, plan['source_reader_sha256']),
        (
            HERE / 'pytest_observer.py',
            modules / '_run_observer.py',
            plan['harness_sha256']['pytest_observer'],
        ),
    ]
    files.extend(
        (args.candidate / n, modules / n, h) for n, h in plan['module_sha256'].items()
    )
    for src, target, digest in files:
        if not target.exists():
            # A killed setup can be restarted without accepting a partial artifact.
            with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as tmp:
                with src.open('rb') as stream:
                    shutil.copyfileobj(stream, tmp)
            path = Path(tmp.name)
            try:
                path.chmod(0o500 if target == reader else 0o400)
                if file_sha(path) != digest:
                    raise ValueError('registered input changed during setup')
                path.replace(target)
            finally:
                path.unlink(missing_ok=True)
        elif file_sha(target) != digest:
            raise ValueError('existing frozen artifact differs from registered input')
    return modules, reader


if __name__ == '__main__':
    raise SystemExit(main())
