"""Check shell wait and output defaults in an installed Codex client using only loopback."""
import argparse
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from threading import Thread

HERE = Path(__file__).resolve().parent
SCRIPT = r"""
const long = "sleep 11.5", short = "sleep 0.4; exit 7";
const shells = await Promise.all([
    tools.exec_command({cmd:long}), tools.exec_command({cmd:long,yield_time_ms:10000}),
    tools.exec_command({cmd:short}), tools.exec_command({cmd:short,yield_time_ms:10000})
]);
const wait = [];
for (const r of shells) {
    const ongoing = Boolean(r.session_id);
    const final = ongoing ? await tools.write_stdin({session_id:r.session_id,chars:"",yield_time_ms:3000}) : r;
    wait.push([Number(r.wall_time_seconds.toFixed(2)),ongoing,final.exit_code]);
}
const cmd = "python3 -c 'print(\"abc \" * 18000)'";
const reports = await Promise.all([tools.exec_command({cmd}),tools.exec_command({cmd,max_output_tokens:10000})]);
text({wait,cap:reports.map(r=>[r.output.length,r.original_token_count]),same_output:reports[0].output===reports[1].output})
"""


def inside():
    # probe and its synthetic SSE responses are the only modules copied into /trusted.
    import probe
    probe.JS['defaults'] = SCRIPT
    with ThreadingHTTPServer(('127.0.0.1', 0), probe.Provider) as server:
        server.client = 'codex'
        server.schedule = ['defaults', 'done']
        server.requests = []
        Thread(target=server.serve_forever, daemon=True).start()
        address = f'http://127.0.0.1:{server.server_port}'
        command, env = probe.client_args('codex', address, False)
        try:
            subprocess.run(command, env=env, cwd='/work', check=True, capture_output=True, timeout=75)
        finally:
            server.shutdown()
        if len(server.requests) != 2:
            raise ValueError('expected one tool call and one final response')
        replies = [item['output'] for item in server.requests[1]['input']
                   if item.get('type') == 'custom_tool_call_output']
        reply, = replies
        parts = [item.get('text', '') for item in reply] if isinstance(reply, list) else [reply]
        for part in parts:
            index = part.find('{"wait":')
            if index >= 0:
                result, _ = json.JSONDecoder().raw_decode(part[index:])
                print(json.dumps(result))
                return
        raise ValueError('shell bridge did not return the measurement')


def capture(release):
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        for name in ['home/.codex', 'work', 'trusted']:
            (root / name).mkdir(parents=True)
        sources = {'probe.py': HERE.parent / 'dispatcher_cost/probe.py',
                   'envelopes.py': HERE.parents[1] / 'tests/test_edit_feedback_clients.py',
                   'default_probe.py': Path(__file__)}
        for name, source in sources.items():
            shutil.copyfile(source, root / 'trusted' / name)
        command = ['bwrap', '--unshare-all', '--die-with-parent', '--new-session', '--clearenv',
                   '--ro-bind', '/usr', '/usr', '--symlink', 'usr/bin', '/bin', '--symlink', 'usr/lib', '/lib',
                   '--symlink', 'usr/lib', '/lib64', '--dev', '/dev', '--proc', '/proc', '--tmpfs', '/tmp',
                   '--dir', '/etc/codex', '--ro-bind', str(release.resolve(strict=True)), '/client',
                   '--ro-bind', str(root / 'trusted'), '/trusted', '--bind', str(root / 'home'), '/home/mock',
                   '--bind', str(root / 'work'), '/work', '--setenv', 'HOME', '/home/mock',
                   '--setenv', 'CODEX_HOME', '/home/mock/.codex', '--setenv', 'PATH', '/trusted:/usr/bin:/bin',
                   '--setenv', 'SHELL', '/bin/bash', '--setenv', 'LANG', 'C.UTF-8', '--chdir', '/work',
                   '--', '/usr/bin/python3', '/trusted/default_probe.py', '--inside']
        subprocess.run(command, check=True, timeout=85)


if __name__ == '__main__':
    if sys.argv[1:] == ['--inside']:
        inside()
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument('release', type=Path, help='installed Linux standalone Codex release directory')
        capture(parser.parse_args().release)
