"""Measure real Git checkouts on a pipe and a foreground PTY (POSIX Python and Git).

Run with --out FILE. Sixteen identity smudges hold brief and long checkouts in
progress for at least 2.88 and 12.8 seconds. Wall times are descriptive; the
checks use the displayed records, hook results, branch, index and file contents.
File counts refer to the sixteen verified payloads; .gitattributes is also tracked.
"""

import argparse
import errno
import json
import os
from pathlib import Path
import pty
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time

FILES = 16
PAUSES = {'brief': 0.18, 'long': 0.80}
PROGRESS = re.compile(rb'(?:Updating files|Checking out files):[^\r\n]*')
HOOK_OUT = b'fixture hook stdout'
HOOK_ERR = b'fixture hook stderr'
SMUDGE = """import os,sys,time
data=sys.stdin.buffer.read()
with open(os.environ['FIXTURE_VISITS'],'ab') as f:f.write(data)
time.sleep(float(os.environ['FIXTURE_PAUSE']))
sys.stdout.buffer.write(data)
"""
HOOK = """#!/bin/sh
printf '%s\\n' 'fixture hook stdout'
printf '%s\\n' 'fixture hook stderr' >&2
printf '%s %s %s\\n' "$1" "$2" "$3" >> "$FIXTURE_HOOK"
exit "${FIXTURE_HOOK_STATUS:-0}"
"""


def run(command, cwd, env, terminal):
    if not terminal:
        p = subprocess.run(command, cwd=cwd, env=env, capture_output=True)
        return p.returncode, p.stdout, p.stderr
    # pty.fork supplies a foreground controlling terminal even when the outer process runs in CI.
    with tempfile.TemporaryFile() as out:
        pid, master = pty.fork()
        if pid == 0:
            try:
                os.chdir(cwd)
                with open(os.devnull, 'rb') as stdin:
                    os.dup2(stdin.fileno(), 0)
                os.dup2(out.fileno(), 1)
                os.execve(command[0], command, env)
            finally:
                os._exit(127)
        parts = []
        try:
            while True:
                try:
                    chunk = os.read(master, 8192)
                except OSError as e:
                    if e.errno == errno.EIO:
                        break
                    raise
                if not chunk:
                    break
                parts.append(chunk)
        finally:
            os.close(master)
            _, status = os.waitpid(pid, 0)
        out.seek(0)
        return os.waitstatus_to_exitcode(status), out.read(), b''.join(parts)


def git(repo, env, *args):
    return (
        subprocess.check_output([env['FIXTURE_GIT'], '-C', str(repo), *args], env=env, stderr=subprocess.PIPE)
        .decode()
        .strip()
    )


def init(root):
    repo = root / 'repo'
    repo.mkdir()
    home = root / 'home'
    home.mkdir()
    binary = shutil.which('git')
    if not binary:
        raise RuntimeError('Git is required')
    env = dict(
        PATH=os.environ['PATH'],
        HOME=str(home),
        XDG_CONFIG_HOME=str(home),
        LC_ALL='C',
        TERM='xterm',
        GIT_CONFIG_NOSYSTEM='1',
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_ATTR_NOSYSTEM='1',
        FIXTURE_GIT=binary,
        GIT_AUTHOR_DATE='2000-01-01T00:00:00Z',
        GIT_COMMITTER_DATE='2000-01-01T00:00:00Z',
    )
    git(repo, env, 'init', '-q', '-b', 'main')
    for key, value in [
        ('user.name', 'Fixture'),
        ('user.email', 'fixture@example.invalid'),
        ('checkout.workers', '1'),
        ('core.autocrlf', 'false'),
        ('commit.gpgSign', 'false'),
    ]:
        git(repo, env, 'config', key, value)
    sl = root / 'smudge.py'
    sl.write_text(SMUDGE)
    git(repo, env, 'config', 'filter.fixture.smudge', f'{shlex.quote(sys.executable)} {shlex.quote(str(sl))}')
    git(repo, env, 'config', 'filter.fixture.clean', 'cat')
    git(repo, env, 'config', 'filter.fixture.required', 'true')
    (repo / '.gitattributes').write_text('*.fixture filter=fixture\n')
    for i in range(FILES):
        (repo / f'{i:02}.fixture').write_text(f'payload {i:02}\n')
    git(repo, env, 'add', '.')
    git(repo, env, 'commit', '-qm', 'Populate deterministic checkout')
    hooks = root / 'hooks'
    hooks.mkdir()
    h = hooks / 'post-checkout'
    h.write_text(HOOK)
    h.chmod(0o755)
    git(repo, env, 'config', 'core.hooksPath', str(hooks))
    return repo, env


