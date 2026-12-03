"""Reconstruct the frozen private study locally, with no account or provider access."""
import argparse
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile

from verify import ARMS, CONFIGS, HERE, VARIANTS, modules, read_report, run, sha, shell, upstream

sys.path.insert(0, str(HERE.parent))
from agents import fixture_hash

IGNORE = shutil.ignore_patterns('__pycache__', '.pytest_cache')
LTO = 'tests/testdata/abi3extension.dist/build/temp.linux-x86_64-cpython-314/extension.o'


def manifest(work):
    files = {}
    for path in work.rglob('*'):
        rel = path.relative_to(work)
        if path.is_file() and not set(rel.parts).intersection(('.git', '__pycache__', '.pytest_cache')):
            files[rel.as_posix()] = [path.lstat().st_mode, sha(path.read_bytes())]
    return files


def checked(result, message):
    if not result:
        raise ValueError(message)


def apply_event(work, item):
    checked(item['status'] == 'completed', 'unexpected unsuccessful file change')
    for entry in item['changes']:
        rel = Path(entry['path']).relative_to('/work')
        checked(entry['kind']['type'] == 'update' and (work / rel).resolve().is_relative_to(work), 'unexpected changed file')
        mode = (work / rel).stat().st_mode
        diff = f'--- a/{rel}\n+++ b/{rel}\n' + entry['diff']
        subprocess.run(['git', 'apply', '--unidiff-zero', '--whitespace=nowarn', '-'], cwd=work, input=diff,
                       text=True, check=True)
        (work / rel).chmod(mode)


def compare_case(work, tmp, upstream_config, row, cmd, output, outcomes, configs=CONFIGS, variants=VARIANTS):
    files = manifest(work)
    files.pop(LTO, None)
    checked(sha(json.dumps(files, sort_keys=True).encode()) == row['pre_call_files_excluding_lto'], 'pre-command file manifest changed')
    for config in configs:
        for v in variants:
            with tempfile.TemporaryDirectory(dir=tmp) as td:
                box = Path(td)
                copy = box / 'work'
                shutil.copytree(work, copy, symlinks=True, ignore=IGNORE)
                if config == 'upstream':
                    shutil.copyfile(upstream_config, copy / 'pyproject.toml')
                    if row['archives_head']:
                        subprocess.run(['git', '-c', 'user.name=Fixture', '-c', 'user.email=fixture@invalid', 'commit',
                                        '-qm', 'Restore upstream configuration', '--only', 'pyproject.toml'], cwd=copy, check=True)
                actual = run(copy, tmp / v, box / 'tmp', cmd)
                metric = row[config][v]
                expected = dict(outcomes[metric['observed_outcome']], compact=metric['compact'])
                for key in expected:
                    checked(actual[key] == expected[key], f'{row["arm"]} command {row["number"]} {config} {v}: {key} changed')
                output.append(dict(arm=row['arm'], number=row['number'], config=config, revision=v,
                                   stdout=actual['stdout'], log=actual['log'], cat=actual['cat'], wall_ms=actual['wall_ms']))


def audit(study, fixture, archive, selected, timings):
    report = read_report()
    checked(sha((study / 'plan.json').read_bytes()) == report['original_plan_sha256'], 'private plan checksum mismatch')
    plan = json.loads((study / 'plan.json').read_text())
    checked(fixture_hash(fixture) == plan['fixture_sha256'], 'historical starting checkout changed')
    output = []
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        upstream_config = upstream(archive, tmp, report) / 'pyproject.toml'
        for v, ref in report['revisions'].items():
            modules(tmp / v, ref)
        for arm in selected:
            study_arm = study / 'submissions' / arm
            log = study_arm / 'events.jsonl'
            checked(sha(log.read_bytes()) == report['events_sha256'][arm], 'unexpected events file')
            row = json.loads((study_arm / 'row.json').read_text())
            checked(row['status'] == 'completed', 'incomplete historical run')
            tmp_arm = tmp / arm
            history = study / 'runtime' / arm.split('-')[1]
            for mod, expected in plan['runtime_sha256'][arm.split('-')[1]].items():
                checked(sha((history / mod).read_bytes()) == expected, 'historical module changed')
            checked(sha((history / '_run_observer.py').read_bytes()) == plan['study_files_sha256']['observer'], 'historical observer changed')
            work = tmp_arm / 'work'
            shutil.copytree(fixture, work, symlinks=True)
            # Codex exposed an empty project-instructions directory inside its shell namespace.
            (work / '.agents').mkdir(exist_ok=True)
            cases = [r for r in report['calls'] if r['arm'] == arm]
            stage = number = 0
            states = []
            for line in log.read_text().splitlines():
                event = json.loads(line)
                method = event.get('method')
                item = event.get('params', {}).get('item', {})
                if method == 'turn/started':
                    stage += 1
                    milestone = study_arm / f'milestone-{stage}'
                    checked(fixture_hash(milestone) == row['turns'][stage-1]['submission_sha256'], 'historical study snapshot changed')
                    seed = Path('tests') / f'test_release_stage{stage}.py'
                    checked(sha((milestone / seed).read_bytes()) == plan['stage_test_sha256'][stage-1], 'stage input changed')
                    shutil.copyfile(milestone / seed, work / seed)
                elif method == 'item/completed' and item.get('type') == 'fileChange':
                    apply_event(work, item)
                elif method == 'item/completed' and item.get('type') == 'commandExecution':
                    argv = shlex.split(item['command'])
                    checked(argv[:2] == ['/usr/bin/bash', '-c'] and len(argv) == 3 and item['cwd'] == '/work', 'unexpected shell')
                    cmd = argv[2]
                    if re.search(r'python\s+-m\s+pytest\b', cmd):
                        case = cases[number]
                        checked(sha(cmd.encode()) == case['shell_sha256'] and case['stage'] == stage, 'invocation changed')
                        if timings:
                            state = tmp_arm / f'call-{number+1}'
                            shutil.copytree(work, state, symlinks=True, ignore=IGNORE)
                            states.append((state, case, cmd))
                        else:
                            compare_case(work, tmp, upstream_config, case, cmd, output, report['outcomes'])
                        number += 1
                    result, _ = shell(work, history, tmp_arm / 'tmp', cmd)
                    checked(result.returncode == item['exitCode'], 'historical command exit changed')
                elif method == 'turn/completed':
                    saved, actual = manifest(milestone), manifest(work)
                    differing = {f for f in saved.keys() | actual.keys() if saved.get(f) != actual.get(f)}
                    checked(not differing - {LTO}, 'milestone source or derived file changed')
                    if LTO in differing:
                        shutil.copy2(milestone / LTO, work / LTO)
            checked(number == len(cases), 'missed historical invocation')
            if timings:
                for rep in range(3):
                    for index, (state, case, cmd) in enumerate(states):
                        order = VARIANTS if (rep + index) % 2 == 0 else VARIANTS[::-1]
                        compare_case(state, tmp, upstream_config, case, cmd, output, report['outcomes'], ('upstream',), order)
                        for point in output[-2:]:
                            point['repetition'] = rep + 1
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ('study', 'fixture', 'sdist'):
        parser.add_argument('--' + arg, required=True, type=Path)
    parser.add_argument('--timings', action='store_true', help='three paired upstream-config timing rounds per arm')
    parser.add_argument('--arm', nargs='+', choices=ARMS, default=ARMS)
    args = parser.parse_args()
    os.umask(0o077)
    print(json.dumps(audit(args.study.resolve(), args.fixture.resolve(), args.sdist.resolve(), args.arm, args.timings), indent=2))
