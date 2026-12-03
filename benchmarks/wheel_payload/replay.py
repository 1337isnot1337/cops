"""Replay frozen local wheel sessions without model access, including surrounding edits and commands."""

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from agents import fixture_hash, save_json
from warm_workflows import file_sha
from wheel_ordinary import ORDER, digests
from wheel_tuple_trial import reveal

LTO = 'tests/testdata/abi3extension.dist/build/temp.linux-x86_64-cpython-314/extension.o'
ENC = None


def sha(data):
    return hashlib.sha256(data).hexdigest()


def checked(condition, label):
    if not condition:
        raise ValueError(label)


def manifest(root):
    return {
        p.relative_to(root).as_posix(): (p.lstat().st_mode, file_sha(p))
        for p in root.rglob('*')
        if p.is_file() and not {'.git', '.pytest_cache', '__pycache__'}.intersection(p.relative_to(root).parts)
    }


def shell(work, runtime, tmp, cmd):
    (tmp / '.run-receipts').mkdir(parents=True, exist_ok=True)
    pure = subprocess.check_output(
        ['/usr/bin/python', '-c', "import sysconfig;print(sysconfig.get_path('purelib'))"], text=True
    ).strip()
    args = [
        'bwrap',
        '--unshare-all',
        '--die-with-parent',
        '--new-session',
        '--ro-bind',
        '/usr',
        '/usr',
        '--tmpfs',
        '/usr/local',
        '--dev',
        '/dev',
        '--proc',
        '/proc',
        '--bind',
        str(tmp),
        '/tmp',
        '--dir',
        '/bench-home',
        '--bind',
        str(work),
        '/work',
        '--overlay-src',
        pure,
        '--overlay-src',
        str(runtime),
        '--ro-overlay',
        pure,
    ]
    for name in ('bin', 'sbin', 'lib', 'lib64'):
        source = Path('/') / name
        if source.is_symlink():
            args += ['--symlink', os.readlink(source), str(source)]
        elif source.is_dir():
            args += ['--ro-bind', str(source), str(source)]
    for name in ('nsswitch.conf', 'ld.so.cache', 'hosts'):
        path = Path('/etc') / name
        if path.is_file():
            args += ['--ro-bind', str(path.resolve()), str(path)]
    env = dict(
        HOME='/bench-home',
        PATH='/usr/bin:/bin',
        SHELL='/bin/bash',
        LANG='C.UTF-8',
        TERM='dumb',
        PYTEST_PLUGINS='_run_observer',
        PYTHONPATH='/work/src',
    )
    if runtime.name == 'cops':
        env['COPS_PYTEST'] = '1'
    return subprocess.run(
        args + ['--chdir', '/work', '--', '/bin/bash', '--noprofile', '--norc', '-c', cmd],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=120,
    )


def patch(work, item):
    checked(item['status'] == 'completed', 'unsuccessful edit')
    for change in item['changes']:
        rel = Path(change['path']).relative_to('/work')
        path = work / rel
        checked(change['kind']['type'] == 'update' and path.resolve().is_relative_to(work), 'unrecognized edit')
        mode = path.stat().st_mode
        diff = f'--- a/{rel}\n+++ b/{rel}\n' + change['diff']
        subprocess.run(
            ['git', 'apply', '--unidiff-zero', '--whitespace=nowarn', '-'],
            cwd=work,
            input=diff,
            text=True,
            check=True,
        )
        path.chmod(mode)


def norm(text):
    text = re.sub(r'^rootdir: /tmp/tmp\.[A-Za-z0-9]+$', 'rootdir: /tmp/tmp.RANDOM', text, flags=re.M)
    text = re.sub(r'/tmp/cops-pytest-[\w-]+', '/tmp/cops-pytest-RANDOM', text)
    text = re.sub(r' in [0-9.]+s', ' in TIME', text)
    return text


def checkrun(work, runtime, tmp, cmd):
    folder = tmp / '.run-receipts'
    seen = set(folder.iterdir()) if folder.exists() else set()
    result = shell(work, runtime, tmp, cmd)
    (obs,) = set(folder.iterdir()) - seen
    o = json.loads(obs.read_text())
    stdout = result.stdout.decode()
    full = stdout
    location = re.search(r'^log (/tmp/cops-pytest-[\w-]+)$', stdout, re.M)
    if location:
        full = (tmp / Path(location[1]).name).read_text()
    ids = sorted(set(re.findall(r'^(?:FAILED|ERROR)\s+(\S+)', full, re.M)))
    checked(len(ids) == o['failed'], 'full pytest log misses failing node IDs')
    return (
        dict(
            exit=result.returncode,
            selection=o['selection_sha256'],
            collected=o['total'],
            failed=o['failed'],
            failed_nodes_sha256=sha(json.dumps(ids).encode()),
            normalized_stdout_sha=sha(norm(stdout).encode()),
            tokens=len(ENC.encode_ordinary(stdout)),
            bytes=len(result.stdout),
        ),
        stdout,
    )


