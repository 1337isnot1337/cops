"""Verify focused-suite inclusion and the isolated setuptools fixture failure."""

import argparse
from pathlib import Path
import re
import shutil
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from agents import save_json
from wheel_payload.replay import shell


def collected(root, runtime, temp, args):
    p = shell(root, runtime, temp, 'python -m pytest --collect-only -q ' + args)
    assert p.returncode == 0
    ids = {line.strip() for line in p.stdout.decode().splitlines() if re.match(r'^tests/.*::', line)}
    assert ids
    return ids


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for k in ('root', 'fixture', 'out'):
        p.add_argument('--' + k, type=Path, required=True)
    a = p.parse_args()
    runtime = a.root / 'runtime/shell'
    with tempfile.TemporaryDirectory() as t:
        temp = Path(t)
        samples = []
        for label, extra, expected in [('1-shell', '', 29), ('2-cops', ' tests/test_wheelfile.py', 49)]:
            work = temp / label
            shutil.copytree(a.root / 'submissions' / label / 'milestone-1', work)
            focused = collected(
                work,
                runtime,
                temp / (label + '-focus'),
                'tests/cli/test_unpack.py tests/test_release_stage1.py',
            )
            broad = collected(
                work, runtime, temp / (label + '-broad'), 'tests/cli tests/test_release_stage1.py' + extra
            )
            assert len(focused) == 4 and len(broad) == expected and focused <= broad
            samples.append(
                dict(arm=label, focused=len(focused), broad=len(broad), intersection=len(focused & broad))
            )
        controls = []
        for clean in (False, True):
            work = temp / f'fixture-{clean}'
            shutil.copytree(a.root / 'submissions/1-shell/milestone-1', work)
            candidates = [
                d
                for d in (work / 'tests/testdata').rglob('*.egg-info')
                if d.is_dir() and not any(d.iterdir()) and not (a.fixture / d.relative_to(work)).exists()
            ]
            if clean:
                for path in candidates:
                    path.rmdir()
            test = shell(
                work, runtime, temp / f'tmp-{clean}', 'python -m pytest tests/cli/test_unpack.py::test_unpack'
            )
            text = test.stdout.decode()
            assert len(candidates) == 6 and test.returncode == (0 if clean else 1)
            assert ("object has no attribute 'lower'" in text) == (not clean) and ('1 passed' in text) == clean
            controls.append(
                dict(
                    generated_empty_metadata_dirs=len(candidates),
                    removed_in_disposable_copy=int(clean) * len(candidates),
                    exit=test.returncode,
                    passed=clean,
                )
            )
    save_json(a.out, dict(subsets=samples, metadata_control=controls))


if __name__ == '__main__':
    main()
