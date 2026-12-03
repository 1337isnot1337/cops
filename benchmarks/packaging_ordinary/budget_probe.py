"""Drive the real app-server through a loopback model to an observed one-response limit."""
import argparse
from contextlib import contextmanager
from http.server import HTTPServer
import json
import os
from pathlib import Path
from threading import Thread
from unittest.mock import patch

from harness import run_arm
from edit_feedback_smoke import Model
from warm_session import session


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for arg in ("prepared", "manifest", "out"):
        p.add_argument("--" + arg, type=Path, required=True)
    opts = p.parse_args()
    reg = json.loads(opts.manifest.read_text())
    reg["max_observed_responses"] = 1
    opts.out.mkdir(mode=0o700)
    blank = opts.out / "empty"
    blank.mkdir()
    private = opts.out / "1-shell"
    with HTTPServer(("127.0.0.1",0), Model) as server:
        server.stage, server.probe_command, server.requests = 1, "true", []
        settings = ['model_provider="fixture"', 'model_providers.fixture.name="Fixture"',
                    f'model_providers.fixture.base_url="http://127.0.0.1:{server.server_port}/v1"',
                    'model_providers.fixture.wire_api="responses"', 'model_providers.fixture.requires_openai_auth=false',
                    'model_providers.fixture.supports_websockets=false', 'model_providers.fixture.stream_max_retries=0']
        @contextmanager
        def local(*args, context):
            with session(*args, [x for v in settings for x in ("-c",v)], context=context) as active:
                yield active
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with patch.dict(os.environ, {"CODEX_HOME": str(blank.resolve())}):
                row = run_arm(opts.prepared, private, "1-shell", reg, local)
        finally:
            server.shutdown()
            thread.join()
        meter = json.loads((private / "budget.json").read_text())
        events = [json.loads(l) for l in (private / "events.jsonl").read_text().splitlines()]
        updates = [e for e in events if e.get("method") == "thread/tokenUsage/updated"]
        if (row["status"] != "budget_stopped" or not updates or meter["distinct_usage_updates"] != 1
                or not row["thread_id"] == meter["thread_id"] == json.loads((private / "progress.json").read_text())["thread_id"]):
            raise ValueError("receipt or durable stop failed")
        (opts.out / "summary.json").write_text(json.dumps(dict(status=row["status"], mock_requests=len(server.requests),
            fsynced_usage_updates=len(updates), observed_tokens=meter["observed_input_plus_output"],
            stages_completed=len(row["turns"]), matching_thread_ids=True, replacement_attempts=0), indent=2)+"\n")


if __name__ == "__main__":
    main()
