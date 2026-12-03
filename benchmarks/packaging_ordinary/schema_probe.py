"""Verify the first real Codex request and pytest invocation through an isolated loopback mock."""
import argparse
import hashlib
from http.server import HTTPServer
import json
import os
import re
from pathlib import Path
import shutil
from threading import Thread
from unittest.mock import patch

from preflight import SPEC
import tiktoken
from edit_feedback_smoke import Model
from warm_session import session
from wheel_ordinary import installed_context


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--prepared", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    opts = p.parse_args()
    out = opts.out.resolve()
    out.mkdir(mode=0o700)
    profile = out / "empty"
    profile.mkdir()
    initial, activations = {}, {}
    with patch.dict(os.environ, {"CODEX_HOME": str(profile)}):
        for arm in ("shell","cops"):
            private = out / arm
            private.mkdir()
            work = private / "work"
            shutil.copytree(opts.prepared.resolve() / "pristine", work, symlinks=True)
            ctx = installed_context(private, opts.prepared.resolve() / "runtime" / arm, True)
            ctx["durable_events"] = True
            with HTTPServer(("127.0.0.1", 0), Model) as server:
                server.stage = 1
                server.requests = []
                server.probe_command = "python -m pytest tests/test_markers.py::TestNode"
                values = ['model_provider="fixture"', 'model_providers.fixture.name="Fixture"',
                          f'model_providers.fixture.base_url="http://127.0.0.1:{server.server_port}/v1"',
                          'model_providers.fixture.wire_api="responses"', 'model_providers.fixture.requires_openai_auth=false',
                          'model_providers.fixture.supports_websockets=false', 'model_providers.fixture.stream_max_retries=0']
                thread = Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    with session("control", work, private, "gpt-6.2-sol", "low",
                                 [x for v in values for x in ("-c",v)], context=ctx) as (agent,_):
                        result,_ = agent.turn((SPEC / "1.txt").read_text().strip(), 40)
                    if result["status"] != "completed" or len(server.requests) != 2:
                        raise ValueError("local model did not complete actual shell tool path")
                finally:
                    server.shutdown()
                    thread.join()
                items = [{k:v for k,v in item.items() if k != "id"} for item in server.requests[0]["input"]]
                tools = next(item["tools"] for item in items if item["type"] == "additional_tools")
                initial[arm] = {"tool_schema": tools, "initial_input": items}
                receipt, = (json.loads(f.read_text()) for f in ctx["receipts"].iterdir())
                if receipt["status"] or receipt["compact"] != (arm == "cops"):
                    raise ValueError("actual agent shell pytest activation mismatch")
                activations[arm] = {k:receipt[k] for k in ("total","failed","compact","status","selection_sha256")}
    enc = tiktoken.get_encoding("o200k_base").encode_ordinary
    nonce = re.compile(r"(?<=/tmp/arg0-linux/codex-arg0)[A-Za-z0-9]{6}(?=</path>)")
    raw, canonical, substitutions = {}, {}, {}
    for arm in ("shell", "cops"):
        raw[arm] = json.dumps(initial[arm]["initial_input"], ensure_ascii=False, sort_keys=True)
        canonical[arm], substitutions[arm] = nonce.subn("{client_nonce}", raw[arm])
    if (initial["shell"]["tool_schema"] != initial["cops"]["tool_schema"] or
        canonical["shell"] != canonical["cops"] or
        substitutions["shell"] != substitutions["cops"] or substitutions["shell"] not in (0,1)):
        for arm in ("shell", "cops"):
            (out / arm / "initial-mismatch.json").write_text(json.dumps(initial[arm], indent=2))
        raise ValueError("initial request differs beyond the one client-created arg0 nonce")
    tool_hash = hashlib.sha256(json.dumps(initial["shell"]["tool_schema"], sort_keys=True).encode()).hexdigest()
    body_hash = hashlib.sha256(canonical["shell"].encode()).hexdigest()
    receipt = {"identical_tools_sha256": tool_hash, "normalized_input_sha256": body_hash,
               "raw_inputs_identical": raw["shell"] == raw["cops"], "arg0_nonces_per_arm": substitutions,
               "raw_initial_json_o200k_difference_cops_minus_shell": len(enc(raw["cops"])) - len(enc(raw["shell"])),
               "pytest": activations}
    (out / "summary.json").write_text(json.dumps(receipt, indent=2)+"\n")


if __name__ == "__main__":
    main()
