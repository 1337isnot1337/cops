"""Use as both adapter and task for a checked, read-only repeat of the two-module edit.

Both sides use checked_task.py with identical checks and one repair opportunity.
Only the treatment receives working tree reads. The worker sees a read-only mount
of the original fixture (or its current repair state) and no COPS installation.
"""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import agent_adapter
import agent_maintenance_task as edit
from agents import COUNTERS
from agent_click_task import _sandbox


TASKS = edit.TASKS
READS = (
    '11 src/cops_source.py 1 8',
    '29 -r0 add_source,render,source_read src/cops_source.py',
    '29 -C3 -e "focus =|locations|rows.append|definitions|references|emit[(]" read_sources src/cops_source.py',
    '11 src/cops_verify.py',
    '27 positive_int,page_number src/cops_core.py',
    '27 stream_edges src/cops_reads.py',
    '11 tests/test_portable_focus_diff.py 1 35',
    '11 tests/test_portable_verify.py 1 30',
)


def build(task, directory, seed):
    issue = edit.build(task, directory, seed).split('Run python3 -B')[0]
    return issue + """Other relevant code includes positive_int and page_number in src/cops_core.py, stream_edges
in src/cops_reads.py and the two existing test modules. The caller runs unittest discovery and
Git checks. Return a single patch under the instructions below, without changing files yourself."""


def launch(arm, directory, private_directory, prompt, model, effort, *, reads=READS, pytest=False):
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1', PYTHONDONTWRITEBYTECODE='1')
    for cmd in (['init', '-q'], ['add', '-f', '.'],
                ['-c', 'user.name=Benchmark', '-c', 'user.email=bench@example.org', 'commit', '-qm', 'fixture']):
        subprocess.run(['git', *cmd], cwd=directory, env=env, check=True, timeout=20)
    root = Path(env.get('COPS_BENCH_SOURCE', HERE.parent)).resolve(strict=True)
    task = Path(private_directory) / 'issue.txt'
    task.write_text(prompt, encoding='utf-8')
    selector = ['--no-context'] if arm == 'control' else [arg for read in reads for arg in ('-R', read)]
    # The caller runs submitted tests in a separate offline namespace.
    verify = _sandbox([(directory, '/work')], '/work') + ['-m']
    if pytest:
        verify = ['PYTHONPATH=/work/src', 'PYTEST_DISABLE_PLUGIN_AUTOLOAD=1', *verify,
                  'pytest', '-q', '-p', 'no:cacheprovider',
                  '-W', 'ignore:Passing a non-Collection iterable to parametrize is deprecated', 'tests']
    else:
        verify.extend(('unittest', 'discover', '-s', 'tests'))
    args = [sys.executable, '-IBS', root / 'tools/checked_task.py', '--task-file', task, *selector,
            '--proposal', '--precheck', '--attempts', '2', '--check', 'env', '-i', 'PATH=' + os.defpath,
            'LANG=C.UTF-8', 'HOME=/tmp', 'COPS_SOURCE_CACHE=0', *verify, '--agent',
            sys.executable, '-IBS', Path(__file__).resolve(), private_directory, model, effort]
    return args, env


def worker(private, model, effort):
    lane = Path(private)
    attempt = lane / ('second' if (lane / 'first').exists() else 'first')
    attempt.mkdir(mode=0o700)
    prompt = sys.stdin.buffer.read()
    (attempt / 'prompt.txt').write_bytes(prompt)
    argv, env = agent_adapter.launch('control', Path.cwd(), attempt, prompt.decode(), model, effort, read_only=True)
    path = attempt / 'stdout.jsonl'
    with path.open('wb') as out, (attempt / 'stderr.log').open('wb') as err:
        rc = subprocess.run(argv, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=err).returncode
    (attempt / 'exit').write_text(str(rc))
    final = agent_adapter.parse(attempt, path)['final']
    if rc or not final:
        return rc or 1
    sys.stdout.buffer.write(final.encode())
    return 0


def parse(private_directory, stdout_path):
    rows = []
    for name in ('first', 'second'):
        attempt = Path(private_directory) / name
        if attempt.exists():
            rows.append(agent_adapter.parse(attempt, attempt / 'stdout.jsonl'))
    if not rows or any(r['baseline_leakage'] is not False for r in rows):
        raise ValueError('expected isolated workers')
    return dict(final=rows[-1]['final'], baseline_leakage=False,
                **{key: sum(r[key] for r in rows) for key in COUNTERS})


def grade(task, directory, final, *, seed):
    with tempfile.TemporaryDirectory() as tmp:
        submitted = Path(tmp) / 'submitted'
        shutil.copytree(directory, submitted, symlinks=True, ignore=shutil.ignore_patterns('.git'))
        return edit.grade(task, submitted, final, seed=seed)


if __name__ == '__main__':
    sys.exit(worker(*sys.argv[1:]))
