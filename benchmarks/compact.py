"""Compare complete local context, with SHA-256 checks on structured answers.

Run with a previous checkout, optional clean release fixtures, and the cached
tiktoken encodings used by workflow_tokens.py. No model or network calls.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from workflow_tokens import ENCODINGS, ROOT, tokenizers


COMMANDS = (
    '10 -S -i pack benchmarks/wheel_tuple/oracle.py',
    '10 -S -i tags benchmarks/wheel_tuple/oracle.py',
    '10 -S -i report src/cops_pytest.py',
    '29 -r0 Reports,Reports._record src/cops_pytest.py',
    '10 -Sl -i report src/cops_pytest.py',
    '27 Reports._record src/cops_pytest.py',
)
PROJECTS = {'wheel': 'wheel_tuple', 'packaging': 'packaging_ordinary', 'dotenv': 'dotenv_lifecycle'}


def costs(data, encoders):
    text = data.decode()
    return dict(utf8_bytes=len(data), **{key: len(enc.encode_ordinary(text)) for key, enc in encoders.items()})


def release_task(project):
    intro = (
        'Complete all three requested milestones below in one checkout. Make real changes, test them, '
        'check the final diff and give one concise handoff. Use your checkout only, with no external '
        'access, installations, other agents, mail, publishing or commits. The environment has system '
        "Python 3.14, pytest, git, rg, and PYTHONPATH pointing to this checkout's src and the test "
        'dependencies. Keep PYTHONPATH intact. Run focused tests with the pytest executable. Use '
        'temporary directories within the checkout and clean up scratch. Keep the original tests and '
        'build configuration intact. Treat this as a single release task.\n\n'
    )
    paths = sorted((ROOT / 'benchmarks' / PROJECTS[project]).glob('[123]*.txt'))
    if len(paths) != 3:
        raise ValueError('expected three milestone briefs')
    return (intro + '\n'.join(p.read_text(encoding='utf-8') for p in paths)).rstrip().encode()


def compare(previous, fixtures):
    encoders = tokenizers()
    if set(encoders) != set(ENCODINGS):
        raise ValueError('requires both cached tiktoken encodings')
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1', NO_COLOR='1')

    def invoke(root, *args, cwd=ROOT, task=b''):
        return subprocess.run([sys.executable, root / 'cops.py', *args], cwd=cwd, input=task,
                              env=env, stdout=subprocess.PIPE, timeout=30, check=True).stdout

    result = {}
    with tempfile.TemporaryDirectory() as temp:
        env.update(XDG_RUNTIME_DIR=temp, XDG_STATE_HOME=temp)
        for command in COMMANDS:
            index, *words = command.split()
            pair = result[command] = {}
            for key, root in [('before', previous), ('after', ROOT)]:
                raw = invoke(root, str(int(index) + 500), *words)
                digest = hashlib.sha256(raw).hexdigest()
                if pair.setdefault('json_sha256', digest) != digest:
                    raise ValueError(f'structured output changed for {command}')
                data = invoke(root, index, *words)
                _, sep, name = data.rpartition(b'\nFull text: ')
                if sep:
                    path = Path(os.fsdecode(name.strip()))
                    if path.parent.resolve() != (Path(temp) / 'cops/output').resolve():
                        raise ValueError('unexpected artifact path')
                    data = path.read_bytes() + b'\n'
                pair[key] = dict(costs(data, encoders), spilled=bool(sep))
        if fixtures:
            for project in PROJECTS:
                work = fixtures / project
                if subprocess.check_output(['git', 'status', '--porcelain'], cwd=work, env=env):
                    raise ValueError(f'{project} must be clean')
                task = release_task(project)
                pair = result[project] = {}
                for key, flags in [('prompt', []), ('compact', ['--compact'])]:
                    data = invoke(ROOT, '52', '--prompt', *flags, '-', cwd=work, task=task)
                    if not data.startswith(task + b'\n'):
                        raise ValueError('task was lost')
                    pair[key] = dict(costs(data, encoders), sha256=hashlib.sha256(data).hexdigest())
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('previous', type=Path, help='previous checkout with the src layout')
    parser.add_argument('--fixtures', type=Path, help='folder with wheel, packaging and dotenv Git checkouts')
    args = parser.parse_args()
    print(json.dumps(compare(args.previous.resolve(), args.fixtures), indent=2))
