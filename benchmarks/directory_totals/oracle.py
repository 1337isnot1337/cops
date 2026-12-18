"""Independent offline checks. Run only inside the caller's isolated grader."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

PATTERN = 'err[0-9]+'
MAX_BYTES = 4096
# Measure the child's actual stdout even if the consumer closes its pipe early.
# Only the synthetic summary case alters what ripgrep produces.
WRAPPER = r"""#!/usr/bin/python3 -IB
import os, subprocess, sys
args = sys.argv[1:]
if os.environ.get('AMBIGUOUS') and '--stats' in args:
    data, rc = b'17\n89 matched lines\n11 matched lines\n', 0
else:
    done = subprocess.run([os.environ['REAL_RG'], *args], stdout=subprocess.PIPE)
    data, rc = done.stdout, done.returncode
with open(os.environ['TRANSFER'], 'ab') as stream:
    stream.write(('%d\n' % len(data)).encode())
sys.stdout.buffer.write(data)
sys.exit(rc)
"""


def encode(**fields):
    return (json.dumps(fields, ensure_ascii=False, separators=(',', ':')) + '\n').encode()


def fixtures(root):
    for name in ('bin', 'dense', 'mixed', 'logs'):
        (root / name).mkdir()
    wrapper = root / 'bin/rg'
    wrapper.write_text(WRAPPER)
    wrapper.chmod(0o700)
    for i in range(4):
        (root / f'dense/y{i}').write_bytes(b'err162 err162\n' * 1024)
    (root / 'mixed/raw').write_bytes(b'err7\n' + b'other\n' * 22000 + b'\0err8\n')
    (root / 'mixed/10 matched lines\n').write_bytes(b'err7 err7\r\nerr12\n')
    (root / 'mixed/wide').write_bytes('err22\nerr23\n'.encode('utf-16'))
    (root / 'logs/a.log').write_bytes(b'err1 err2\nunused\nerr77\n')
    (root / 'logs/b.log').write_bytes(b'err3\n')
    (root / 'logs/.hidden').write_bytes(b'err123\n')


def check(command, root, rg):
    fixtures(root)
    transfer = root / 'transfer'
    env = dict(LANG='C.UTF-8', HOME=str(root), PATH=str(root / 'bin'), TMPDIR=str(root),
               REAL_RG=rg, TRANSFER=str(transfer), PYTHONDONTWRITEBYTECODE='1')
    result = dict(cases=0, failures=[], transfer_bytes={})

    def case(name, args, expected, code=0, stderr=b'', *, normal=False,
             bounded=False, cwd=root, ambiguous=False):
        result['cases'] += 1
        transfer.write_bytes(b'')
        launch = env.copy()
        if normal:  # Existing diagnostics and full saves may use the Python backend.
            launch['PATH'] += os.pathsep + os.defpath
        if ambiguous:
            launch['AMBIGUOUS'] = '1'
        p = subprocess.run([*command, *args], cwd=cwd, env=launch, stdin=subprocess.DEVNULL,
                           capture_output=True, timeout=15)
        if (p.returncode, p.stdout, p.stderr) != (code, expected, stderr):
            result['failures'].append(name + '/output-or-status')
        if bounded:
            sizes = [int(n) for n in transfer.read_bytes().splitlines()]
            result['transfer_bytes'][name] = sizes
            if len(sizes) != 1 or not 0 < sizes[0] <= MAX_BYTES:
                result['failures'].append(name + '/transport')

    case('dense', ['10', '-n0', PATTERN, 'dense'], b'4096 matches\n', bounded=True)
    case('default', ['510', '-n0', PATTERN], encode(matches=[], total=4096),
         cwd=root / 'dense', bounded=True)

    # Trust ripgrep's event stream for environmental binary/encoding semantics.
    def direct(*args):
        return subprocess.run([rg, '--no-config', '--json', '--line-number', '--sort=path', *args],
                              cwd=root, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=15)

    baseline = direct('-e', PATTERN, '--', 'mixed')
    total = sum(json.loads(line)['type'] == 'match' for line in baseline.stdout.splitlines())
    if baseline.returncode or total != 5:
        raise RuntimeError('unexpected ripgrep binary/encoding behavior')
    case('mixed', ['510', '-n0', PATTERN, 'mixed'], encode(matches=[], total=total))
    case('caps', ['510', '-Ln0', '-p1', PATTERN, 'mixed'], encode(locations=[], total=3))
    case('context', ['510', '-C2', '-n0', PATTERN, 'mixed'], encode(blocks=[], total=total))
    case('window', ['510', '-W2', '-n0', PATTERN, 'mixed'], encode(matches=[], total=total))
    case('filters', ['10', '-in0', '-g', 'b.log', 'ERR[0-9]+', 'logs'], b'1 match\n')
    case('hidden', ['10', '--hidden', '-n0', PATTERN, 'logs'], b'4 matches\n')
    case('no-match', ['10', '-n0', 'missing', 'logs'], b'0 matches\n', 1)
    case('skip', ['510', '-s3', '-n0', PATTERN, 'logs'], encode(matches=[], total=3), 1)
    case('ambiguous', ['10', '-n0', PATTERN, 'mixed'], b'5 matches\n', ambiguous=True)
    case('files', ['510', '-fn0', PATTERN, 'logs'], encode(paths=[], total=2), normal=True)
    case('explicit', ['510', '-n0', PATTERN, 'logs/a.log'], encode(matches=[], total=2))
    for label, pattern, paths in [('invalid', '[', ['logs']), ('partial', PATTERN, ['logs', 'gone'])]:
        failed = direct('-e', pattern, '--', *paths)
        if failed.returncode != 2 or not failed.stderr:
            raise RuntimeError('unexpected ripgrep failure behavior')
        diagnostic = failed.stderr.decode().strip()
        output = encode(matches=[], total=3, partial=True, diagnostic=diagnostic) if label == 'partial' else b''
        case(label, ['510', '-n0', pattern, *paths], output, 2, ('cops: ' + diagnostic + '\n').encode(), normal=True)

    hits = [dict(path='logs/a.log', line=1, text='err1 err2'),
            dict(path='logs/a.log', line=3, text='err77'),
            dict(path='logs/b.log', line=1, text='err3')]
    case('page', ['510', '-cn1', PATTERN, 'logs'], encode(matches=hits[:1], total=3, next=1), normal=True)
    saved = root / 'saved.json'
    case('save', ['510', '-n0', PATTERN, 'logs', '--save', saved.name],
         encode(matches=[], total=3, saved_to=str(saved)), normal=True)
    if not saved.is_file() or saved.is_symlink() or json.loads(saved.read_bytes()) != dict(matches=hits, total=3):
        result['failures'].append('save/contents')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('checkout', type=Path)
    parser.add_argument('--engine', choices=['python', 'native', 'both'], default='both')
    args = parser.parse_args()
    repo = args.checkout.resolve()
    rg = shutil.which('rg')
    if not rg:
        parser.error('ripgrep is required')
    results = {}
    for engine, cmd in [('python', ['/usr/bin/python3', '-BS', repo / 'cops.py']),
                        ('native', [repo / 'build/cops'])]:
        if args.engine not in ('both', engine):
            continue
        if not cmd[-1].is_file():
            parser.error('missing executable or Python entry point')
        if engine == 'native':
            ids = subprocess.run([*cmd, '--native-ids'], capture_output=True, timeout=15)
            if ids.returncode or b'10' not in ids.stdout.split():
                parser.error('native search must be enabled')
        with tempfile.TemporaryDirectory(prefix='count-') as directory:
            results[engine] = check(cmd, Path(directory).resolve(), str(Path(rg).resolve()))
    print(json.dumps(results, sort_keys=True))
    return int(any(row['failures'] for row in results.values()))


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
        sys.exit('Directory-count oracle could not complete')
