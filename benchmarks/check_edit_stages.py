"""Offline prospective checks for stage isolation and identical files in a managed-hook experiment."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from unittest.mock import patch

from edit_feedback_smoke import Model
from http.server import HTTPServer
from threading import Thread
from warm_session import session
from edit_feedback_trial import assets, config, ctx_for
from warm_workflows import file_sha

PROBE = """
set -eu
python - <<'END'
from pathlib import Path
import hashlib,json,os
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
base=Path('/usr/local/lib/agent-check')
phases=base/'stages'
flags=[]
for p in Path('/proc').glob('[0-9]*/cmdline'):
    try:
        args=p.read_bytes().split(b'\\x00')
        flags.extend(x.decode() for x,y in zip(args,args[1:]) if x in (b'--enable',b'--disable') and y==b'hooks')
    except OSError:
        pass
print(json.dumps(dict(visible_stages={p.name:sha(p) for p in sorted(phases.iterdir())},
    active_manifest=sha(Path('/etc/codex/requirements.toml')), native=sha(base/'cops-after-edit'),
    check=sha(Path('/usr/local/bin/atomic-check')), shell_has_controller_switch='COPS_BENCH_EDIT_HOOKS' in os.environ,
    readable_process_switches=flags, protected_inputs_visible=[Path(p).is_file() for p in PROTECTED])))
END
"""


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for n in ('fixture', 'fixed', 'hook', 'out'):
        p.add_argument('--' + n, type=Path, required=True)
    a = p.parse_args()
    a.out.mkdir(mode=0o700, parents=True)
    a.out = a.out.resolve()
    with tempfile.TemporaryDirectory() as ephemeral:
        scratch = Path(ephemeral)
        profile = scratch / 'profile'
        profile.mkdir()
        with patch.dict(os.environ, CODEX_HOME=str(profile)):
            smoke = a.out / 'real-client'
            subprocess.run(
                [
                    sys.executable,
                    str(Path(__file__).with_name('edit_feedback_smoke.py')),
                    '--fixture',
                    str(a.fixture),
                    '--fixed',
                    str(a.fixed),
                    '--hook',
                    str(a.hook),
                    '--out',
                    str(smoke),
                    '--identical-manifest',
                ],
                check=True,
            )
            protected = scratch / 'controller'
            protected.mkdir()
            for n in [
                'stage-2-brief',
                'stage-3-brief',
                'other-assignment',
                'grading-oracle',
            ]:
                (protected / n).write_text(os.urandom(32).hex())
            stages = {}
            for name in ('plain', 'hook'):
                out = scratch / name
                out.mkdir()
                work = out / 'work'
                shutil.copytree(a.fixture, work)
                private = out / 'private'
                private.mkdir()
                assets(out, a.fixture, a.hook)
                manifest = config(True).removeprefix('[features]\nhooks=true\n')
                for f in ('plain.toml', 'hook.toml'):
                    (out / 'assets' / f).write_text(manifest)
                directory = out / 'assets/stages'
                directory.mkdir()
                ctx = ctx_for(out, private, name)
                ctx['edit_feedback']['startup_hooks'] = name == 'hook'
                corpus = {}
                rows = []
                with HTTPServer(('127.0.0.1', 0), Model) as srv:
                    settings = [
                        'model_provider="fixture"',
                        'model_providers.fixture.name="Fixture"',
                        f'model_providers.fixture.base_url="http://127.0.0.1:{srv.server_port}/v1"',
                        'model_providers.fixture.wire_api="responses"',
                        'model_providers.fixture.requires_openai_auth=false',
                        'model_providers.fixture.supports_websockets=false',
                        'model_providers.fixture.stream_max_retries=0',
                    ]
                    opts = [word for value in settings for word in ('-c', value)]
                    worker = Thread(target=srv.serve_forever, daemon=True)
                    worker.start()
                    try:
                        with session(
                            'control',
                            work,
                            private,
                            'gpt-6.2-sol',
                            'low',
                            opts,
                            context=ctx,
                        ) as (agent, _):
                            for stage in range(1, 4):
                                filename = f'check_{stage}.py'
                                content = f'# fixture stage {stage}\n'
                                pending = directory / '.new'
                                pending.write_text(content)
                                pending.replace(directory / filename)
                                corpus[filename] = hashlib.sha256(
                                    content.encode()
                                ).hexdigest()
                                srv.requests = []
                                srv.stage = stage
                                srv.probe_command = PROBE.replace(
                                    'PROTECTED',
                                    repr([str(f) for f in protected.iterdir()]),
                                )
                                turn, _ = agent.turn(
                                    f'Offline stage probe sentinel_{stage}_31ad.', 35
                                )
                                first = srv.requests[0]
                                assert (
                                    len(srv.requests) == 2
                                    and turn['successful_shell_calls'] == 1
                                )
                                raw = json.dumps(srv.requests)
                                assert not any(
                                    f'sentinel_{future}_31ad' in raw
                                    for future in range(stage + 1, 4)
                                )
                                events = (
                                    (private / 'events.jsonl').read_text().splitlines()
                                )
                                shell = [
                                    e['params']['item']
                                    for line in events
                                    if (e := json.loads(line)).get('method')
                                    == 'item/completed'
                                    and e['params'].get('turnId') == turn['turn_id']
                                    and e['params']['item'].get('type')
                                    == 'commandExecution'
                                ]
                                assert len(shell) == 1
                                record = json.loads(shell[0]['aggregatedOutput'])
                                assert record['visible_stages'] == corpus and not any(
                                    record['protected_inputs_visible']
                                )
                                assert (
                                    record['active_manifest']
                                    == hashlib.sha256(manifest.encode()).hexdigest()
                                )
                                assert (
                                    record['native'] == file_sha(a.hook)
                                    and not record['readable_process_switches']
                                    and not record['shell_has_controller_switch']
                                )
                                record['tools_sha256'] = hashlib.sha256(
                                    json.dumps(
                                        first.get('tools'), sort_keys=True
                                    ).encode()
                                ).hexdigest()
                                record['future_briefs_visible'] = False
                                record['provider_requests'] = len(srv.requests)
                                rows.append(record)
                    finally:
                        srv.shutdown()
                        worker.join()
                stages[name] = rows
            assert stages['plain'] == stages['hook']
            result = dict(
                stage_probes=stages,
                native_sha256=file_sha(a.hook),
                client_probes={
                    n: json.loads((smoke / n / 'check.json').read_text())
                    for n in ('control', 'failure', 'success')
                },
                scope='Three turns of one real app-server conversation per arm; a model-issued shell probe at each simulated stage checked trusted file digests, future-stage inputs, another assignment sentinel, grader sentinel, environment and readable process switches. A separate real Codex client loopback probe checked matched manifest delivery. No paid model calls.',
            )
            (a.out / 'summary.json').write_text(json.dumps(result, indent=2) + '\n')
            print(a.out / 'summary.json')


if __name__ == '__main__':
    main()
