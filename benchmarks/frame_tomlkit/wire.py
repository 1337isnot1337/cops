"""No-account, loopback-only check of the real client's framing and usage evidence."""

import argparse
import hashlib
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
from queue import Queue
import shutil
import subprocess
import sys
import tempfile
from threading import Thread


def inside(arm):
    import agent_adapter
    import probe
    from budget import BudgetSession, ReceiptLimit
    from fixture import GUIDE, SETUP
    from measure import measure
    from warm_session import Session

    use = arm == 'frame'
    capped = arm.startswith('cap-')
    for i in range(3):
        args = json.dumps({'cmd': f"printf 'stage-{i}\\nline-two\\n'"})
        probe.JS[str(i)] = (
            (SETUP if i == 0 else '') + 'await eval(load("x"))(' + args + ')'
            if use
            else 'text(await tools.exec_command(' + args + '))'
        )
    with ThreadingHTTPServer(('127.0.0.1', 0), probe.Provider) as server:
        server.client, server.requests, server.schedule = 'codex', [], ['0', 'done', '1', 'done', '2', 'done']
        Thread(target=server.serve_forever, daemon=True).start()
        cmd = [
            '/opt/codex/bin/codex',
            '--no-daemon',
            'app-server',
            '--listen',
            'stdio://',
            *agent_adapter._settings('control', os.environ),
        ]
        for setting in [
            'model_provider="mock"',
            'model_providers.mock.name="mock"',
            f'model_providers.mock.base_url="http://127.0.0.1:{server.server_port}/v1"',
            'model_providers.mock.wire_api="responses"',
            'model_providers.mock.supports_websockets=false',
        ]:
            cmd += ['-c', setting]
        q = Queue()
        private = Path('/tmp')
        events = private / 'events.jsonl'
        with subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True
        ) as process:

            def read():
                with events.open('w') as stream:
                    for line in process.stdout:
                        stream.write(line)
                        q.put(json.loads(line))
                q.put(None)

            reader = Thread(target=read, daemon=True)
            reader.start()
            try:
                session = Session(process, q, private)
                session.start('gpt-6.2-sol', 'low', raw_events=True)
                if capped:
                    limits = {
                        'max_observed_responses': 1 if arm == 'cap-requests' else 5,
                        'max_observed_tokens': 150 if arm == 'cap-tokens' else 1000,
                    }
                    session = BudgetSession(session, limits, private)
                for i in range(3):
                    prompt = Path('/trusted', f'{i+1}.txt').read_text().strip()
                    if i == 0 and use:
                        prompt += '\n\n' + GUIDE
                    session.turn(prompt, 22)
            except ReceiptLimit:
                if not capped:
                    raise
            finally:
                process.terminate()
                process.wait(6)
                reader.join()
                server.shutdown()
        result = measure(events)
        observed = result['counts']
        assert (
            result['usage']['totalTokens'] == result['usage']['inputTokens'] + result['usage']['outputTokens']
        )
        if capped:
            expected = 1 if arm == 'cap-requests' else 2
            assert len(server.requests) == expected and observed['usage_updates'] == expected
        else:
            assert len(server.requests) == observed['raw_responses'] == observed['usage_updates'] == 6
            assert observed['shell_started'] == observed['shell_completed'] == 3
            assert observed.get('literal_reuse_sites', 0) == 3 * use
            assert observed.get('literal_setup_calls', 0) == int(use)
            assert observed.get('framed_replies_observed', 0) == 3 * use
        counts = [
            sum(
                GUIDE in c.get('text', '')
                for m in r['input']
                if m.get('role') == 'user'
                for c in m.get('content', [])
                if isinstance(c, dict)
            )
            for r in server.requests
        ]
        assert counts == [int(use)] * len(counts)
        tools = next(v['tools'] for v in server.requests[0]['input'] if v.get('type') == 'additional_tools')
        return dict(
            arm=arm,
            requests=len(server.requests),
            counts=observed,
            guide_count_by_request=counts,
            tokens=result['usage']['totalTokens'],
            tools_sha256=hashlib.sha256(json.dumps(tools, sort_keys=True).encode()).hexdigest(),
        )


