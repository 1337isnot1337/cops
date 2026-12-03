"""Count command and stdout tokens on a repeatable committed-file fixture."""
import json
import os
from pathlib import Path
import shlex
import subprocess
import tempfile

import tiktoken

ROOT = Path(__file__).resolve().parents[1]
ENCODING = tiktoken.get_encoding('o200k_base')


def compare(binary, repo, env, lo, hi, prefix=False):
    ref = 'HEAD:source.txt'
    selection = ['head', '-n', str(hi)] if prefix else ['sed', '-n', f'{lo},{hi}p']
    command = shlex.join(['git', 'show', ref]) + ' | ' + shlex.join(selection)
    raw = ['30', '-r', ref, str(lo), str(hi)]
    git = subprocess.run(['sh', '-c', command], cwd=repo, env=env, check=True, capture_output=True).stdout
    actual = subprocess.run([binary, *raw], cwd=repo, env=env, check=True, capture_output=True).stdout
    if git != actual:
        raise ValueError('fixture bytes differ')
    tokens = lambda s: len(ENCODING.encode_ordinary(s))
    return {'bytes': len(git), 'stdout_tokens': tokens(git.decode()),
            'git_command_tokens': tokens(command), 'raw_command_tokens': tokens(shlex.join(raw))}


if __name__ == '__main__':
    binary = ROOT / 'build/cops'
    env = dict(os.environ, GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull)
    with tempfile.TemporaryDirectory() as folder:
        repo = Path(folder)
        source = ''.join(f'example row {i} with a terminated source line\r\n' for i in range(1, 240))
        (repo / 'source.txt').write_bytes((source + 'unterminated source row').encode())
        for args in (['init', '-q'], ['add', 'source.txt'],
                     ['-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                      'commit', '-qm', 'fixture']):
            subprocess.run(['git', *args], cwd=repo, env=env, check=True)
        cases = {'long_range': compare(binary, repo, env, 3, 239),
                 'tail_without_lf': compare(binary, repo, env, 237, 250),
                 'prefix': compare(binary, repo, env, 1, 10, prefix=True)}
    print(json.dumps({'encoding': 'o200k_base', 'cases': cases}, indent=2))
