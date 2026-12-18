"""Offline Click input costs for an explicit selection and the equivalent whole-file prompt.

Prepare the pinned archive with agent_click_task.py --prepare once. No model
calls. The caller already knows which definitions matter. Compare source
volume only, without claiming equivalent information or downstream success.
"""
import ast
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from agent_click_task import BRIEF, DOC, SHA256, build
from compact import costs
from workflow_tokens import ENCODINGS, ROOT, tokenizers


DEFINITIONS = {
    'src/click/_compat.py': ('open_stream', '_AtomicFile'),
    'src/click/core.py': ('Context.__exit__', 'Context.with_resource', 'Context.call_on_close',
                          'Context.close', 'Context.exit'),
    'src/click/types.py': ('File',),
    'src/click/utils.py': ('LazyFile', 'KeepOpenFile', 'open_file'),
}


def selection():
    args = ['-n5', '-c24000', '--include', DOC.as_posix()]
    for path, names in DEFINITIONS.items():
        for name in names:
            args.extend(('--excerpt', path, name))
    return args


def section(text, name):
    node = ast.parse(text)
    for part in name.split('.'):
        node, = [child for child in node.body if getattr(child, 'name', None) == part]
    start = node.decorator_list[0].lineno if node.decorator_list else node.lineno
    body = '\n'.join(text.split('\n')[start - 1:node.end_lineno])
    return f'{name} L{start}-{node.end_lineno}\n{body}'


def measure(root, encoders):
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1', NO_COLOR='1')

    def invoke(*args, data=b''):
        return subprocess.run(args, cwd=root, env=env, input=data, stdout=subprocess.PIPE,
                              check=True, timeout=30).stdout

    build('click_atomic_output', root, 0)
    invoke('git', 'init', '-q')
    invoke('git', '-c', 'core.autocrlf=false', 'add', '-f', '.')
    invoke('git', '-c', 'user.name=Benchmark', '-c', 'user.email=bench@example.org',
           '-c', 'commit.gpgsign=false', 'commit', '-qm', 'fixture')
    selected = invoke(sys.executable, ROOT / 'cops.py', '52', '--prompt', *selection(), '-', data=BRIEF.encode())
    # Independently reconstruct the expected ranges from the pinned release.
    doc = '@@ ' + DOC.as_posix() + '\n' + (root / DOC).read_text(encoding='utf-8').removesuffix('\n')
    full, excerpts = [doc], [doc]
    for path, names in DEFINITIONS.items():
        text = (root / path).read_text(encoding='utf-8')
        full.append('@@ ' + path + '\n' + text.removesuffix('\n'))
        excerpts.append('@@ ' + path + ' (Python definitions, partial)\n' +
                        '\n'.join(section(text, name) for name in names))
    prefix, sep, rest = selected.partition(doc.encode())
    if not sep or sep + rest != ('\n'.join(excerpts) + '\n').encode():
        raise ValueError('selected prompt differs from the requested source ranges')
    # Whole files together exceed the brief command's maximum source budget.
    whole = prefix + ('\n'.join(full) + '\n').encode()
    return dict(archive_sha256=SHA256, definitions=DEFINITIONS, whole_files=costs(whole, encoders),
                selected=costs(selected, encoders))


if __name__ == '__main__':
    encoders = tokenizers()
    if set(encoders) != set(ENCODINGS):
        sys.exit('requires both cached tiktoken encodings')
    with tempfile.TemporaryDirectory() as directory:
        print(json.dumps(measure(Path(directory), encoders), indent=2))
