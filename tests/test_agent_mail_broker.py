"""Check boundaries of the benchmark-only mail broker without Codex or accounts."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from benchmarks import agent_mail_broker as broker


class MailBrokerTests(unittest.TestCase):
    def test_rejects_host_options_and_non_mail_ids(self):
        with patch.object(subprocess, "run") as run:
            for command, args in [("170", ["--save=/tmp/unwanted"]), ("170", ["--host", "remote"]),
                                  ("124", ["/"]), ("170", "not an argv list")]:
                with self.subTest(command=command, args=args), self.assertRaises(ValueError):
                    broker.dispatch([], {}, {"command": command, "args": args})
            run.assert_not_called()

    def test_rejects_alternative_endpoint(self):
        for url in ("http://127.0.0.1:8/mcp?other=1", "http://localhost:8/mcp", "https://example.org:8/mcp"):
            with self.subTest(url=url), patch.dict(os.environ, {"COPS_MAIL_URL": url}), self.assertRaises(ValueError):
                broker.serve(Path("/unused"), Path("/unused/cops"))

    def test_concurrent_requests_keep_own_capped_responses(self):
        # A caller can disappear after writing, even when its response is larger
        # than a pipe buffer. The next two callers must still get their own replies.
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            fifo = directory / "request"
            os.mkfifo(fifo)
            script = """
from benchmarks import agent_mail_broker as b
from pathlib import Path
import sys
b.native_command = lambda engine: []
b.dispatch = lambda cmd, env, req: b.error(req["args"][0] * (70000 if req["command"] == "171" else 1))
b.serve(Path(sys.argv[1]), Path("mock"))
"""
            env = {"COPS_MAIL_URL": "http://127.0.0.1:9/mcp", "COPS_MAIL_AGENT": "Test", "COPS_MAIL_PROJECT": "/test"}
            proc = subprocess.Popen([sys.executable, "-c", script, tmp], env=env,
                                    cwd=Path(__file__).resolve().parents[1], stdin=subprocess.DEVNULL)
            try:
                # The write descriptor also holds a read side until the worker opens the FIFO.
                with os.fdopen(os.open(fifo, os.O_RDWR), "wb", buffering=0) as out:
                    for index, operation in enumerate(("171", "170", "170")):
                        request = {"id": f"{index:032x}", "command": operation, "args": [str(index)]}
                        out.write(json.dumps(request).encode() + b"\n")
                    deadline = time.monotonic() + 30
                    while not (directory / f"{2:032x}").exists() and time.monotonic() < deadline:
                        time.sleep(0.01)
                    replies = [(directory / f"{i:032x}").read_bytes() for i in range(3)]
                self.assertTrue(all(len(row) <= 65536 for row in replies))
                self.assertIn("exceeded", json.loads(replies[0])["stderr"])
                self.assertEqual([json.loads(row)["stderr"] for row in replies[1:]], ["fixture mail: 1\n", "fixture mail: 2\n"])
            finally:
                proc.terminate()
                proc.wait(timeout=5)
