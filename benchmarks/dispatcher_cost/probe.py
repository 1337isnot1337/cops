"""Measure a fixed read through installed clients using only a loopback provider."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from threading import Thread

HERE = Path(__file__).resolve().parent
PROMPT = 'Return the worktree root.'
JS = {
    'shell': 'text(await tools.exec_command({cmd:"33"}))',
    'lean': 'text((await tools.exec_command({cmd:"33"})).output)',
    'lookup': "text(ALL_TOOLS.filter(x=>x.name.endsWith('__c__t')))",
    'mcp': 'text((await tools.mcp__c__t({c:"33"})).content[0].text)',
}
ANTHROPIC = {
    'shell': ('Bash', {'command': '33'}),
    'lookup': ('ToolSearch', {'query': 'select:mcp__c__t'}),
    'mcp': ('mcp__c__t', {'c': '33'}),
}


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def steps(arm, count):
    calls = ['lookup'] if arm == 'cold' else []
    action = {'cold': 'mcp', 'known': 'mcp', 'lean': 'lean', 'stock': 'shell', 'idle': 'shell'}[arm]
    return calls + [action] * count + ['done']


def events(client, action, sequence, model):
    # The common SSE fixtures supply the two providers' start/delta/completion envelopes.
    import envelopes
    done = action == 'done'
    if client == 'codex':
        result = envelopes.codex_events(4 if done else 1)
        for event in result:
            if 'response' in event:
                event['response']['id'] = f'resp_{sequence}'
        if not done:
            item = result[-1]['response']['output'][0]
            item.update(name='exec', namespace='functions', input=JS[action],
                        id=f'ct_{sequence}', call_id=f'call_{sequence}')
    else:
        result = envelopes.claude_events(4 if done else 1, model)
        result[0]['message']['id'] = f'msg_{sequence}'
        if not done:
            name, params = ANTHROPIC[action]
            result[1]['content_block'].update(id=f'tool_{sequence}', name=name)
            result[2]['delta']['partial_json'] = compact(params)
    return result


class Provider(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        expected = '/v1/responses' if self.server.client == 'codex' else '/v1/messages'
        if self.path.split('?')[0] != expected:
            self.send_error(404)
            return
        req = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        step = len(self.server.requests)
        if step >= len(self.server.schedule):
            self.send_error(400)
            return
        self.server.requests.append(req)
        stream = events(self.server.client, self.server.schedule[step], step + 1, req['model'])
        body = ''.join(f"event: {e['type']}\ndata: {compact(e)}\n\n" for e in stream).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def client_args(client, endpoint, configured):
    env = dict(os.environ)
    if client == 'codex':
        args = ['/client/bin/codex', '--no-daemon', 'exec', '--json', '--skip-git-repo-check',
                '--sandbox', 'workspace-write']
        config = ['approval_policy="never"', 'model_provider="mock"', 'model_providers.mock.name="mock"',
                  f'model_providers.mock.base_url="{endpoint}/v1"', 'model_providers.mock.wire_api="responses"',
                  'model_providers.mock.supports_websockets=false', 'model="gpt-6.2-sol"',
                  'allow_login_shell=false', 'shell_environment_policy.set.PATH="/trusted:/usr/bin:/bin"']
        if configured:
            config.extend(['mcp_servers.c.command="/usr/bin/python3"', 'mcp_servers.c.args=["/trusted/fixture.py"]',
                           'mcp_servers.c.default_tools_approval_mode="approve"'])
        for value in config:
            args.extend(['-c', value])
    else:
        env.update(ANTHROPIC_BASE_URL=endpoint, ANTHROPIC_API_KEY='local-dummy',
                   CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC='1', DISABLE_AUTOUPDATER='1')
        args = ['/client', '-p', '--no-session-persistence', '--strict-mcp-config', '--permission-mode',
                'acceptEdits', '--allowedTools', 'Bash(33)', 'mcp__c__t', '--model', 'claude-sonnet-4-6',
                '--output-format', 'json']
        if configured:
            server = {'command': '/usr/bin/python3', 'args': ['/trusted/fixture.py']}
            args.extend(['--mcp-config', compact({'mcpServers': {'c': server}})])
    return args + ['--', PROMPT], env


def isolated(client, arm, count):
    subprocess.run(['git', 'init', '-q', '/work'], check=True)
    with ThreadingHTTPServer(('127.0.0.1', 0), Provider) as server:
        server.client, server.schedule, server.requests = client, steps(arm, count), []
        Thread(target=server.serve_forever, daemon=True).start()
        args, env = client_args(client, f'http://127.0.0.1:{server.server_port}', arm in ('known', 'cold', 'idle'))
        try:
            subprocess.run(args, env=env, cwd='/work', check=True, stdout=subprocess.DEVNULL, timeout=90)
        finally:
            server.shutdown()
        if len(server.requests) != len(server.schedule):
            raise RuntimeError('unexpected number of provider requests')
    receipt = Path('/work/mcp-calls')
    results = receipt.read_text().splitlines() if receipt.exists() else []
    expected = ['/work'] * count if arm in ('known', 'cold') else []
    if results != expected:
        raise RuntimeError('fixture executions did not match scheduled calls')
    Path('/work/wire.json').write_text(compact(dict(requests=server.requests, actions=server.schedule)))


def capture(args):
    with tempfile.TemporaryDirectory() as temp:
        tmp = Path(temp)
        for name in ('home/.codex', 'work', 'trusted'):
            (tmp / name).mkdir(parents=True)
        files = {'33': args.cops, 'probe.py': __file__, 'fixture.py': HERE / 'fixture.py',
                 'envelopes.py': HERE.parents[1] / 'tests/test_edit_feedback_clients.py'}
        for name, source in files.items():
            shutil.copy2(source, tmp / 'trusted' / name)
        command = ['bwrap', '--unshare-all', '--die-with-parent', '--new-session', '--clearenv',
                   '--ro-bind', '/usr', '/usr', '--symlink', 'usr/bin', '/bin', '--symlink', 'usr/lib', '/lib',
                   '--symlink', 'usr/lib', '/lib64', '--dev', '/dev', '--proc', '/proc', '--tmpfs', '/tmp',
                   '--dir', '/etc/codex', '--ro-bind', str(args.client_path.resolve()), '/client',
                   '--ro-bind', str(tmp / 'trusted'), '/trusted', '--bind', str(tmp / 'home'), '/home/mock',
                   '--bind', str(tmp / 'work'), '/work', '--setenv', 'HOME', '/home/mock',
                   '--setenv', 'CODEX_HOME', '/home/mock/.codex', '--setenv', 'PATH', '/trusted:/usr/bin:/bin',
                   '--setenv', 'SHELL', '/bin/bash', '--setenv', 'LANG', 'C.UTF-8', '--chdir', '/work',
                   '--', '/usr/bin/python3', '/trusted/probe.py', '--inside', args.client, args.arm, str(args.calls)]
        subprocess.run(command, check=True, timeout=105)
        # Keep request bodies inside the temporary directory, including client-generated instructions.
        from score import measure
        wire = json.loads((tmp / 'work/wire.json').read_text())
        return measure(args.client, wire['actions'], wire['requests'])


def main():
    if sys.argv[1:2] == ['--inside']:
        isolated(sys.argv[2], sys.argv[3], int(sys.argv[4]))
        return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('client', choices=('codex', 'claude'))
    parser.add_argument('arm', choices=('stock', 'lean', 'cold', 'known', 'idle'))
    parser.add_argument('--calls', type=int, default=24)
    parser.add_argument('--client-path', type=Path, required=True, help='Codex release directory or Claude executable')
    parser.add_argument('--cops', type=Path, default=HERE.parents[1] / 'build/cops')
    args = parser.parse_args()
    if not 0 <= args.calls <= 64 or (args.arm == 'idle' and args.calls) or (args.client == 'claude' and args.arm == 'lean'):
        parser.error('use 0–64 calls, zero for idle, and lean only for Codex')
    print(json.dumps(capture(args), indent=2))


if __name__ == '__main__':
    main()
