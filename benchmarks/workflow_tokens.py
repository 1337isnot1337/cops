"""Offline CLI cost only. Run with Python 3.14, Git, ripgrep and jq.

Each workflow starts with the same question and read-only inputs for both arms.
Charge the shell spelling (without Enter), stdout and stderr separately, in full,
for each attempt. Exclude fixture setup, answer grading, prompts, tool wrappers
and model usage. The numeric commands run this checkout's Python CLI.

By default, use tiktoken with locally cached ranks only. --check skips tiktoken.
UTF-8 bytes are reported independently and are never substituted for tokens.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
ENCODINGS = ('o200k_base', 'cl100k_base')
FIELDS = ('command', 'stdout', 'stderr')


def cached_ranks(url, expected_hash=None):
    # tiktoken's normal cache miss downloads ranks and writes them to disk.
    cache = os.environ.get('TIKTOKEN_CACHE_DIR', os.environ.get('DATA_GYM_CACHE_DIR'))
    if cache == '':
        raise FileNotFoundError
    directory = Path(cache) if cache else Path(tempfile.gettempdir()) / 'data-gym-cache'
    data = (directory / hashlib.sha1(url.encode()).hexdigest()).read_bytes()
    if expected_hash and hashlib.sha256(data).hexdigest() != expected_hash:
        raise ValueError('invalid cached ranks')
    return data


def tokenizers():
    try:
        import tiktoken
    except ImportError:
        return {}
    available = {}
    with patch('tiktoken.load.read_file_cached', cached_ranks):
        for name in ENCODINGS:
            try:
                available[name] = tiktoken.get_encoding(name)
            except (OSError, ValueError):
                continue
    return available


def setup(root):
    bin_dir = root / 'bin'
    bin_dir.mkdir()
    (bin_dir / 'python3').symlink_to(sys.executable)
    for number in ('29', '32', '51', '20', '3'):
        (bin_dir / number).symlink_to(ROOT / 'cops.py')
    env = dict(PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}", HOME=str(root),
               TMPDIR=str(root), LC_ALL='C', PYTHONDONTWRITEBYTECODE='1',
               GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull)

    def git(*args):
        subprocess.run(['git', *args], cwd=root, env=env, check=True, capture_output=True)

    git('init', '-q', '--template=', '--object-format=sha1', '-b', 'main')
    config = root / 'worker.toml'
    config.write_text('workers = 4\ntimeout = 45\n')
    (root / 'notes.md').write_text('Allow slower upstream responses.\n')
    git('add', 'worker.toml', 'notes.md')
    config.write_text('workers = 4\ntimeout = 90\n')

    app = root / 'app'
    app.mkdir()
    (app / 'worker.py').write_text('from .outbox import deliver\n\ndef process(job):\n'
                                   '    return deliver(job.send)\n')
    (app / 'outbox.py').write_text("""from time import sleep


def deliver(send):
    for attempt in range(8):
        if send():
            return True
        sleep(retry_delay(attempt))
    return False


def retry_delay(attempt):
    return min(2 ** attempt, 30)
""")
    (root / 'worker.log').write_text("""INFO job J11 completed
Traceback (most recent call last):
  File "worker.py", line 42, in run
    dispatch(job)
  File "queue.py", line 17, in dispatch
    raise RuntimeError(message)
