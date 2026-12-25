"""Run inside bubblewrap: execute the agent's commands and serve a fixture mailbox.

The box has no network beyond its own loopback. `shell` hands over each command with the
caller's stdout and stderr, so the agent sees ordinary Bash output.
"""
from itertools import count
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
from threading import Thread

from mailserver import Mailbox, serve

RUN = Path('/box')


def execute(command, env, cwd, streams, connection=None):
    process = subprocess.Popen(['/bin/bash', '-c', command], env=env, cwd=cwd, stdin=subprocess.DEVNULL,
                               stdout=streams[0], stderr=streams[1], start_new_session=True)
    if connection is not None:
        def abandoned():
            # The client closes its socket when Claude Code stops a command.
            try:
                closed = not connection.recv(1)
            except OSError:
                closed = True
            if closed and process.poll() is None:
                os.killpg(process.pid, signal.SIGKILL)
        Thread(target=abandoned, daemon=True).start()
    return process.wait()


def handle(connection, number, base, cwd, mailbox):
    with connection:
        data, streams, _, _ = socket.recv_fds(connection, 1 << 20, 2)
        while not data.endswith(b'\n'):
            data += connection.recv(1 << 20)
        request = json.loads(data)
        if request.get('state'):
            reply = mailbox.state()
        else:
            env = {**base, 'COPS_EVAL_COMMAND': str(number)}
            if request.get('session'):
                env.update(CLAUDECODE='1', CLAUDE_CODE_SESSION_ID=request['session'])
            try:
                reply = {'exit': execute(request['command'], env, cwd, streams, connection)}
            finally:
                for stream in streams:
                    os.close(stream)
        try:
            connection.sendall(json.dumps(reply).encode() + b'\n')
        except OSError:
            pass


def main():
    case = json.loads((RUN / 'case.json').read_text())
    os.chdir(case['cwd'])
    mailbox = Mailbox(case)
    if case['mail'].get('server', True):
        serve(mailbox)
    base = {'HOME': '/home/dev', 'USER': 'dev', 'LANG': 'C.UTF-8', 'TERM': 'dumb', 'PATH': '/box/bin:/usr/bin:/bin',
            'GIT_AUTHOR_NAME': 'dev', 'GIT_AUTHOR_EMAIL': 'dev@example.com',
            'GIT_COMMITTER_NAME': 'dev', 'GIT_COMMITTER_EMAIL': 'dev@example.com', **case['env']}
    if case['binding']:
        folder = Path('/home/dev/.local/state/cops/mail')
        folder.mkdir(parents=True)
        path = folder / (case['session'] + '.json')
        path.touch(mode=0o600)
        path.write_text(json.dumps(case['binding']))
    if case.get('setup'):
        subprocess.run(['/bin/bash', '-ec', case['setup']], env=base, check=True, stdout=sys.stderr)
    with socket.socket(socket.AF_UNIX) as server:
        server.bind('/box/socket')
        server.listen()
        print('ready', flush=True)
        for number in count(1):
            connection = server.accept()[0]
            Thread(target=handle, args=(connection, number, base, case['cwd'], mailbox), daemon=True).start()


if __name__ == '__main__':
    main()
