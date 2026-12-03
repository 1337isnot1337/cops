"""Check all three immutable defects on both actual runtime revisions without a provider."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from unittest.mock import patch
from wheel_tuple_trial import SPEC, REVISIONS, MODULES, blob, reveal, context_for, shell_probe


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for n in ('fixture', 'fixed', 'out'):
        p.add_argument('--' + n, type=Path, required=True)
    a = p.parse_args()
    a.out.mkdir(parents=True)
    result = {}
    with tempfile.TemporaryDirectory() as td:
        profile = Path(td) / 'empty'
        profile.mkdir()
        with patch.dict(os.environ, CODEX_HOME=str(profile)):
            for g, v in REVISIONS.items():
                mod = a.out / (g + '-runtime')
                mod.mkdir()
                for m in MODULES:
                    (mod / m).write_bytes(blob(v, m))
                shutil.copyfile(SPEC / 'observer.py', mod / '_run_observer.py')
                result[g] = {}
                for label, src in [('faulty', a.fixture), ('fixed', a.fixed), ('upstream-options', a.fixture)]:
                    private = a.out / (g + '-' + label)
                    private.mkdir()
                    work = private / 'work'
                    shutil.copytree(src, work)
                    if label == 'fixed':
                        config = work / 'pyproject.toml'
                        config.write_text(
                            config.read_text().replace(
                                'addopts = ["-rsfE",', 'pythonpath = ["src"]\naddopts = ['
                            )
                        )
                    if label == 'upstream-options':
                        (work / 'pyproject.toml').write_bytes((a.fixed / 'pyproject.toml').read_bytes())
                    ctx = context_for(private, mod, True)
                    rows = []
                    for i in range(1, 4):
                        reveal(work, i)
                        assert not any(
                            (work / 'tests' / f'test_release_stage{k}.py').exists() for k in range(i + 1, 4)
                        )
                        command, env = shell_probe(
                            'control',
                            work,
                            private,
                            f'PYTHONPATH=src python -m pytest -q tests/test_release_stage{i}.py',
                            context=ctx,
                        )
                        check = subprocess.run(command, env=env, capture_output=True, timeout=30)
                        raw = check.stdout.decode()
                        (private / f'stage-{i}.txt').write_text(raw)
                        project_frame = next(
                            (
                                line.strip()
                                for line in raw.splitlines()
                                if f'src/wheel/cli/{("unpack","pack","tags")[i-1]}.py:' in line
                            ),
                            None,
                        )
                        rows.append(
                            dict(
                                stage=i,
                                exit=check.returncode,
                                project_frame=project_frame,
                                visible_stage_files=i,
                                stdout_bytes=len(check.stdout),
                            )
                        )
                        receipt = max(ctx['receipts'].iterdir(), key=lambda f: f.stat().st_mtime_ns)
                        rows[-1]['reporter_enabled'] = json.loads(receipt.read_text())['compact']
                        if (
                            check.returncode != int(label != 'fixed')
                            or bool(project_frame) != (label == 'faulty' and g == 'tuple')
                            or rows[-1]['reporter_enabled'] != (label != 'upstream-options')
                        ):
                            raise ValueError(f'{g}/{label}/stage{i} unexpected output; inspect private canary')
                    result[g][label] = rows
    (a.out / 'summary.json').write_text(json.dumps(result, indent=2) + '\n')
    print(a.out / 'summary.json')


if __name__ == '__main__':
    main()
