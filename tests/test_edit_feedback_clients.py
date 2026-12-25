"""Real-client integration with loopback-only fake providers and empty credential stores.

Set COPS_TEST_CODEX_RELEASE to a standalone release directory, or COPS_TEST_CLAUDE
to the Claude Code executable. Neither optional test requires an account or model.
"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest

COMMAND = "/trusted/hook --root /work --glob '*.txt' --label probe -- /trusted/check"


def codex_events(i, *, include_commands=False):
    rid = f'resp_{i}'
    response = dict(id=rid, object='response', status='in_progress', model='gpt-6.2-sol', output=[])
    events = [dict(type='response.created', response=response.copy())]
    patches = ['*** Add File: value.txt\n+bad', '*** Update File: value.txt\n@@\n-bad\n+good',
               '*** Update File: value.txt\n@@\n-missing\n+irrelevant']
    if i <= len(patches):
        item = dict(type='custom_tool_call', id=f'ct_{i}', call_id=f'call_{i}', name='apply_patch',
                    input='*** Begin Patch\n' + patches[i - 1] + '\n*** End Patch')
    elif include_commands and i == 4:
        item = dict(type='function_call', id='fc_4', call_id='call_4', name='exec_command',
                    arguments=json.dumps(dict(cmd='printf smoke-shell')))
    elif include_commands and i == 5:
        item = dict(type='custom_tool_call', id='ct_5', call_id='call_5', name='exec',
                    input='text((await tools.exec_command({cmd:"printf smoke-wrapper"})).output)')
    else:
        item = dict(type='message', id='msg_done', role='assistant', status='completed',
                    content=[dict(type='output_text', text='Done.', annotations=[])])
    for event in ('response.output_item.added', 'response.output_item.done'):
        events.append(dict(type=event, output_index=0, item=item))
    response.update(status='completed', output=[item],
                    usage=dict(input_tokens=100, output_tokens=13, total_tokens=113))
    return events + [dict(type='response.completed', response=response)]


def claude_events(i, model):
    message = dict(type='message', id=f'msg_{i}', role='assistant', model=model, content=[],
                   stop_reason=None, stop_sequence=None, usage=dict(input_tokens=10, output_tokens=0))
    events = [dict(type='message_start', message=message)]
    if i <= 3:
        path = '/work/value.txt'
        inputs = [dict(file_path=path, content='bad\n'),
                  dict(file_path=path, old_string='bad', new_string='good'),
                  dict(file_path=path, old_string='missing', new_string='irrelevant')]
        block = dict(type='tool_use', id=f'tool_{i}', name='Write' if i == 1 else 'Edit', input={})
        delta = dict(type='input_json_delta', partial_json=json.dumps(inputs[i - 1]))
        stop = 'tool_use'
    else:
        block, delta, stop = dict(type='text', text=''), dict(type='text_delta', text='Done.'), 'end_turn'
    events += [dict(type='content_block_start', index=0, content_block=block),
               dict(type='content_block_delta', index=0, delta=delta),
               dict(type='content_block_stop', index=0),
               dict(type='message_delta', delta=dict(stop_reason=stop, stop_sequence=None),
                    usage=dict(output_tokens=7)),
               dict(type='message_stop')]
    return events


def isolated(client, output='stream-json'):
    requests = []

    class Provider(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = self.rfile.read(int(self.headers['Content-Length']))
            if client == 'codex' and self.path == '/v1/responses':
                requests.append(body.decode())
                events = codex_events(len(requests), include_commands=True)
            elif client == 'claude' and self.path.split('?')[0] == '/v1/messages':
                requests.append(body.decode())
                events = claude_events(len(requests), json.loads(body)['model'])
            else:
                self.send_error(404)
                return
            payload = ''.join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream')
            self.send_header('Content-Length', str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    server = ThreadingHTTPServer(('127.0.0.1', 0), Provider)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f'http://127.0.0.1:{server.server_port}'
    env = dict(os.environ)
    if client == 'codex':
        cmd = ['/client/bin/codex', '--no-daemon', 'exec', '--json', '--skip-git-repo-check',
               '--sandbox', 'workspace-write', '-c', 'approval_policy="never"', '-c', 'model_provider="mock"',
               '-c', 'model_providers.mock.name="mock"', '-c', f'model_providers.mock.base_url="{base}/v1"',
               '-c', 'model_providers.mock.wire_api="responses"', '-c', 'model_providers.mock.supports_websockets=false',
               '-c', 'model="gpt-6.2-sol"', '-c', 'features.hooks=true', 'Edit value.txt.']
    else:
        env.update(ANTHROPIC_BASE_URL=base, ANTHROPIC_API_KEY='local-dummy',
                   CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC='1', DISABLE_AUTOUPDATER='1')
        flags = [] if output == 'json' else ['--verbose']
        if output == 'partial':
            flags.append('--include-partial-messages')
        fmt = 'json' if output in ('verbose-json', 'json') else 'stream-json'
        cmd = ['/client', '-p', '--no-session-persistence', '--settings', '/trusted/settings.json',
               '--permission-mode', 'acceptEdits', '--allowedTools', 'Write,Edit', '--model', 'claude-sonnet-4-6',
               *flags, '--output-format', fmt, 'Edit value.txt.']
    try:
        run = subprocess.run(cmd, env=env, cwd='/work', capture_output=True, check=True, timeout=30)
    finally:
        server.shutdown()
        server.server_close()
    assert Path('/work/value.txt').read_text() == 'good\n'
    assert len(requests) == (6 if client == 'codex' else 4), len(requests)
    failed, passed = 'probe 7: value must be good', 'probe ok 2'
    assert failed not in requests[0] and passed not in requests[0]
    assert failed in requests[1] and passed in requests[2]
    assert 'Success. Updated' in requests[1] if client == 'codex' else 'File created' in requests[1]
    # Clients carry the previous receipts forward. The failed third edit added no receipt.
    assert requests[3].count(passed) == requests[2].count(passed) == 1
    assert Path('/work/check-runs').read_text() == 'x\nx\n'
    sys.stdout.buffer.write(run.stdout)


class InstalledClient(unittest.TestCase):
    def smoke(self, env_name, client, output='stream-json'):
        binary = os.environ.get(env_name)
        if not binary or not shutil.which('bwrap'):
            self.skipTest(f'requires bwrap and {env_name}')
        source = Path(__file__).resolve().parents[1]
        subprocess.run(['make', '-s', 'build/cops-after-edit'], cwd=source, check=True)
        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            for name in ('work', 'home/.codex', 'etc', 'trusted'):
                (tmp / name).mkdir(parents=True)
            shutil.copyfile(source / 'build/cops-after-edit', tmp / 'trusted/hook')
            (tmp / 'trusted/hook').chmod(0o755)
            checker = tmp / 'trusted/check'
            checker.write_text('#!/bin/sh\necho x >> /work/check-runs\n'
                               'if grep -qx good value.txt; then echo "2 passed"; exit 0; fi\n'
                               'echo "value must be good"; exit 7\n')
            checker.chmod(0o755)
            (tmp / 'etc/requirements.toml').write_text(
                '[features]\nhooks=true\n[hooks]\nmanaged_dir="/trusted"\n'
                '[[hooks.PostToolUse]]\nmatcher="^apply_patch$"\n[[hooks.PostToolUse.hooks]]\n'
                f'type="command"\ncommand="{COMMAND}"\ntimeout=10\n'
            )
            (tmp / 'trusted/settings.json').write_text(json.dumps({'hooks': {'PostToolUse': [
                {'matcher': '^(Edit|Write)$', 'hooks': [{'type': 'command', 'command': COMMAND, 'timeout': 10}]}
            ]}}))
            # The ELF loader lives in /usr/lib on Arch and /usr/lib64 on Ubuntu.
            lib64 = 'usr/lib64' if Path('/usr/lib64').is_dir() else 'usr/lib'
            args = ['bwrap', '--unshare-all', '--die-with-parent', '--new-session', '--clearenv',
                    '--ro-bind', '/usr', '/usr', '--symlink', 'usr/bin', '/bin', '--symlink', 'usr/lib', '/lib',
                    '--symlink', lib64, '/lib64', '--dev', '/dev', '--proc', '/proc', '--tmpfs', '/tmp',
                    '--dir', '/etc', '--ro-bind', str(tmp / 'etc'), '/etc/codex', '--ro-bind', binary, '/client',
                    '--ro-bind', str(tmp / 'trusted'), '/trusted', '--ro-bind', str(Path(__file__).resolve()), '/smoke.py',
                    '--bind', str(tmp / 'home'), '/home/mock', '--bind', str(tmp / 'work'), '/work',
                    '--setenv', 'HOME', '/home/mock', '--setenv', 'CODEX_HOME', '/home/mock/.codex',
                    '--setenv', 'PATH', '/usr/bin:/bin', '--setenv', 'SHELL', '/bin/bash',
                    '--setenv', 'LANG', 'C.UTF-8', '--chdir', '/work', '--', '/usr/bin/python3', '/smoke.py', client]
            if client == 'claude':
                args.append(output)
            result = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=40)
            self.assertEqual(result.returncode, 0, result.stderr)
            totals = subprocess.check_output([sys.executable, '-IS', source / 'cops.py', '556', '-d', '-'],
                                             input=result.stdout, text=True, timeout=10)
            row = json.loads(totals)
            if client == 'claude':
                self.assertEqual((row['input_tokens'], row['output_tokens'], row['num_turns']), (40, 28, 4))
                self.assertEqual((row['tool_calls'], row['result_only_runs']), (0, 1) if output == 'json' else (3, 0))
                self.assertEqual(row['tool_counts'], {} if output == 'json' else {'Write': 1, 'Edit': 2})
                self.assertIsNone(row['numeric_commands'])
            else:
                self.assertEqual((row['input_tokens'], row['output_tokens']), (600, 78))
                self.assertEqual((row['tool_calls'], row['command_executions'], row['file_change_items']), (5, 2, 2))
                self.assertEqual((row['commands_with_text'], row['numeric_commands']), (2, {}))

    def test_codex(self):
        self.smoke('COPS_TEST_CODEX_RELEASE', 'codex')

    def test_claude(self):
        for output in ('stream-json', 'partial', 'json', 'verbose-json'):
            with self.subTest(output=output):
                self.smoke('COPS_TEST_CLAUDE', 'claude', output)


if __name__ == '__main__':
    if sys.argv[1:2] in (['codex'], ['claude']):
        isolated(*sys.argv[1:])
    else:
        unittest.main()
