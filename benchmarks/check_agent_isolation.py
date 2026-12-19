"""Exercise the actual paired launcher with a local Responses stub and an empty profile."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import tempfile
from threading import Thread
from unittest.mock import patch

from agent_adapter import launch, parse

MODEL = "gpt-6.2-sol"
CANARY = "COPS_TRIAL_HOST_INSTRUCTIONS_5A291D"
ALIASES = ("cops", "c", "8", "25", "124", "170", "502", "678")
LOOKUP = "for name in " + " ".join(ALIASES) + '; do command -v "$name" || :; done'
PROMPT = "Return the value from the fixture."


class Provider(BaseHTTPRequestHandler):
    def do_POST(self):
        request = self.rfile.read(int(self.headers["Content-Length"]))
        self.server.requests.append(request)
        n = len(self.server.requests)
        if n == 1:
            # The first lookup uses the default tool shell; the second opens a login shell.
            command = LOOKUP + "; /bin/bash -lc " + shlex.quote(LOOKUP) + "; if command -v 124 >/dev/null; then 124 datum; fi; cat datum"
            payload = json.loads(request)
            if any(x.get("type") == "additional_tools" for x in payload.get("input", [])):
                item = dict(type="custom_tool_call", id="ct_1", call_id="call_1", namespace="functions", name="exec",
                            input="text(await tools.exec_command(" + json.dumps({"cmd": command}) + "))")
            else:
                item = dict(type="function_call", id="fc_1", call_id="call_1", name="exec_command",
                            arguments=json.dumps({"cmd": command}))
        else:
            item = dict(type="message", id="msg_2", role="assistant", status="completed",
                        content=[dict(type="output_text", text="fixture-ok", annotations=[])])
        usage = dict(input_tokens=123 * n, input_tokens_details={"cached_tokens": 23 * n},
                     output_tokens=13 * n, output_tokens_details={"reasoning_tokens": 3 * n},
                     total_tokens=136 * n)
        response = dict(id=f"resp_{n}", object="response", created_at=1700000000,
                        status="completed", model=MODEL, output=[item], usage=usage)
        events = [
            dict(type="response.created", response=dict(response, status="in_progress", output=[], usage=None)),
            dict(type="response.output_item.added", output_index=0, item=item),
            dict(type="response.output_item.done", output_index=0, item=item),
            dict(type="response.completed", response=response),
        ]
        body = "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *unused):
        pass


def check_arm(arm, root, server, read_only=False, *, profile_rule=None):
    name = arm if profile_rule is None else arm + "-profile"
    work = root / name
    work.mkdir()
    private = root / f"{name}-private"
    private.mkdir()
    (work / "datum").write_text("fixture-ok\n")
    context = None
    if profile_rule is not None:
        overlay, receipts = private / "overlay", private / "pytest-results"
        overlay.mkdir()
        receipts.mkdir()
        context = dict(kind="maintenance", overlay=overlay, receipts=receipts, profile_rule=profile_rule)
    args, env = launch(arm, work, private, PROMPT, MODEL, "low", context=context, read_only=read_only)
    options = ['model_provider="fixture"', 'model_providers.fixture.name="Local fixture"',
               f'model_providers.fixture.base_url="http://127.0.0.1:{server.server_port}/v1"',
               'model_providers.fixture.wire_api="responses"', 'model_providers.fixture.requires_openai_auth=false',
               'model_providers.fixture.supports_websockets=false', 'model_providers.fixture.stream_max_retries=0']
    catalog = root / "profile/catalog.json"
    if catalog.exists():
        options.append("model_catalog_json=" + json.dumps(str(catalog)))
    boundary = len(args) - 2
    if args[boundary:] != ["--", PROMPT]:
        raise RuntimeError("unexpected launcher prompt boundary")
    args[boundary:boundary] = [word for setting in options for word in ("-c", setting)]
    server.requests = []
    proc = subprocess.run(args, env=env, stdin=subprocess.DEVNULL, text=True, capture_output=True, timeout=25)
    if proc.returncode:
        raise RuntimeError(f"{arm} launcher failed: {proc.stderr[-1500:]} {proc.stdout[-1000:]}")
    if len(server.requests) != 2:
        raise RuntimeError(f"{arm} expected two provider requests, got {len(server.requests)}")
    if PROMPT.encode() not in server.requests[0] or CANARY.encode() in server.requests[0]:
        raise RuntimeError(f"{arm} prompt isolation failed")
    trace = private / "stdout.jsonl"
    trace.write_text(proc.stdout)
    events = [json.loads(line) for line in proc.stdout.splitlines()]
    commands = [e["item"] for e in events if e["type"] == "item.completed" and e["item"]["type"] == "command_execution"]
    expected = []
    if arm == "treatment":
        expected = [f"/usr/local/bench-bin/{a}" for a in ALIASES] * 2 + ["11"]
    expected.append("fixture-ok")
    if len(commands) != 1 or commands[0]["exit_code"] != 0 or commands[0]["aggregated_output"].splitlines() != expected:
        raise RuntimeError(f"{arm} command resolution failed: {commands}")
    usages = [e["usage"] for e in events if e["type"] == "turn.completed"]
    token_fields = ("input_tokens", "cached_input_tokens", "output_tokens")
    if len(usages) != 1 or [usages[0].get(k) for k in token_fields] != [369, 69, 39]:
        raise RuntimeError(f"{arm} usage accounting changed: {usages}")
    measured = parse(private, trace)
    if [measured[k] for k in token_fields] != [369, 69, 39] or measured["command_count"] != 1:
        raise RuntimeError(f"{arm} measured usage or command count differs from fixture")
    if measured["cops_commands"] != int(arm == "treatment"):
        raise RuntimeError(f"{arm} dispatch count differs from fixture")
    print(f"{arm} passed prompt isolation, command resolution and token accounting")
    payload = json.loads(server.requests[0])
    schemas = list(payload.get("tools", []))
    for item in payload.get("input", []):
        if item.get("type") == "additional_tools":
            schemas.extend(item["tools"])
    if not schemas:
        raise RuntimeError("fixture provider received no tool schemas")
    # Item IDs are fresh on every launch. Compare the text the model actually receives.
    messages = [(item.get("role"), item.get("content")) for item in payload.get("input", [])
                if item.get("type") == "message"]
    # Each Codex invocation creates a new six-character suffix for its
    # arg0 shim. Preserve the rest of that path and every permission entry.
    text = re.sub(r"(/tmp/arg0-linux/codex-arg0)[A-Za-z0-9]{6}(?=</path>)",
                  r"\1XXXXXX", json.dumps(messages, sort_keys=True))
    return schemas, text if messages else ""


def main(read_only=False, *, profile=False):
    binary = os.environ.get("COPS_BENCH_CODEX") or shutil.which("codex")
    if not binary:
        raise SystemExit("standalone Codex CLI required")
    with tempfile.TemporaryDirectory() as tmp, HTTPServer(("127.0.0.1", 0), Provider) as server:
        root = Path(tmp)
        account = root / "profile"
        account.mkdir()
        # A matching CLI model catalogue enables the same tool schema as the live model.
        # Copy just that model's metadata into the synthetic profile.
        host_profile = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
        cache = host_profile / "models_cache.json"
        models = json.loads(cache.read_text())["models"] if cache.is_file() else []
        selected = [model for model in models if model["slug"] == MODEL]
        if selected:
            (account / "catalog.json").write_text(json.dumps({"models": selected}))
        print(f"{MODEL} metadata:", "cached catalogue" if selected else "CLI fallback")
        for directory in (root, account):
            (directory / "AGENTS.md").write_text(CANARY)
        host_bin = root / "bin"
        host_bin.mkdir()
        for alias in ALIASES:
            (host_bin / alias).symlink_to("/usr/bin/true")
        shell_profile = root / ".bash_profile"
        shell_profile.write_text("export PATH=" + shlex.quote(str(host_bin)) + ':$PATH\n')
        poison = dict(HOME=str(root), CODEX_HOME=str(account), COPS_BENCH_CODEX=str(Path(binary).resolve()),
                      PATH=f"{host_bin}:{os.defpath}", BASH_ENV=str(shell_profile))
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with patch.dict(os.environ, poison):
                control, before = check_arm("control", root, server, read_only)
                treatment, after = check_arm("treatment", root, server, read_only)
                if control != treatment:
                    raise RuntimeError("tool schemas differ between ordinary arms")
                if not before or before != after:
                    raise RuntimeError("initial prompt messages differ between ordinary arms")
                print("Matching tool schemas:", ", ".join(tool.get("name", tool["type"]) for tool in control))
                if profile:
                    from maintenance.run import profile_rule
                    rule = profile_rule()
                    control, before = check_arm("control", root, server, read_only, profile_rule=rule)
                    treatment, after = check_arm("treatment", root, server, read_only, profile_rule=rule)
                    # Codex can group the instructions and environment together in one user message.
                    def parts(messages):
                        return [(role, part) for role, content in json.loads(messages) for part in content]

                    needle = rule.strip()
                    additions = [item for item in parts(after) if needle in item[1].get("text", "")]
                    if (control != treatment or len(additions) != 1
                            or additions[0][1]["text"].count(needle) != 1
                            or [item for item in parts(after) if item not in additions] != parts(before)):
                        raise RuntimeError("profile rule isolation failed")
                    if (account / "AGENTS.md").read_text() != CANARY:
                        raise RuntimeError("host instructions changed")
                    print("Profile rule appeared once in treatment only")
        finally:
            server.shutdown()
            thread.join()


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", action="store_true", help="also check the maintenance user rule")
    args = parser.parse_args()
    if args.profile:
        from maintenance.run import PLAN
        MODEL = PLAN['model']
    main(profile=args.profile)
