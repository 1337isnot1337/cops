#!/usr/bin/python3 -I
"""Run the identical immutable check in a restricted shell or a fresh hook sandbox."""

import json
import os
from pathlib import Path
import subprocess
import sys
import time


def main():
    if len(sys.argv) != 1:
        return 2
    start = time.monotonic_ns()
    origin = 'manual' if Path(sys.argv[0]).name == 'atomic-check' else 'hook'
    receipts = '/tmp/.run-receipts'
    env = dict(
        HOME='/tmp',
        PATH='/usr/bin:/bin',
        LANG='C.UTF-8',
        PYTHONPATH='/work/src',
        PYTHONDONTWRITEBYTECODE='1',
        PYTEST_DISABLE_PLUGIN_AUTOLOAD='1',
        PYTEST_PLUGINS='_run_observer,cops_pytest_agent',
        CHECK_ORIGIN=origin,
    )
    visible = '/usr/local/lib/agent-check/tests'
    cmd = [
        '/usr/bin/python3',
        '-B',
        '-m',
        'pytest',
        '-q',
        '-c',
        '/dev/null',
        '-p',
        'no:cacheprovider',
        visible + '/test_atomic_if_changed.py',
    ]
    if origin == 'hook':
        # Managed hooks run outside the normal agent shell. Mount the fixed work
        # root so symlinks inside edited code resolve only inside this new namespace.
        bw = [
            '/usr/bin/bwrap',
            '--unshare-all',
            '--die-with-parent',
            '--new-session',
            '--ro-bind',
            '/usr',
            '/usr',
            '--symlink',
            'usr/bin',
            '/bin',
            '--symlink',
            'usr/lib',
            '/lib',
            '--symlink',
            'usr/lib',
            '/lib64',
            '--ro-bind',
            '/work',
            '/work',
            '--tmpfs',
            '/tmp',
            '--bind',
            receipts,
            receipts,
            '--dev',
            '/dev',
            '--proc',
            '/proc',
            '--clearenv',
        ]
        for k, v in env.items():
            bw.extend(['--setenv', k, v])
        cmd = bw + ['--chdir', '/work', '--', *cmd]
    p = subprocess.run(cmd, env=env, cwd='/work', stdin=subprocess.DEVNULL)
    end = time.monotonic_ns()
    Path(receipts, f'check-{os.getpid()}-{end}').write_text(
        json.dumps(
            dict(
                kind='targeted_command',
                origin=origin,
                start=start,
                end=end,
                status=p.returncode,
            )
        )
    )
    return p.returncode


if __name__ == '__main__':
    sys.exit(main())