def capture(prepared, release, arm):
    import sysconfig
    from fixture import BENCH, HERE
    from workspace import workspace

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        trusted = d / 'trusted'
        trusted.mkdir()
        files = [HERE / x for x in ('wire.py', 'measure.py', 'fixture.py', '1.txt', '2.txt', '3.txt')]
        files += [
            BENCH / x
            for x in (
                'agents.py',
                'agent_adapter.py',
                'warm_session.py',
                'packaging_ordinary/budget.py',
                'dispatcher_cost/probe.py',
                'code_mode_wrappers/onboarding_recipes.py',
            )
        ]
        for f in files:
            shutil.copy2(f, trusted / f.name)
        shutil.copy2(BENCH.parent / 'tests/test_edit_feedback_clients.py', trusted / 'envelopes.py')
        work = d / 'work'
        workspace(prepared / 'base', work, json.loads((prepared / 'fixture.json').read_text())['base_files'])
        args = [
            'bwrap',
            '--unshare-all',
            '--die-with-parent',
            '--new-session',
            '--clearenv',
            '--ro-bind',
            '/usr',
            '/usr',
            '--tmpfs',
            '/usr/local',
            '--symlink',
            'usr/bin',
            '/bin',
            '--symlink',
            'usr/lib',
            '/lib',
            '--symlink',
            'usr/lib',
            '/lib64',
            '--dev',
            '/dev',
            '--proc',
            '/proc',
            '--tmpfs',
            '/tmp',
            '--dir',
            '/home/mock/.codex',
            '--dir',
            '/bench-home',
            '--dir',
            '/runner-state',
            '--dir',
            '/etc/codex',
            '--bind',
            str(work),
            '/work',
            '--chdir',
            '/work',
            '--ro-bind',
            str(prepared / 'runtime'),
            '/usr/local/lib/bench-python',
            '--ro-bind',
            str(trusted),
            '/trusted',
            '--ro-bind',
            str(release),
            '/opt/codex',
        ]
        installed = Path(sysconfig.get_path('purelib')) / 'tomlkit'
        for command_name in ('pytest', 'py.test'):
            args += ['--ro-bind', str((prepared / 'runtime') / 'pytest-entry'), '/usr/bin/' + command_name]
        for package in [installed, *sorted(installed.parent.glob('tomlkit-*.dist-info'))]:
            if package.is_dir():
                args += ['--tmpfs', str(package)]
        for name, value in dict(
            HOME='/bench-home',
            CODEX_HOME='/home/mock/.codex',
            CODEX_SQLITE_HOME='/runner-state',
            PATH='/usr/bin:/bin',
            SHELL='/bin/bash',
            LANG='C.UTF-8',
            TERM='dumb',
            USER='bench',
            PYTHONDONTWRITEBYTECODE='1',
            PYTEST_DISABLE_PLUGIN_AUTOLOAD='1',
            PYTHONPATH='/work:/usr/local/lib/bench-python',
        ).items():
            args += ['--setenv', name, value]
        return json.loads(
            subprocess.check_output(args + ['--', 'python', '/trusted/wire.py', '--inside', arm], timeout=98)
        )


if __name__ == '__main__':
    if sys.argv[1:2] == ['--inside']:
        result = inside(sys.argv[2])
    else:
        p = argparse.ArgumentParser(description=__doc__)
        p.add_argument('--prepared', type=Path, required=True)
        p.add_argument(
            '--release', type=Path, required=True, help='standalone Codex directory with bin/codex'
        )
        p.add_argument('arm', choices=('frame', 'plain', 'cap-requests', 'cap-tokens'))
        a = p.parse_args()
        result = capture(a.prepared.resolve(), a.release.resolve(), a.arm)
    print(json.dumps(result, indent=2))