def checked(condition, message):
    if not condition:
        raise RuntimeError(message)


def hook_output(out, err):
    channels = {}
    for name, marker in [('stdout_marker', HOOK_OUT), ('stderr_marker', HOOK_ERR)]:
        found = [label for label, body in [('stdout', out), ('stderr', err)] if marker in body]
        checked(len(found) == 1, f'hook output disappeared or changed streams: {name}')
        channels[name] = found[0]
    return channels


def stable_lines(text, branch):
    return [
        line.decode().replace(branch, '<branch>')
        for line in text.splitlines()
        if line and not PROGRESS.match(line)
    ]


def measure(root, repo, env, index, operation, kind, delay, terminal, quiet=False, hook_status=0):
    dest = root / f'w{index}'
    branch = f'case-{index}'
    visits = root / f'visits-{index}'
    record = root / f'hook-{index}'
    local = {
        **env,
        'FIXTURE_VISITS': str(visits),
        'FIXTURE_PAUSE': str(PAUSES[kind]),
        'FIXTURE_HOOK': str(record),
        'FIXTURE_HOOK_STATUS': str(hook_status),
    }
    if delay is not None:
        local['GIT_PROGRESS_DELAY'] = str(delay)
    head = git(repo, env, 'rev-parse', 'HEAD')
    tree = git(repo, env, 'rev-parse', 'HEAD^{tree}')
    tracked = ['--track', '-b', branch, str(dest), 'main']
    if operation.startswith('checkout'):
        git(repo, env, 'worktree', 'add', '--no-checkout', *tracked)
        progress = ['--progress'] if operation == 'checkout --progress' else []
        args = ['-C', str(dest), 'checkout', *progress, '--force', branch]
    else:
        args = ['-C', str(repo), 'worktree', 'add', *(['-q'] if quiet else []), *tracked]
    t = time.monotonic()
    rc, out, err = run([env['FIXTURE_GIT'], *args], repo, local, terminal)
    seconds = round(time.monotonic() - t, 3)
    marks = hook_output(out, err)
    checked(rc == (1 if hook_status else 0), f'case {index}: unexpected exit {rc}, hook {hook_status}')
    prev, new, switched = record.read_text().strip().split()
    checked(new == head and switched == '1', f'case {index}: hook received wrong new commit or checkout flag')
    checked(prev in ('0' * len(head), head), f'case {index}: bad hook old commit')
    checked(
        sorted(visits.read_text().splitlines()) == [f'payload {i:02}' for i in range(FILES)],
        f'case {index}: slow checkout incomplete',
    )
    checked(
        all((dest / f'{i:02}.fixture').read_text() == f'payload {i:02}\n' for i in range(FILES)),
        f'case {index}: payload differs',
    )
    metadata = dict(
        head=git(dest, env, 'rev-parse', 'HEAD'),
        tree=git(dest, env, 'write-tree'),
        branch=git(dest, env, 'branch', '--show-current'),
        upstream=git(dest, env, 'rev-parse', '--abbrev-ref', '@{upstream}'),
        clean=not git(dest, env, 'status', '--porcelain'),
    )
    expected = dict(head=head, tree=tree, branch=branch, upstream='main', clean=True)
    checked(metadata == expected, f'case {index}: wrong checkout metadata {metadata}')
    records = git(repo, env, 'worktree', 'list', '--porcelain').split('\n\n')
    registered = [r for r in records if r.splitlines()[0] == 'worktree ' + str(dest)]
    checked(
        len(registered) == 1 and 'branch refs/heads/' + branch in registered[0].splitlines(),
        f'case {index}: registration differs',
    )
    meters = PROGRESS.findall(err)
    return dict(
        operation=operation,
        duration_class=kind,
        delay=delay,
        stderr='pty' if terminal else 'pipe',
        quiet=quiet,
        hook_status=hook_status,
        git_exit=rc,
        progress_records=len(meters),
        progress_bytes=sum(map(len, meters)),
        non_progress_stdout=stable_lines(out, branch),
        non_progress_stderr=stable_lines(err, branch),
        completed_meter=any(b'100%' in line for line in meters),
        preparing_worktree=b'Preparing worktree' in err,
        head_banner=b'HEAD is now at' in out + err,
        hook_channels=marks,
        checked_out_files=FILES,
        branch_tracking_and_registration=True,
        clean_index_and_payload=True,
        output_bytes=[len(out), len(err)],
        elapsed_seconds=seconds,
    )