RuntimeError: job J21 failed
""")
    (root / 'current.json').write_text(json.dumps({'J22': {'service': 'api', 'code': 503}}))
    (root / 'archive.json').write_text(json.dumps({
        'J11': {'service': 'index', 'code': 200}, 'J21': {'service': 'upload', 'code': 504},
    }))
    return env


def source(run, cops):
    """How many attempts can deliver make, which helper delays retries and what is its cap?"""
    def body(name):
        if cops:
            return run('29', '-r0', name, 'app')
        return run('rg', '-IA5', f'^def {name}', 'app')

    caller = body('deliver')
    attempts = re.search(r'range\((\d+)\)', caller)[1]
    helper = re.search(r'sleep\((\w+)\(', caller)[1]
    cap = re.search(r'return min\(.*?, (\d+)\)', body(helper))[1]
    return dict(attempts=int(attempts), helper=helper, cap_seconds=int(cap))


def review(run, cops):
    """Which paths are staged and what worker count and timeout would be committed?"""
    listing = run('32', '--staged') if cops else run('git', 'diff', '--cached', '--name-only')
    paths = listing.splitlines()
    config, = [path for path in paths if path.endswith('.toml')]
    if cops:
        diff = run('51', '--staged', '-p', '-U0', '-g', config)
    else:
        diff = run('git', 'diff', '--cached', '-U0', config)
    workers = re.search(r'^\+workers = (\d+)$', diff, re.M)[1]
    timeout = re.search(r'^\+timeout = (\d+)$', diff, re.M)[1]
    return dict(paths=paths, workers=int(workers), timeout=int(timeout))


def triage(run, cops):
    """Which job failed last, in which frame, and what service and status did it record?"""
    trace = run('20', 'worker.log') if cops else run('tail', '-n3', 'worker.log')
    job = re.search(r'RuntimeError: job (\w+) failed', trace)[1]
    file, line, function = re.search(r'(\w+\.py)(?::|", line )(\d+),? in (\w+)', trace).groups()

    def lookup(path, status):
        if cops:
            return run('3', path, job, status=status).removeprefix(f'{job}: ')
        return run('jq', '-ce', f'.{job}', path, status=status)

    missing = lookup('current.json', 1)
    if missing.strip() != (f'Missing: {job}' if cops else 'null'):
        raise ValueError(f'unexpected lookup failure: {missing!r}')
    record = json.loads(lookup('archive.json', 0))
    return dict(job=job, frame=f'{file}:{line} in {function}', **record)


WORKFLOWS = {
    source: dict(attempts=8, helper='retry_delay', cap_seconds=30),
    review: dict(paths=['notes.md', 'worker.toml'], workers=4, timeout=45),
    triage: dict(job='J21', frame='queue.py:17 in dispatch', service='upload', code=504),
}


def measure(steps, encoders):
    def counts(size):
        parts = {key: sum(size(step[key]) for step in steps) for key in FIELDS}
        return dict(**parts, total=sum(parts.values()))

    return {'utf8_bytes': counts(lambda s: len(s.encode())), **{
        name: counts(lambda s: len(enc.encode_ordinary(s))) for name, enc in encoders.items()
    }}


def execute(root, env, workflow, cops):
    steps = []

    def run(*argv, status=0):
        result = subprocess.run(argv, cwd=root, env=env, capture_output=True, timeout=15)
        step = dict(command=shlex.join(argv), status=result.returncode,
                    stdout=result.stdout.decode(), stderr=result.stderr.decode())
        steps.append(step)
        if result.returncode != status:
            raise RuntimeError(f'expected exit {status}, got {step}')
        return step['stdout']

    return workflow(run, cops), steps


def benchmark(encoders):
    workflows = {}
    all_steps = {'ordinary': [], 'cops': []}
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        env = setup(root)
        for workflow, expected in WORKFLOWS.items():
            case = workflows[workflow.__name__] = {'question': workflow.__doc__}
            for arm, history in all_steps.items():
                answer, steps = execute(root, env, workflow, arm == 'cops')
                if answer != expected:
                    raise ValueError(f'{workflow.__name__} {arm}: {answer} != {expected}')
                case[arm] = dict(answer=answer, steps=steps, cost=measure(steps, encoders))
                history.extend(steps)
    return dict(scope='CLI only: command + stdout + stderr per attempt',
                counted_encodings=list(encoders),
                totals={arm: measure(steps, encoders) for arm, steps in all_steps.items()},
                workflows=workflows)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='check answers without loading tiktoken')
    args = parser.parse_args()
    print(json.dumps(benchmark({} if args.check else tokenizers()), indent=2))
