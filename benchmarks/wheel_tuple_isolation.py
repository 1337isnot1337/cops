"""Check shell-visible fixture, pytest environment and stage isolation without using a provider."""

import argparse, hashlib, json, os, tempfile, shutil, subprocess
from pathlib import Path
from wheel_tuple_trial import reveal, context_for, shell_probe
from agent_adapter import _namespace, _settings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('root', 'fixture', 'out'):
        parser.add_argument('--' + name, required=True, type=Path)
    args = parser.parse_args()
    charged, fixture, out = args.root.resolve(), args.fixture.resolve(), args.out.resolve()
    out.mkdir()
    results = {}
    with tempfile.TemporaryDirectory() as td:
        home = Path(td) / 'fresh'
        home.mkdir()
        os.environ['CODEX_HOME'] = str(home)
        for group in ('base', 'tuple'):
            priv = out / group
            priv.mkdir()
            work = priv / 'work'
            shutil.copytree(fixture, work)
            ctx = context_for(priv, charged / 'runtime' / group, True)
            _, env = _namespace('control', work, priv, ctx)
            settings = _settings('control', env)
            phases = []
            for i in range(1, 4):
                reveal(work, i)
                script = '''python - <<'INNER'
import os,json,hashlib
from pathlib import Path
from importlib.util import find_spec
print(json.dumps(dict(
    environment=sorted(os.environ.get(k,'') for k in ('HOME','PATH','PYTEST_PLUGINS')),
    stage_names=sorted(p.name for p in Path('/work/tests').glob('test_release_stage*.py')),
    grading_path=Path('/checks.py').exists(),next_prompt=Path('/work/benchmarks/wheel_tuple/2.txt').exists(),
    private_root=Path('%s').exists(),
    variants=[find_spec(k).origin for k in ('_run_observer','cops_pytest_agent','cops_pytest')],
    active_cli_hash=hashlib.sha256(Path('/work/src/wheel/cli/__init__.py').read_bytes()).hexdigest())))
INNER''' % charged
                args, env = shell_probe('control', work, priv, script, context=ctx)
                p = subprocess.run(args, env=env, capture_output=True, check=True, timeout=20)
                v = json.loads(p.stdout)
                assert len(v['stage_names']) == i and not any(
                    v[k] for k in ('grading_path', 'next_prompt', 'private_root')
                )
                phases.append(v)
            results[group] = dict(
                settings_sha256=hashlib.sha256(json.dumps(settings, sort_keys=True).encode()).hexdigest(),
                phases=phases,
            )
        assert results['base'] == results['tuple']
    (out / 'summary.json').write_text(json.dumps(results, indent=2) + '\n')


if __name__ == '__main__':
    main()
