"""Replay a successful UTF-8 test log through both modes of the checked task helper.

The check only copies bytes. A local stub creates one file in a disposable
checkout. Measure caller-visible output, including the handoff, review and
exit codes. No model calls. Do not publish the input log.
"""
import argparse
import gzip
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from compact import costs
from workflow_tokens import ENCODINGS, ROOT, tokenizers


def replay(log, root, encoders):
    work = root / 'work'
    work.mkdir()
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1', NO_COLOR='1',
               GIT_AUTHOR_DATE='2025-01-01T00:00:00Z', GIT_COMMITTER_DATE='2025-01-01T00:00:00Z',
               XDG_STATE_HOME=str(root))

    def run(*argv):
        return subprocess.run(argv, cwd=work, env=env, input=b'Create the requested file.',
                              stdout=subprocess.PIPE, check=True, timeout=30).stdout

    run('git', 'init', '-q', '-b', 'main')
    run('git', '-c', 'user.name=Test', '-c', 'user.email=test@example.org',
        'commit', '-qm', 'start', '--allow-empty')
    helper = [sys.executable, ROOT / 'tools/checked_task.py', '--no-context']
    commands = ['--check', sys.executable, '-c',
                'import shutil,sys; shutil.copyfileobj(open(sys.argv[1],"rb"),sys.stdout.buffer)', log,
                '--agent', sys.executable, '-c',
                'import sys; sys.stdin.read(); open("added", "wb").write(b"ok\\n"); print("Ready")']
    plain = run(*helper, *commands)
    (work / 'added').unlink()
    archive = root / 'checks.gz'
    reduced = run(*helper, '--log-gz', archive, *commands)
    # Both modes must contain the same exact concatenation of test and review bytes.
    saved = gzip.decompress(archive.read_bytes())
    if not saved.startswith(log.read_bytes()) or plain.count(saved) != 1:
        raise ValueError('verification evidence changed')
    # Use a stable path length for the otherwise random temporary checkout.
    reduced = reduced.replace(str(archive.resolve()).encode(), b'/work/checks.gz')
    return dict(input_bytes=log.stat().st_size, recovered_bytes=len(saved), compressed_bytes=archive.stat().st_size,
                ordinary=costs(plain, encoders), compressed=costs(reduced, encoders))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('log', type=Path)
    args = parser.parse_args()
    encoders = tokenizers()
    if set(encoders) != set(ENCODINGS):
        parser.error('requires both cached tiktoken encodings')
    with tempfile.TemporaryDirectory() as directory:
        print(json.dumps(replay(args.log.resolve(), Path(directory), encoders), indent=2))
