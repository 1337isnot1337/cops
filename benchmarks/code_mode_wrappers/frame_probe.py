"""Compare JSON, a raw frame and two output blocks for the same actual shell result.

Supply an installed standalone Codex release directory. The client and a scripted
loopback server run together in a private network namespace with an empty profile.
The optional --recipe argument selects the module containing the static HELPER.
"""

import argparse
import ast
from http.server import ThreadingHTTPServer
import json
import re
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
from threading import Thread

HERE = Path(__file__).resolve().parent
UNIT = 'BEGIN "α🧪"\\\tmarker=9001\n'
CASES = [
    ("empty", 0, None, None),
    ("unicode_nonzero", 1, None, None),
    ("running", 1, None, None),
    ("quoted_default_small", 200, None, 30000),
    ("quoted_default_medium", 1200, None, 30000),
    ("quoted_between", 1300, None, 30000),
    ("quoted_near_upper", 1410, None, 30000),
    ("quoted_default_large", 2400, None, 30000),
    ("small_outer", 90, 64, 30000),
    ("small_outer_header", 12, 8, 30000),
    ("live_large", 2400, None, 30000),
    ("live_tiny_outer", 20, 8, 30000),
    ("inner_cap", 2400, None, 128),
    ("larger_outer", 2400, 60000, 30000),
    ("split_boundary", 1700, 60000, 30000),
]


