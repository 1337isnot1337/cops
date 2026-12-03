"""Check the published aggregate or run the public wheel control in a disposable sandbox."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
from statistics import median
import subprocess
import tarfile
import tempfile
import time

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
ARMS = ('1-base', '1-tuple', '2-tuple', '2-base')
CONFIGS = ('enrolled', 'upstream')
VARIANTS = ('before', 'after')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read_report():
    return json.loads((HERE / 'results.json').read_text())


def aggregate(rows, config, arm=None):
    stats = {}
    for variant in VARIANTS:
        data = [r[config][variant] for r in rows if arm is None or r['arm'] == arm]
        output = sum(r['stdout'] for r in data)
        recovery = sum(r['log'] + r['cat'] for r in data)
        stats[variant] = dict(calls=len(data), rendered=sum(r['compact'] for r in data),
                              output=output, with_recovery=output + recovery)
    return stats


def verify(report):
    rows = report['calls']
    if len(rows) != 17 or len({(r['arm'], r['number']) for r in rows}) != 17:
        raise ValueError('missing or duplicate invocations')
    for cfg in CONFIGS:
        for arm in (*ARMS, 'all'):
            if aggregate(rows, cfg, None if arm == 'all' else arm) != report['aggregate'][cfg][arm]:
                raise ValueError(f'{cfg} {arm} aggregate mismatch')
    for r in rows:
        outcome = report['outcomes'][r['expected_outcome']]
        counts = {label: int(n) for n, label in (s.split() for s in outcome['counts'])}
        if (sum(counts.values()) != r['selected_count'] or counts.get('failed', 0) != r['failed_count']
                or outcome['status'] != int(r['failed_count'] > 0)):
            raise ValueError('historical outcome counts disagree')
        for cfg in CONFIGS:
            for variant in VARIANTS:
                m = r[cfg][variant]
                if m['observed_outcome'] != r['expected_outcome'] or not 0 <= m['observed_outcome'] < len(report['outcomes']):
                    raise ValueError('recorded outcome or selection changed')
    for arm in ARMS:
        subset = [r for r in rows if r['arm'] == arm]
        for v in VARIANTS:
            sums = [round(sum(r['wall_ms'][v][i] for r in subset), 1) for i in range(3)]
            if sums != report['upstream_wall_ms'][arm][v]:
                raise ValueError('wall time total changed')


def modules(dest, revision):
    dest.mkdir(parents=True, exist_ok=True)
    for name in ('cops_pytest.py', 'cops_pytest_agent.py'):
        (dest / name).write_bytes(subprocess.check_output(['git', '-C', str(REPO), 'show', f'{revision}:{name}']))
    shutil.copyfile(HERE / 'observer.py', dest / '_run_observer.py')


def shell(work, mods, temp, command, public=False):
    receipts = temp / '.run-receipts'
    receipts.mkdir(parents=True, exist_ok=True)
    site = subprocess.check_output(['/usr/bin/python3', '-c', 'import sysconfig; print(sysconfig.get_path("purelib"))'], text=True).strip()
    argv = ['bwrap', '--unshare-all', '--die-with-parent', '--new-session', '--ro-bind', '/usr', '/usr',
            '--tmpfs', '/usr/local', '--dev', '/dev', '--proc', '/proc', '--bind', str(temp), '/tmp',
            '--dir', '/bench-home', '--bind', str(work), '/work', '--overlay-src', site,
            '--overlay-src', str(mods), '--ro-overlay', site]
    for name in ('bin', 'sbin', 'lib', 'lib64'):
        path = Path('/') / name
        if path.is_symlink():
            argv.extend(['--symlink', os.readlink(path), str(path)])
        elif path.is_dir():
            argv.extend(['--ro-bind', str(path), str(path)])
    for name in ('nsswitch.conf', 'ld.so.cache', 'hosts'):
        path = Path('/etc') / name
        if path.is_file():
            argv.extend(['--ro-bind', str(path.resolve()), str(path)])
    env = dict(HOME='/bench-home', PATH='/usr/bin:/bin', SHELL='/bin/bash', LANG='C.UTF-8', TERM='dumb',
               PYTEST_PLUGINS='_run_observer,cops_pytest_agent')
    if public:
        env['PYTEST_DISABLE_PLUGIN_AUTOLOAD'] = '1'
    start = time.monotonic()
    result = subprocess.run([*argv, '--chdir', '/work', '--', '/bin/bash', '--noprofile', '--norc', '-c', command],
                            env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=90)
    return result, round((time.monotonic() - start) * 1000, 1)


def run(work, mods, temp, command, public=False):
    from tiktoken import get_encoding
    encode = get_encoding('o200k_base').encode_ordinary
    result, ms = shell(work, mods, temp, command, public)
    receipts = list((temp / '.run-receipts').iterdir())
    if len(receipts) != 1:
        raise ValueError('expected one completed pytest session')
    receipt = json.loads(receipts[0].read_text())
    full = result.stdout
    loc = re.search(r'^log (/tmp/[^\n]+)$', full, re.M)
    cat_n = log_n = 0
    if loc:
        cmd = 'cat ' + shlex.quote(loc[1])
        log, _ = shell(work, mods, temp, cmd, public)
        if log.returncode:
            raise ValueError('private full log unavailable')
        full = log.stdout
        cat_n, log_n = len(encode(cmd)), len(encode(full))
    failed = sorted(set(re.findall(r'^FAILED\s+(\S+)', full, re.M)))
    counts = sorted(set(re.findall(r'\b(\d+ (?:passed|failed|errors?|skipped|xfailed|xpassed|warnings?))\b', full.splitlines()[-1])))
    return dict(status=result.returncode, selection=receipt['selection_sha256'], failed_nodes=sha(json.dumps(failed).encode()),
                counts=counts, compact=receipt['compact'] and 'test session starts' not in result.stdout,
                stdout=len(encode(result.stdout)), log=log_n, cat=cat_n, wall_ms=ms)


def upstream(archive, temp, report):
    if sha(archive.read_bytes()) != report['sdist_sha256']:
        raise ValueError('wheel sdist checksum mismatch')
    with tarfile.open(archive) as source:
        source.extractall(temp, filter='data')
    return temp / 'wheel-0.45.1'


def public_control(archive, report, repeats):
    result = {}
    with tempfile.TemporaryDirectory() as directory:
        tmp = Path(directory)
        source = upstream(archive, tmp, report)
        for v, rev in report['revisions'].items():
            modules(tmp / v, rev)
        for case, target, status in [('pass', 'tests/test_metadata.py', 0), ('failure', 'tests/cli/test_pack.py', 1)]:
            observations = {v: [] for v in VARIANTS}
            for n in range(repeats):
                for v in (VARIANTS if n % 2 == 0 else reversed(VARIANTS)):
                    folder = tmp / case / str(n) / v
                    work = folder / 'work'
                    shutil.copytree(source, work)
                    if status:
                        path = work / 'src/wheel/cli/pack.py'
                        before = 'existing_build_number = info.get("Build")'
                        code = path.read_text()
                        if code.count(before) != 1:
                            raise ValueError('unexpected upstream source')
                        path.write_text(code.replace(before, before + '.strip()'))
                    m = run(work, tmp / v, folder / 'tmp', 'PYTHONPATH=src python -m pytest ' + target, public=True)
                    if m['status'] != status or m['compact'] != (v == 'after'):
                        raise ValueError(f'{case} {v} did not produce the expected report')
                    observations[v].append(m)
            for key in ('selection', 'failed_nodes', 'counts'):
                if any(m[key] != observations['before'][0][key] for runs in observations.values() for m in runs):
                    raise ValueError('public control changed selected tests or outcomes')
            result[case] = {v: {k: median(m[k] for m in runs) for k in ('stdout', 'log', 'cat', 'wall_ms')}
                            for v, runs in observations.items()}
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sdist', type=Path, help='also execute controls from the pinned upstream archive')
    parser.add_argument('--repeats', type=int, default=3)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error('repeats must be positive')
    data = read_report()
    verify(data)
    if args.sdist:
        print(json.dumps(public_control(args.sdist.resolve(), data, args.repeats), indent=2))
    else:
        print('Verified 17 receipt rows, 68 measurements and three timing repetitions per upstream command and revision.')
