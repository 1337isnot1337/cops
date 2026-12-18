"""Compare index reads for an active agent against preparing the complete prompt."""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile

from behavior_context import cases, git, windows
from related import brief
from workflow_tokens import ENCODINGS, ROOT, tokenizers


def compare(samples, encoders):
    totals = {key: Counter() for key in encoders}
    count = 0
    for root, task, before, after in samples:
        def read(args):
            reply = subprocess.check_output([sys.executable, ROOT / 'cops.py', '52', *args],
                                            input=task if args[-1] == '-' else b'', cwd=root, timeout=60)
            call = shlex.join(['cops', '52', *args])
            return call + (' < task.txt' if args[-1] == '-' else ''), reply

        old, full = read(before)
        new, current = read(after)
        status, _, source = current.partition(b'\n')
        first = full.index(b'\n@@ ', len(task.rstrip())) + 1
        if not status.startswith(b'Git index (') or source != full[first:]:
            raise ValueError('selection changed or no indexed source returned')
        for name, codec in encoders.items():
            tokens = codec.encode_ordinary
            totals[name].update(prompt_command=len(tokens(old)), prompt_output=len(tokens(full.decode())),
                                context_command=len(tokens(new)), context_output=len(tokens(current.decode())))
        count += 1
    return dict(calls=count, **totals)


def known():
    # A temporary parent index alongside today's checkout triggers the working changes warning.
    with tempfile.TemporaryDirectory() as tmp:
        os.environ['GIT_INDEX_FILE'] = str(Path(tmp).resolve() / 'index')
        try:
            for group, _, task, parent, rev in cases():
                if group.startswith('directory_'):
                    continue
                expected, anchor = windows(parent, rev)
                if expected:
                    git('read-tree', parent)
                    args = ['-n1', '--excerpt', *anchor]
                    yield ROOT, task.encode(), ['--prompt', *args, '-'], ['-x', *args]
        finally:
            del os.environ['GIT_INDEX_FILE']


def automatic(fixtures):
    for project in ('wheel', 'packaging', 'dotenv', 'click'):
        yield (fixtures / project, brief(project), ['--prompt', '--related', '-c40000', '-'],
               ['-xr', '-c40000', '-'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('fixtures', type=Path, help='parent of four clean indexed project fixtures')
    args = parser.parse_args()
    ranks = tokenizers()
    if set(ranks) != set(ENCODINGS):
        parser.error('requires both cached tiktoken encodings')
    fixtures = args.fixtures.resolve()
    os.chdir(ROOT)
    os.environ.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1', GIT_NO_LAZY_FETCH='1',
                      GIT_OPTIONAL_LOCKS='0')
    print(json.dumps(dict(automatic=compare(automatic(fixtures), ranks), known=compare(known(), ranks)), indent=2))