def json_text(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def shell_args(name, units, inner):
    code = "import sys;sys.stdout.write(" + repr(UNIT) + "*" + str(units) + ")"
    if name == "empty":
        cmd = "true"
    elif name == "running":
        cmd = "printf start; sleep 1; printf finish; exit 9"
    elif name.startswith("live_"):
        cmd = "python3 -c " + shlex.quote(
            code + ';sys.stdout.flush();import time;time.sleep(2);sys.stdout.write("finish");sys.exit(9)'
        )
    elif name == "unicode_nonzero":
        cmd = "python3 -c " + shlex.quote(
            "import sys;sys.stdout.buffer.write(" + repr((UNIT + "\r\n\0\\end").encode()) + ");sys.exit(7)"
        )
    else:
        cmd = "python3 -c " + shlex.quote(code)
    args = {"cmd": cmd}
    if inner is not None:
        args["max_output_tokens"] = inner
    if name == "running" or name.startswith("live_"):
        args["yield_time_ms"] = 50
    return args


def grade(s, raw, original_text, meta_text, meta, output):
    expected = meta_text + "\n" + output if raw else original_text
    prefix = s.find('{"chunk_id"')
    head = {
        "meta_exact": False,
        "roundtrip": False,
        "parseable": False,
        "rendered_bytes": len(s.encode()),
        "expected_bytes": len(expected.encode()),
        "wire_exact": s == expected,
        "header_offset_bytes": len(s[:prefix].encode()) if prefix >= 0 else None,
        "notice_before_header": s[:prefix] if 0 < prefix < 240 else None,
    }
    if s != expected:
        head["truncation_indicators"] = re.findall(
            r"(?:…|\.{3})[^\n]{0,50}?(?:truncated|omitted)[^\n]{0,32}?(?:…|\.{3})", s, flags=re.I
        )[:2]
        head["first_line_diagnostic"] = s.split("\n", 1)[0][:104] if not s.startswith("{") else None
        head["complete_metadata_somewhere"] = meta_text in s if raw else None
    try:
        if raw:
            top, sep, body = s.partition("\n")
            if not sep:
                return head
            m = json.loads(top)
        else:
            obj = json.loads(s)
            body = obj.pop("output")
            m = obj
    except (ValueError, KeyError, AttributeError):
        return head
    head.update(
        parseable=True,
        meta_exact=m == meta,
        roundtrip=m == meta and body == output,
        body_bytes=len(body.encode()),
    )
    return head


def suite():
    import probe

    template = Path("/trusted/helper").read_text()
    rows = []
    for name, units, outer, inner in CASES:
        args = shell_args(name, units, inner)
        pragma = "" if outer is None else "// @exec: " + json_text({"max_output_tokens": outer}) + "\n"
        # Inject a transparent recording proxy around the real tool. Bytes of the stored recipe are unchanged.
        staged = (
            pragma
            + 'const exec_command=async a=>{const r=await tools.exec_command(a);store("v",r);return r};'
            + 'const build=tools=>eval(load("x"));await build({exec_command})('
            + json_text(args)
            + ")"
        )
        dump = """const r=load("v"),{output,...meta}=r;const saved=await tools.exec_command({cmd:"cat > wire-reference <<'CODE_MODE_REF'\\n"+JSON.stringify(meta)+"\\n"+JSON.stringify(r)+"\\nCODE_MODE_REF"});
if(saved.exit_code!==0)throw Error("reference write failed");
if(r.session_id){const end=await tools.write_stdin({session_id:r.session_id,chars:"",yield_time_ms:4000});text([end.exit_code,end.output])}
else text("saved");"""
        probe.JS.update(
            setup='store("x",' + json_text(template) + ');text("ready")',
            raw=staged,
            ordinary=pragma + 'text(load("v"))',
            split=pragma + 'const {output,...m}=load("v");text(m);text(output)',
            meta='const {output,...m}=load("v");text(m)',
            save=dump,
            direct='await eval(load("x"))({cmd:"printf direct; exit 3"})',
        )
        schedule = (
            ["setup", "raw", "ordinary", "split", "meta", "save"]
            + (["direct"] if name == "empty" else [])
            + ["done"]
        )
        with ThreadingHTTPServer(("127.0.0.1", 0), probe.Provider) as server:
            server.client, server.schedule, server.requests = "codex", schedule, []
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                command, env = probe.client_args("codex", f"http://127.0.0.1:{server.server_port}", False)
                subprocess.run(command, env=env, cwd="/work", timeout=35, check=True, capture_output=True)
            finally:
                server.shutdown()
                thread.join()
        if len(server.requests) != len(schedule):
            raise ValueError("unexpected model step count")

        def content(action):
            i = schedule.index(action) + 1
            (item,) = [
                x
                for x in server.requests[i]["input"]
                if x.get("call_id") == f"call_{i}" and x.get("type") == "custom_tool_call_output"
            ]
            return item["output"]

        def blocks(action):
            parts = [p.get("text", "") for p in content(action)]
            if not parts[0].startswith("Script completed"):
                raise ValueError("tool did not complete: " + parts[0][:80])
            return parts

        def block(action):
            return "\n".join(blocks(action)[1:])

        meta_text, original_text = Path("/work/wire-reference").read_text().rstrip("\n").split("\n", 1)
        ref = json.loads(original_text)
        output = ref["output"]
        meta = {k: v for k, v in ref.items() if k != "output"}

        if name == "empty":
            direct, _, body = block("direct").partition("\n")
            if json.loads(direct).get("exit_code") != 3 or body != "direct":
                raise ValueError("uninstrumented normal invocation did not reach the model")
        if (name == "running" or name.startswith("live_")) and json.loads(block("save")) != [9, "finish"]:
            raise ValueError("live handle could not recover its terminal exit and output")
        row = dict(
            case=name,
            shell_cap=inner,
            outer_cap=outer,
            status="live" if ref.get("session_id") else ref["exit_code"],
            shell_output_bytes=len(output.encode()),
            ordinary=grade(block("ordinary"), False, original_text, meta_text, meta, output),
            raw=grade(block("raw"), True, original_text, meta_text, meta, output),
        )
        pieces = blocks("split")[1:]
        try:
            split_meta = json.loads(pieces[0]) if pieces else None
        except ValueError:
            split_meta = None
        if json.loads(block("meta")) != meta:
            raise ValueError("standalone metadata lookup did not survive the default cap")
        row["separate_followup_metadata_exact"] = True
        row["split"] = dict(
            meta_exact=split_meta == meta,
            empty_body_omitted=not output and len(pieces) == 1 and split_meta == meta,
            roundtrip=len(pieces) == 2 and split_meta == meta and pieces[1] == output,
            body_exact=len(pieces) == 2 and pieces[1] == output,
            payload_bytes=[len(x.encode()) for x in pieces],
            diagnostics=[
                x.split("\n", 1)[0][:90]
                for x in pieces
                if x.startswith(("Warning:", "Total output lines:", "Output exceeded"))
            ],
        )
        for mode, action in [("ordinary", "ordinary"), ("raw", "raw"), ("split", "split")]:
            parts = blocks(action)
            key = "session_id" if ref.get("session_id") else "exit_code"
            row[mode].update(
                blocks_including_header=len(parts),
                header=parts[0],
                status_field_visible=any((json_text(key) + ":" + str(ref[key])) in s for s in parts[1:]),
                entire_metadata_visible=(
                    any(meta_text in s for s in parts[1:]) if mode != "ordinary" else None
                ),
                raw_blocks=content(action),
            )
        row["shell_original_token_count"] = ref.get("original_token_count")
        if name.startswith("quoted_") or name in (
            "small_outer",
            "small_outer_header",
            "larger_outer",
            "inner_cap",
            "split_boundary",
        ):
            row["shell_retained_original_output"] = output == UNIT * units
        rows.append(row)
    print(json.dumps(rows))


def capture(release, recipe):
    tree = ast.parse(recipe.read_text())
    (helper,) = [
        ast.literal_eval(a.value)
        for a in tree.body
        if isinstance(a, ast.Assign) and any(isinstance(k, ast.Name) and k.id == "HELPER" for k in a.targets)
    ]
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        for name in ("home/.codex", "work", "trusted"):
            (root / name).mkdir(parents=True)
        for name, src in [
            ("probe.py", HERE.parent / "dispatcher_cost/probe.py"),
            ("envelopes.py", HERE.parents[1] / "tests/test_edit_feedback_clients.py"),
            ("frame_probe.py", Path(__file__)),
        ]:
            shutil.copyfile(src, root / "trusted" / name)
        (root / "trusted/helper").write_text(helper)
        cmd = [
            "bwrap",
            "--unshare-all",
            "--die-with-parent",
            "--new-session",
            "--clearenv",
            "--ro-bind",
            "/usr",
            "/usr",
            "--symlink",
            "usr/bin",
            "/bin",
            "--symlink",
            "usr/lib",
            "/lib",
            "--symlink",
            "usr/lib",
            "/lib64",
            "--dev",
            "/dev",
            "--proc",
            "/proc",
            "--tmpfs",
            "/tmp",
            "--dir",
            "/etc/codex",
            "--ro-bind",
            str(release.resolve(strict=True)),
            "/client",
            "--ro-bind",
            str(root / "trusted"),
            "/trusted",
            "--bind",
            str(root / "home"),
            "/home/mock",
            "--bind",
            str(root / "work"),
            "/work",
            "--setenv",
            "HOME",
            "/home/mock",
            "--setenv",
            "CODEX_HOME",
            "/home/mock/.codex",
            "--setenv",
            "PATH",
            "/trusted:/usr/bin:/bin",
            "--setenv",
            "SHELL",
            "/bin/bash",
            "--setenv",
            "LANG",
            "C.UTF-8",
            "--chdir",
            "/work",
            "--",
            "/usr/bin/python3",
            "/trusted/frame_probe.py",
            "--inside",
        ]
        rows = json.loads(subprocess.check_output(cmd, timeout=180))
        import tiktoken

        for row in rows:
            for mode in ("ordinary", "raw", "split"):
                details = row[mode]
                blocks = details.pop("raw_blocks")
                compact = json_text(blocks)
                details["serialized_blocks_bytes"] = len(compact.encode())
                details["block_types"] = [block["type"] for block in blocks]
                details["tokens"] = {}
                for name in ("o200k_base", "cl100k_base"):
                    enc = tiktoken.get_encoding(name).encode_ordinary
                    counts = [len(enc(block["text"])) for block in blocks]
                    details["tokens"][name] = dict(
                        decoded_blocks=counts,
                        content_text=sum(counts[1:]),
                        compact_json_field=len(enc(compact)),
                    )
        return rows


if __name__ == "__main__":
    if sys.argv[1:] == ["--inside"]:
        suite()
    else:
        p = argparse.ArgumentParser(description=__doc__)
        p.add_argument("release", type=Path)
        p.add_argument("--recipe", type=Path, default=HERE.parents[1] / "cops_frame.py")
        a = p.parse_args()
        print(json.dumps(capture(a.release, a.recipe), indent=2))
