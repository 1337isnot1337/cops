"""Price actual checked-task prompts and scripted replies, including any rejected first attempt."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from workflows import REV, benchmark_env, encoding

AGENT = r"""
from pathlib import Path
import sys
root = Path(sys.argv[1])
request = sys.stdin.buffer.read()
index = 2 if (root / 'request1').exists() else 1
if index == 1:
    response = (root / 'first').read_bytes()
elif b'*** Reuse Edit: PATH' in request:
    response = (root / 'reuse').read_bytes()
else:
    response = (root / 'correct').read_bytes()
(root / f'request{index}').write_bytes(request)
(root / f'response{index}').write_bytes(response)
sys.stdout.buffer.write(response)
"""


def replay(root, files, broken):
    def proposal(sections):
        return b'*** Begin Patch\n' + b''.join(sections) + b'*** End Patch\n'

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / 'work'
        work.mkdir()
        env = benchmark_env(tmp)

        def run(*argv, data=b''):
            result = subprocess.run(argv, cwd=work, env=env, input=data, capture_output=True, timeout=30)
            if result.returncode:
                raise ValueError(result.stderr[:1024])
            return result

        run('git', 'init', '--template=', '-q', '-b', 'main')
        run('git', '-c', 'user.name=Check', '-c', 'user.email=check@example.invalid',
            'commit', '--no-gpg-sign', '-qm', 'empty', '--allow-empty')
        correct = proposal(b'*** New File: ' + p.encode() + b'\n' + d + b'*** End File\n' for p, d in files.items())
        (Path(tmp) / 'correct').write_bytes(correct)
        (Path(tmp) / 'first').write_bytes(correct.replace(b'*** End File\n', b'') if broken else correct)
        (Path(tmp) / 'reuse').write_bytes(proposal(f'*** Reuse Edit: {p}\n'.encode() for p in files))
        check = 'from pathlib import Path\nimport hashlib\n' + ''.join(
            f'if hashlib.sha256(Path({p!r}).read_bytes()).hexdigest() != {hashlib.sha256(d).hexdigest()!r}: '
            'raise SystemExit(1)\n' for p, d in files.items())
        result = run(sys.executable, root / 'tools/checked_task.py', '--proposal', '--no-context', '--attempts', '2',
                     '--check', sys.executable, '-c', check, '--agent', sys.executable, '-c', AGENT, tmp,
                     data=('Create ' + ', '.join(files) + ' with the supplied source.\n').encode())
        count = 2 if broken else 1
        if (f'Attempt {count}  check exit 0  review exit 0'.encode() not in result.stdout or
                result.stdout.count(b'check exit') != 1 or
                result.stderr.count(b'Proposal rejected before application.') != int(broken)):
            raise ValueError('unexpected rejection, review or check result')
        if {p.name: p.read_bytes() for p in work.glob('*') if p.name != '.git'} != files:
            raise ValueError('unexpected files or content')
        parts = {key: [len(encoding().encode_ordinary((Path(tmp) / f'{key}{n}').read_text()))
                       for n in range(1, count + 1)] for key in ('request', 'response')}
        return dict(**parts, total=sum(map(sum, parts.values())))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('before', type=Path)
    parser.add_argument('after', type=Path)
    parser.add_argument('--repo', type=Path, default=Path(__file__).resolve().parents[2])
    args = parser.parse_args()
    names = ('cops_batch.py', 'cops_index.py', 'cops_tables.py')
    files = {p: subprocess.check_output(['git', '-C', args.repo, 'show', f'{REV}:src/{p}']) for p in names}
    out = {}
    for case, body, broken in [('valid', files, False), ('one', {names[0]: files[names[0]]}, True),
                              ('three', files, True)]:
        out[case] = {key: replay(root.resolve(), body, broken)
                     for key, root in [('before', args.before), ('after', args.after)]}
    if out['valid']['before'] != out['valid']['after']:
        raise ValueError('valid proposal cost changed')
    print(json.dumps(out, indent=2))


if __name__ == '__main__':
    main()