def rejected(root, repo, env):
    rows = []
    for delay, quiet, terminal in [
        (None, False, True),
        (10, False, True),
        (None, True, True),
        (10, False, False),
    ]:
        extra = {'GIT_PROGRESS_DELAY': str(delay)} if delay is not None else {}
        prior = git(repo, env, 'worktree', 'list', '--porcelain')
        dest = root / 'rejected'
        rc, out, err = run(
            [
                env['FIXTURE_GIT'],
                'worktree',
                'add',
                *(['-q'] if quiet else []),
                '-b',
                'main',
                str(dest),
                'HEAD',
            ],
            repo,
            {**env, **extra},
            terminal,
        )
        diagnostic = next((l for l in err.splitlines() if l.startswith(b'fatal:')), b'')
        checked(
            rc != 0 and b'already exists' in diagnostic and b'main' in diagnostic,
            'duplicate-branch diagnostic missing',
        )
        checked(
            prior == git(repo, env, 'worktree', 'list', '--porcelain') and not dest.exists(),
            'failed add changed registrations',
        )
        rows.append(
            dict(
                delay=delay,
                quiet=quiet,
                stderr='pty' if terminal else 'pipe',
                exit=rc,
                diagnostic=diagnostic.decode(),
            )
        )
    checked(len({r['diagnostic'] for r in rows}) == 1, 'failure diagnostics differ')
    return rows


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    with tempfile.TemporaryDirectory() as d:
        root = Path(d).resolve()
        repo, env = init(root)
        cells = [
            ('worktree add', 'brief', None, True, False, 0),
            ('worktree add', 'brief', 10, True, False, 0),
            ('worktree add', 'brief', None, True, True, 0),
            ('worktree add', 'long', None, True, False, 0),
            ('worktree add', 'long', 10, True, False, 0),
            ('worktree add', 'long', None, True, True, 0),
            ('worktree add', 'brief', None, False, False, 0),
            ('worktree add', 'brief', 10, False, False, 0),
            ('checkout --progress', 'brief', None, False, False, 0),
            ('checkout --progress', 'brief', 10, False, False, 0),
            ('checkout --progress', 'long', 10, False, False, 0),
            ('checkout', 'brief', None, False, False, 0),
            ('checkout', 'brief', 10, False, False, 0),
            ('worktree add', 'brief', None, True, False, 1),
            ('worktree add', 'brief', 10, True, False, 1),
            ('worktree add', 'brief', None, True, True, 1),
        ]
        results = []
        for i, cell in enumerate(cells):
            results.append(measure(root, repo, env, i, *cell))
            print(
                f'{i+1}/{len(cells)} {cell[0]} {cell[1]} delay={cell[2]} quiet={cell[4]} updates={results[-1]["progress_records"]}',
                flush=True,
            )
        for row in results:
            if row['operation'] == 'worktree add' and row['stderr'] == 'pty' and not row['quiet']:
                expected_meter = row['delay'] is None or row['duration_class'] == 'long'
                checked(
                    row['completed_meter'] == expected_meter,
                    'expected a completed meter on long/default PTY or no meter during a brief delayed case; rerun on an idle host',
                )
            if row['operation'] == 'checkout --progress' and row['duration_class'] == 'long':
                checked(row['completed_meter'], 'long explicitly enabled progress did not reach completion')
            if row['quiet']:
                checked(not row['progress_records'], 'quiet checkout emitted a progress meter')
            if row['delay'] == 10:
                controls = [
                    c
                    for c in results
                    if c['operation'] == row['operation']
                    and c['duration_class'] == row['duration_class']
                    and c['stderr'] == row['stderr']
                    and c['hook_status'] == row['hook_status']
                    and c['delay'] is None
                    and not c['quiet']
                ]
                if controls:
                    for key in ('non_progress_stdout', 'non_progress_stderr', 'hook_channels', 'git_exit'):
                        checked(controls[0][key] == row[key], f'delay changed {key}')
        failures = rejected(root, repo, env)
        report = dict(
            git=git(repo, env, '--version'),
            fixture_head=git(repo, env, 'rev-parse', 'HEAD'),
            fixture_tree=git(repo, env, 'rev-parse', 'HEAD^{tree}'),
            files=FILES,
            seconds_per_file=PAUSES,
            cases=results,
            duplicate_branch=failures,
        )
        a.out.write_text(json.dumps(report, indent=2) + '\n')


if __name__ == '__main__':
    main()
