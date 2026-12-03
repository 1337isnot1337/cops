"""Benchmark automatic pytest output handling using identical unhinted release briefs."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import sysconfig
import time
import traceback

import agent_adapter
from agents import fixture_hash, save_json
from warm_session import session
from warm_workflows import record_turn

HERE = Path(__file__).resolve().parent
ORDER = ('1-plain', '1-auto', '2-auto', '2-plain')
OBSERVER = '''"""Session-local non-rendering benchmark receipts."""
import json
import os
from pathlib import Path
import time

def pytest_sessionfinish(session, exitstatus):
    receipt = dict(status=int(exitstatus), collected=int(session.testscollected),
                   failed=int(session.testsfailed),
                   compact=bool(getattr(session.config, '_cops_agent_compact', False)),
                   plugin_loaded=session.config.pluginmanager.hasplugin('cops_pytest_agent'))
    path = Path('/tmp/.run-receipts') / ('%d-%d' % (os.getpid(),time.time_ns()))
    path.write_text(json.dumps(receipt))
'''


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def setup(args, run, private):
    directory = args.out / 'artifacts'
    enabled = run.endswith('auto')
    meter = private / 'observations'
    meter.mkdir()
    namespace = agent_adapter._namespace
    shell_env = agent_adapter._shell_env
    site = subprocess.check_output(['/usr/bin/python3', '-c', 'import sysconfig;print(sysconfig.get_path("purelib"))'], text=True).strip()
    overlay = private / 'site-overlay'
    overlay.mkdir()
    files = {'_run_observer': args.out/'observer.py',
                 'cops_pytest': directory/'cops_pytest.py', 'cops_pytest_agent': directory/'cops_pytest_agent.py'}
    for name,p in files.items():
        source = p if p.exists() else args.out/'empty.py'
        if enabled and not p.is_file():
            raise RuntimeError('missing treatment module '+name)
        shutil.copyfile(source, overlay/(name+'.py'))
    def modified(arm, work, state, context=None):
        command, env = namespace(arm, work, state, context)
        mounts = ['--bind',str(meter),'/tmp/.run-receipts', '--overlay-src', site,
                  '--overlay-src', str(overlay), '--ro-overlay', site]
        pos=command.index('--chdir')
        command[pos:pos]=mounts
        env['PYTEST_PLUGINS']='_run_observer'+(',cops_pytest_agent' if enabled else '')
        return command, env
    agent_adapter._namespace = modified
    agent_adapter._shell_env = lambda e: dict(shell_env(e), PYTEST_PLUGINS=e['PYTEST_PLUGINS'])


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('mode',choices=('plan',*ORDER))
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--fixture',type=Path,required=True)
    args=p.parse_args()
    os.umask(0o077)
    args.out=args.out.resolve()
    args.fixture=args.fixture.resolve(strict=True)
    planfile=args.out/'plan.json'
    files=['unhinted_lifecycle','agents','agent_adapter','warm_session','warm_workflows','warm_commands']
    manifest=dict(order=list(ORDER), model='gpt-6.2-sol', effort='low', timeout=900,
        fixture_sha256=fixture_hash(args.fixture), prompts=[f.read_text().strip() for f in sorted((HERE/'dotenv_lifecycle').glob('*.txt'))],
        harness={s:sha(HERE/(s+'.py')) for s in files}, observer_sha256=hashlib.sha256(OBSERVER.encode()).hexdigest(),
        primary='sum of provider input and output tokens per independently correct full lifecycle; retain all runs and score all milestones',
        secondary=['elapsed active seconds','request count','cached and uncached input and output','shell calls and commands','implicit pytest activation and outcomes'],
        design='two fresh counterbalanced pairs; same cold start and prompts, no practice or hint; artifact version pinned before first treatment; no resampling')
    if args.mode=='plan':
        if planfile.exists():p.error('plan already registered')
        args.out.mkdir(parents=True,exist_ok=True)
        (args.out/'artifacts').mkdir()
        (args.out/'observer.py').write_text(OBSERVER)
        (args.out/'empty.py').touch()
        save_json(planfile,manifest)
        return
    if json.loads(planfile.read_text())!=manifest:raise RuntimeError('registered inputs changed')
    i=ORDER.index(args.mode)
    if i and not (args.out/ORDER[i-1]/'row.json').exists():raise RuntimeError('preceding arm not finished')
    if args.mode.endswith('auto'):
        pinned=json.loads((args.out/'artifacts.json').read_text())
        if {f:sha(args.out/'artifacts'/f) for f in pinned}!=pinned:raise RuntimeError('treatment drift')
    private=args.out/args.mode
    private.mkdir()
    setup(args,args.mode,private)
    work=private/'work'
    shutil.copytree(args.fixture,work,symlinks=True)
    assert fixture_hash(work)==manifest['fixture_sha256']
    row=dict(arm=args.mode,turns=[],status='starting')
    started=time.monotonic()
    try:
        # Check both natural entry points under a user-supplied PYTHONPATH. Store
        # receipts outside the worktree and discard these two probe receipts.
        probe=('d=$(mktemp -d) && cd "$d" && mkdir src && printf "def test_ok(): assert True\\n" > test_sample.py && '
               'PYTHONPATH=src pytest -q test_sample.py && PYTHONPATH=src python -m pytest -q test_sample.py')
        command,env=agent_adapter.shell_probe('control',work,private,probe)
        result=subprocess.run(command,env=env,capture_output=True,text=True,timeout=40)
        (private/'preflight.txt').write_text(result.stdout+result.stderr)
        result.check_returncode()
        probes=list((private/'observations').iterdir())
        assert len(probes)==2 and all(json.loads(f.read_text())['compact']==args.mode.endswith('auto') for f in probes)
        for f in probes:f.unlink()
        with session('control',work,private,manifest['model'],manifest['effort']) as (agent,start):
            row.update(startup_seconds=start, thread_id=agent.thread)
            seen=set()
            for n,prompt in enumerate(manifest['prompts'],1):
                phase,_=record_turn(agent,prompt,f'scored{n}','control',row,private,manifest['timeout'])
                receipt_files=set((private/'observations').iterdir())
                phase['pytest']=[json.loads(f.read_text()) for f in sorted(receipt_files-seen)]
                seen=receipt_files
                if phase['status']!='completed':
                    row['status']='turn_failed'
                    break
                snap=private/f'milestone-{n}'
                shutil.copytree(work,snap,symlinks=True,ignore=shutil.ignore_patterns('.git','__pycache__','.pytest_cache'))
                phase['submission_sha256']=fixture_hash(snap)
                save_json(private/'progress.json',row)
            else:
                row['status']='completed'
    except Exception:
        row['status']='infrastructure_error'
        (private/'error.log').write_text(traceback.format_exc())
    finally:
        row['process_seconds']=time.monotonic()-started
        save_json(private/'row.json',row)
        print(args.mode,row['status'],flush=True)

if __name__=='__main__':
    main()
