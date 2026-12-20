"""Run repeated portable commands in process. Use subprocess.run for pipes and startup checks."""
from contextlib import chdir, nullcontext, redirect_stderr, redirect_stdout
import io
import os
from subprocess import CompletedProcess
import sys
from unittest.mock import patch

import cops


def run_cli(root, *args, data=b'', env=None, program=cops):
    argv = [program.__file__, *map(str, args)]
    environment = patch.dict(os.environ, env, clear=True) if env is not None else nullcontext()
    with (chdir(root), environment, patch.object(sys, 'argv', argv),
          io.TextIOWrapper(io.BytesIO(data), encoding='utf-8') as source,
          io.TextIOWrapper(io.BytesIO(), encoding='utf-8', newline='\n') as out,
          io.TextIOWrapper(io.BytesIO(), encoding='utf-8', newline='\n') as err,
          patch.object(sys, 'stdin', source), redirect_stdout(out), redirect_stderr(err)):
        try:
            code = program.main()
        except SystemExit as exc:
            code = exc.code
        out.flush()
        err.flush()
        return CompletedProcess(argv, code, out.buffer.getvalue(), err.buffer.getvalue())
