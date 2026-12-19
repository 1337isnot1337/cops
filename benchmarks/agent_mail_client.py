"""Transport a benchmark-only mail invocation over the fixture's private FIFOs."""
import json
import os
from pathlib import Path
import signal
import sys
import time
from uuid import uuid4


MAIL = "inbox read reply send ack reserve release agents next".split()
IDS = {str(n) for n in range(170, 179)} | {str(n) for n in range(670, 679)}


def main(alias, args):
    original = [alias, *args]
    numeric = alias
    if alias in {"c", "cops"}:
        as_json = args[:1] == ["--json"]
        if as_json:
            args = args[1:]
        if args[:1] == ["mail"] and len(args) >= 2 and args[1] in MAIL:
            numeric, args = str(170 + MAIL.index(args[1])), args[2:]
        elif args and args[0] in IDS:
            numeric, args = args[0], args[1:]
        if as_json and numeric in IDS:
            numeric = str(int(numeric) % 500 + 500)
    if numeric not in IDS or "--help" in args or "-h" in args:
        os.execv("/usr/local/cops-bin/" + alias, original)

    tag = uuid4().hex
    envelope = json.dumps({"id": tag, "command": numeric, "args": args}).encode() + b"\n"
    if len(envelope) > 4096:
        sys.exit("fixture mail request exceeds 4096 bytes")
    broker = Path("/usr/local/fixture-mail")
    signal.alarm(15)
    # One <= PIPE_BUF write per request. A canceled or concurrent caller cannot
    # consume another command's reply or leave the broker waiting for a reader.
    with (broker / "request").open("wb", buffering=0) as request:
        request.write(envelope)
    reply = broker / tag
    while not reply.exists():
        time.sleep(0.002)
    with reply.open("rb") as f:
        frame = f.read(65537)
    if len(frame) > 65536:
        sys.exit("invalid fixture mail response")
    response = json.loads(frame)
    sys.stdout.write(response["stdout"])
    sys.stderr.write(response["stderr"])
    return response["returncode"]


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2:]))
