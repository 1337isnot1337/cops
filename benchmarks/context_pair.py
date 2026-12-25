"""Compare two cops-context binaries on the same ripgrep searches of a pinned COPS tree.

Both binaries run as g. Stop if either one changes the exit status or stderr, or if
its decoded output differs from ripgrep's bytes. Count each command and its complete
stdout and stderr separately with o200k_base. Token counts replace invalid UTF-8,
which a clipped search can produce. The byte comparison does not.
"""
import argparse
from collections import Counter
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import shlex
from statistics import median
import subprocess
import tarfile
import tempfile

REV = '173882250e64e09a5f49fb645079c5b417040f66'
DIRS = ['src', 'tests', 'native']
TERMS = ['return', 'TODO', 'raise', 'pytest', 'import', 'cache', 'self.assertEqual', 'json', 'def ',
         'error', 'args', 'main']
MODES = {'plain': [], 'numbered': ['-n'], 'context': ['-C2'], 'numbered context': ['-n', '-C2'],
         'files': ['-l'], 'counts': ['-c'], 'after 40': ['-A40'], 'after 100': ['-A100']}
CLIP = ' | head -c 4001'
# Mode, ripgrep flags, operands and pipeline suffix.
CASES = [(mode, flags, ['-F', term, *DIRS], '') for mode, flags in MODES.items() for term in TERMS]
CASES += [(f'clipped {mode}', flags, operands, CLIP) for mode, flags, operands, _ in CASES]
CASES += [('errors', ['-n'], ['(', 'src'], ''), ('errors', ['-n'], ['-F', 'return', 'src', 'missing'], '')]
VARIANTS = ('raw', 'before', 'after')


def run(command, tree, env, data=b''):
    p = subprocess.run(command, cwd=tree, env=env, input=data, capture_output=True, timeout=120)
    return p.returncode, p.stdout, p.stderr


def measure(tree, binaries, count, cases=CASES):
    """Return one row per case and a digest of every ripgrep stdout."""
    base = dict(os.environ, LC_ALL='C')
    base.pop('RIPGREP_CONFIG_PATH', None)
    rows, digest = [], hashlib.sha256()
    with tempfile.TemporaryDirectory() as links:
        envs = {}
        for name, binary in binaries.items():
            folder = Path(links) / name
            folder.mkdir()
            (folder / 'g').symlink_to(binary)
            envs[name] = dict(base, PATH=f'{folder}{os.pathsep}{base["PATH"]}')
        for mode, flags, operands, clip in cases:
            rg = shlex.join(['rg', '--sort', 'path', *flags, *operands]) + clip
            g = 'g --exec bash -c ' + shlex.quote(rg) if clip else 'g' + rg[2:]
            status, raw, errors = run(['bash', '-c', rg], tree, base)
            digest.update(b'%d\n' % len(raw) + raw)

            # Hits start with "path:" and context starts with "path-", so rg -c checks the rows.
            listing = run(['rg', '--sort', 'path', '-c', *operands], tree, base)[1]
            hits = {path: int(n) for path, n in (line.rsplit(b':', 1) for line in listing.split(b'\n')[:-1])}
            shown = Counter(path for path in (line.split(b':', 1)[0] for line in raw.split(b'\n')) if path in hits)
            expected = dict.fromkeys(hits, 1) if mode in ('files', 'counts') else hits
            if not clip and shown != expected:
                raise ValueError(f'match counts disagree with rg -c: {rg}')

            def cost(command, out):
                parts = count(command), count(out.decode(errors='replace')) + count(errors.decode(errors='replace'))
                return dict(command=parts[0], output=parts[1], total=sum(parts))

            row = dict(mode=mode, command=g, status=status, matches=sum(shown.values()),
                       unterminated=bool(raw) and not raw.endswith(b'\n'), raw=cost(rg, raw))
            for name in ('before', 'after'):
                code, packed, stderr = run(['bash', '-c', g], tree, envs[name])
                if (code, stderr) != (status, errors):
                    raise ValueError(f'{name} changed the exit status or stderr: {g}')
                # The newer decoder also has to read the older format.
                for decoder in dict.fromkeys((name, 'after')):
                    if run([binaries[decoder], '--unpack'], tree, base, packed) != (0, raw, b''):
                        raise ValueError(f'{decoder} did not restore {name} output: {g}')
                row[name] = cost(g, packed)
            rows.append(row)
    return rows, digest.hexdigest()


def summarize(rows):
    deltas = [row['after']['total'] - row['before']['total'] for row in rows]
    return dict(cases=len(rows), shorter=sum(d < 0 for d in deltas), same=deltas.count(0),
                longer=sum(d > 0 for d in deltas), delta=sum(deltas), median_delta=median(deltas),
                **{name: {part: sum(row[name][part] for row in rows) for part in ('command', 'output', 'total')}
                   for name in VARIANTS})


def report(rows):
    modes = {}
    for row in rows:
        modes.setdefault(row['mode'], []).append(row)
    worse = [dict(command=row['command'], **{name: row[name]['total'] for name in VARIANTS},
                  delta=row['after']['total'] - row['before']['total'])
             for row in rows if row['after']['total'] > row['before']['total']]
    return dict(all=summarize(rows), modes={mode: summarize(group) for mode, group in modes.items()},
                regressions=sorted(worse, key=lambda row: -row['delta']),
                checked=dict(matches=sum(row['matches'] for row in rows),
                             unterminated=sum(row['unterminated'] for row in rows),
                             statuses=dict(Counter(str(row['status']) for row in rows))))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--before', required=True, type=Path, help='older cops-context binary')
    p.add_argument('--after', required=True, type=Path, help='newer cops-context binary')
    p.add_argument('--repo', type=Path, default=Path(__file__).resolve().parents[1],
                   help=f'COPS checkout containing {REV[:7]}')
    p.add_argument('--rows', type=Path, help='write one JSON row per search to this file')
    args = p.parse_args()
    import tiktoken

    encoder = tiktoken.get_encoding('o200k_base')
    binaries = {name: getattr(args, name).resolve(strict=True) for name in ('before', 'after')}
    with tempfile.TemporaryDirectory() as tree:
        # A pinned Git object keeps local edits out of the searched source.
        with tempfile.TemporaryFile() as archive:
            subprocess.run(['git', '-C', args.repo, 'archive', REV, *DIRS], stdout=archive, check=True)
            archive.seek(0)
            with tarfile.open(fileobj=archive) as files:
                files.extractall(tree, filter='data')
        rows, digest = measure(tree, binaries, lambda text: len(encoder.encode_ordinary(text)))
    if args.rows:
        args.rows.write_text(''.join(json.dumps(row) + '\n' for row in rows))
    rg = subprocess.run(['rg', '--version'], capture_output=True, text=True, check=True).stdout.splitlines()[0]
    print(json.dumps(dict(source=REV, rg=rg, tiktoken=version('tiktoken'), raw_sha256=digest,
                          binaries={k: hashlib.sha256(b.read_bytes()).hexdigest() for k, b in binaries.items()},
                          **report(rows)), indent=2))


if __name__ == '__main__':
    main()
