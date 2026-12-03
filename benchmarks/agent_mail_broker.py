"""Serve only the synthetic mailbox using the pinned native client and bounded FIFOs."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from threading import Thread
from urllib.parse import urlsplit


MAX_REQUEST = 4096
MAX_RESPONSE = 65536
MAIL_IDS = {str(n + offset) for n in range(170, 179) for offset in (0, 500)}
MAIL_OPTIONS = {"--reason", "--ttl", "--key", "--thread", "--topic", "--json", "--"}


def native_command(engine):
    """Expose only the executable, its transport, and the system shared libraries."""
    args = ["/usr/bin/bwrap", "--die-with-parent", "--unshare-pid", "--unshare-ipc", "--unshare-uts",
            "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--chdir", "/tmp",
            "--ro-bind", "/usr/lib", "/usr/lib"]
    for name in ("lib", "lib64"):
        lib = Path("/") / name
        if lib.is_symlink():
            args.extend(["--symlink", os.readlink(lib), str(lib)])
        elif lib.is_dir():
            args.extend(["--ro-bind", str(lib), str(lib)])
    target = "/opt/cops/build/cops"
    return [*args, "--ro-bind", str(engine), target,
            "--ro-bind", str(engine.with_name("mail_transport.so")), "/opt/cops/build/mail_transport.so",
            "--", target]


def dispatch(command, env, request):
    operation, args = request["command"], request["args"]
    if operation not in MAIL_IDS or not isinstance(args, list) or not all(isinstance(arg, str) for arg in args):
        raise ValueError("invalid mail operation")
    if any(arg.startswith("-") and arg.partition("=")[0] not in MAIL_OPTIONS for arg in args):
        raise ValueError("unsupported fixture mail option")
    result = subprocess.run([*command, operation, *args], env=env, timeout=8, stdin=subprocess.DEVNULL,
                            capture_output=True, text=True, errors="replace")
    return dict(stdout=result.stdout, stderr=result.stderr, returncode=result.returncode)


def error(message):
    return dict(stdout="", stderr=f"fixture mail: {message}\n", returncode=2)


def serve(ipc, engine):
    url = urlsplit(os.environ["COPS_MAIL_URL"])
    if not url.port or url.geturl() != f"http://127.0.0.1:{url.port}/mcp":
        raise ValueError("local fixture URL required")
    env = {k: os.environ[k] for k in ("COPS_MAIL_URL", "COPS_MAIL_PROJECT", "COPS_MAIL_AGENT")}
    env.update(HOME="/tmp", PATH="/usr/bin:/bin", LANG="C.UTF-8")
    command = native_command(engine)
    # Keeping the read end open prevents simultaneous atomic writes from being
    # lost between readers. The process exits with the Codex run.
    descriptor = os.open(ipc / "request", os.O_RDWR)
    with os.fdopen(descriptor, "rb") as fifo:
        while True:
            line = fifo.readline(MAX_REQUEST + 1)
            if len(line) > MAX_REQUEST or not line.endswith(b"\n"):
                while not line.endswith(b"\n"):
                    line = fifo.readline(MAX_REQUEST + 1)
                continue
            try:
                request = json.loads(line)
            except ValueError:
                continue
            tag = request.get("id") if isinstance(request, dict) else None
            if not isinstance(tag, str) or not re.fullmatch("[a-f0-9]{32}", tag):
                continue
            if (ipc / tag).exists():
                continue
            try:
                response = dispatch(command, env, request)
            except (ValueError, TypeError, KeyError, OSError, subprocess.TimeoutExpired) as exc:
                response = error(str(exc))
            encoded = json.dumps(response).encode()
            if len(encoded) > MAX_RESPONSE:
                encoded = json.dumps(error("response exceeded 65536 bytes")).encode()
            tmp = ipc / ".pending"
            tmp.write_bytes(encoded)
            tmp.replace(ipc / tag)



if __name__ == "__main__":
    # The harness places this process and Codex in one timeout/cleanup group.
    directory, binary, *argv = sys.argv[1:]
    worker = Thread(target=serve, args=(Path(directory), Path(binary)), daemon=True)
    worker.start()
    sys.exit(subprocess.call(argv, stdin=subprocess.DEVNULL))