def replay(name, source, fixture, scratch):
    d = source / 'submissions' / name
    trace = d / 'events.jsonl'
    phase = json.loads((d / 'row.json').read_text())['turns']
    spec = json.loads((source / 'plan.json').read_text())
    group = name.split('-')[1]
    work = scratch / 'work'
    shutil.copytree(fixture, work, symlinks=True)
    (work / '.agents').mkdir(exist_ok=True)
    temp = scratch / 'tmp'
    counter = 0
    stage = 0
    calls = []
    milestones = []
    for e in map(json.loads, trace.open()):
        p = e.get('params', {})
        it = p.get('item', {})
        method = e.get('method')
        if method == 'turn/started':
            stage += 1
            reveal(work, stage)
            historical = Counter(
                (k['status'], k['selection_sha256'], k['total'], k['failed'])
                for k in phase[stage - 1]['pytest']
            )
        elif method == 'item/completed' and it['type'] == 'fileChange':
            patch(work, it)
        elif method == 'item/completed' and it['type'] == 'commandExecution':
            args = shlex.split(it['command'])
            checked(
                args[:2] == ['/usr/bin/bash', '-c'] and len(args) == 3 and it['cwd'] == '/work',
                'unexpected shell',
            )
            cmd = args[2]
            if re.search(r'\bpython\s+-m\s+pytest\b', cmd):
                counter += 1
                state = manifest(work)
                state.pop(LTO, None)
                alt = 'cops' if group == 'shell' else 'shell'
                with tempfile.TemporaryDirectory(dir=scratch) as t:
                    clone = Path(t) / 'work'
                    shutil.copytree(work, clone, symlinks=True)
                    tm = Path(t) / 'tmp'
                    if temp.exists():
                        shutil.copytree(temp, tm, symlinks=True)
                    m, other = checkrun(clone, source / 'runtime' / alt, tm, cmd)
                a, actual = checkrun(work, source / 'runtime' / group, temp, cmd)
                k = (a['exit'], a['selection'], a['collected'], a['failed'])
                checked(
                    historical[k] > 0, f'{name}/{counter} outcome or node IDs differ from historical selection'
                )
                historical[k] -= 1
                checked(
                    all(
                        a[k] == m[k]
                        for k in ('exit', 'selection', 'collected', 'failed', 'failed_nodes_sha256')
                    ),
                    'alternate outcome changed',
                )
                live = it['aggregatedOutput']
                saved = dict(
                    stage=stage,
                    index=counter,
                    item_id=it['id'],
                    file_state_sha=sha(json.dumps(state, sort_keys=True).encode()),
                    cmd_sha=sha(cmd.encode()),
                    historical_exit=it['exitCode'],
                    historical_tokens=len(ENC.encode_ordinary(live)),
                    normalized_live_matches=norm(live) == norm(actual),
                    historical_output_bytes=len(live.encode()),
                    shell=a if group == 'shell' else m,
                    cops=m if group == 'shell' else a,
                )
                calls.append(saved)
                (scratch / f'call-{counter}-alternate.txt').write_text(other)
                (scratch / f'call-{counter}-live-renderer.txt').write_text(actual)
                checked(a['exit'] == it['exitCode'], 'historical exit changed')
            else:
                x = shell(work, source / 'runtime' / group, temp, cmd)
                checked(
                    x.returncode == it['exitCode'],
                    f'{name}/stage{stage} other shell changed exit ({cmd[:55]}): {x.returncode}/{it["exitCode"]} {x.stdout[-100:]}',
                )
        elif method == 'turn/completed':
            checked(not +historical, 'lost historical test session')
            snap = d / f'milestone-{stage}'
            checked(
                fixture_hash(snap) == phase[stage - 1]['submission_sha256'], 'stored milestone checksum changed'
            )
            old, new = manifest(snap), manifest(work)
            mismatch = {f for f in set(old) | set(new) if old.get(f) != new.get(f)}
            checked(not mismatch - {LTO}, f'{name}/stage{stage} replay state differs: {sorted(mismatch)[:12]}')
            if LTO in mismatch:
                shutil.copy2(snap / LTO, work / LTO)
            milestones.append(dict(source_manifest_match=True, nondeterministic_compiler_outputs=len(mismatch)))
    return dict(arm=name, events_sha=file_sha(trace), calls=calls, milestones=milestones)


def main():
    import tiktoken

    global ENC
    ENC = tiktoken.get_encoding('o200k_base')
    p = argparse.ArgumentParser(description=__doc__)
    for field in ('root', 'fixture', 'out'):
        p.add_argument('--' + field, type=Path, required=True)
    p.add_argument('--arm', choices=ORDER, required=True)
    a = p.parse_args()
    root = a.root.resolve()
    f = a.fixture.resolve()
    out = a.out.resolve()
    plan = json.loads((root / 'plan.json').read_text())
    checked(fixture_hash(f) == plan['fixture_sha256'], 'fixture changed')
    for k in ('shell', 'cops'):
        checked(digests(root / 'runtime' / k) == plan['runtime_sha256'][k], 'installed runtime changed')
    dest = out / a.arm
    dest.mkdir(parents=True)
    save_json(dest / 'replay.json', replay(a.arm, root, f, dest))


if __name__ == '__main__':
    main()
