"""Run an authenticated Linux Codex CLI against a synthetic benchmark tree."""
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
from urllib.parse import urlsplit


def _mail_settings(context):
    if not context:
        return {}, None
    server = context["mcp_servers"]
    if set(server) != {"agent_mail_fixture"} or set(server["agent_mail_fixture"]) != {"url"}:
        raise ValueError("only the synthetic mail MCP is supported")
    endpoint = server["agent_mail_fixture"]["url"]
    url = urlsplit(endpoint)
    if (url.scheme != "http" or url.hostname != "127.0.0.1" or not url.port or
            url.username is not None or url.password is not None or url.path != "/mcp" or
            url.query or url.fragment):
        raise ValueError("mail MCP must be a loopback fixture endpoint")
    mail = context["env"]
    if set(mail) != {"COPS_MAIL_URL", "COPS_MAIL_PROJECT", "COPS_MAIL_AGENT"} or mail["COPS_MAIL_URL"] != endpoint:
        raise ValueError("unexpected mail environment")
    sock = Path(context["mail_proxy_socket"]).resolve(strict=True)
    if not sock.is_socket():
        raise ValueError("mail proxy must be a Unix socket")
    return mail, sock


def _namespace(arm, directory, private_directory, context=None):
    if arm not in {"control", "treatment"}:
        raise ValueError("arm must be control or treatment")
    account = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")).resolve(strict=True)
    binary = Path(os.environ.get("COPS_BENCH_CODEX") or shutil.which("codex") or "").resolve(strict=True)
    package = binary.parent.parent
    if not (package / "bin/codex-exec-server").is_file():
        raise RuntimeError("COPS_BENCH_CODEX must point to the standalone Linux Codex executable")
    work = Path(directory).resolve(strict=True)
    args = ["/usr/bin/bwrap", "--unshare-pid", "--unshare-ipc", "--unshare-uts",
            "--die-with-parent", "--ro-bind", "/usr", "/usr", "--tmpfs", "/usr/local",
            "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp",
            "--dir", "/bench-home", "--dir", "/runner-state", "--ro-bind", str(package), "/opt/codex",
            "--bind", str(account), str(account), "--bind", str(work), "/work"]
    for name in ("bin", "sbin", "lib", "lib64"):
        src = Path("/") / name
        if src.is_symlink():
            args.extend(["--symlink", os.readlink(src), str(src)])
        elif src.is_dir():
            args.extend(["--ro-bind", str(src), str(src)])
    for name in ("resolv.conf", "hosts", "nsswitch.conf", "ld.so.cache"):
        src = Path("/etc") / name
        if src.is_file():
            args.extend(["--ro-bind", str(src.resolve()), str(src)])
    cert = Path("/etc/ssl/certs/ca-certificates.crt")
    if cert.is_file():
        args.extend(["--ro-bind", str(cert.resolve()), str(cert)])
    # The credential store remains at its original location and can refresh normally.
    # The account's global AGENTS.md is loaded even with project_doc_max_bytes=0.
    empty = Path(private_directory).resolve(strict=True) / "empty-config"
    empty.write_bytes(b"")
    for name in ("AGENTS.md", "AGENTS.override.md", "config.toml"):
        src = account / name
        if src.is_file():
            args.extend(["--ro-bind", str(empty), str(src)])
    for name in ("skills", "plugins", "memories", "rules", "sessions", "tmp"):
        src = account / name
        if src.is_dir():
            args.extend(["--tmpfs", str(src)])
    mail, socket_path = _mail_settings(context)
    if socket_path:
        args.extend(["--ro-bind", str(socket_path), "/fixture-mail.sock"])
    path = "/usr/bin:/bin"
    if arm == "treatment":
        source = Path(os.environ.get("COPS_BENCH_SOURCE", Path(__file__).resolve().parents[1])).resolve(strict=True)
        engine = (source / "build/cops").resolve(strict=True)
        clean_env = {"PATH": "/usr/bin:/bin", "LC_ALL": "C"}
        listing = subprocess.check_output([str(engine), "id"], env=clean_env, text=True)
        ids = [line.split()[0] for line in listing.splitlines() if line.split() and line.split()[0].isdigit()]
        if not ids:
            raise ValueError("built cops returned no operation IDs")
        args.extend(["--ro-bind", str(engine), "/opt/cops/build/cops"])
        for src in sorted(source.glob("cops*.py")):
            args.extend(["--ro-bind", str(src), f"/opt/cops/{src.name}"])
        plugin = source / "build/mail_transport.so"
        if plugin.is_file():
            args.extend(["--ro-bind", str(plugin), "/opt/cops/build/mail_transport.so"])
        private = Path(private_directory).resolve()
        meter_dir = private / "dispatch-meter"
        meter_dir.mkdir(mode=0o700, exist_ok=True)
        counter = meter_dir / "count"
        counter.touch(mode=0o600)
        shim = private / "meter-cops"
        script = "#!/bin/bash\nprintf . >> /run/cops-meter/count || exit 125\n"
        if socket_path:
            # The managed proxy may set http_proxy itself. Keep the native client
            # on the socket connected exclusively to this attempt's mail fixture.
            script += "export http_proxy=socks5h://localhost/fixture-mail.sock no_proxy= NO_PROXY=\n"
        script += 'exec "/opt/cops-bin/${0##*/}" "$@"\n'
        shim.write_text(script)
        shim.chmod(0o700)
        args.extend(["--bind", str(meter_dir), "/run/cops-meter",
                     "--ro-bind", str(shim), "/opt/cops/meter", "--dir", "/bench-bin"])
        report = subprocess.check_output([str(engine), "--native-ids"], env=clean_env, text=True)
        native = {int(n) for n in report.split()}
        args.extend(["--dir", "/opt/cops-bin"])
        for alias in ["c", "cops", *ids, *(str(500 + int(i)) for i in ids)]:
            use_native = alias in {"c", "cops"} or int(alias) % 500 in native
            target = "/opt/cops/build/cops" if use_native else "/opt/cops/cops.py"
            args.extend(["--symlink", target, "/opt/cops-bin/" + alias,
                         "--symlink", "/opt/cops/meter", "/bench-bin/" + alias])
        path = "/bench-bin:" + path
    args.extend(["--chdir", "/work", "--", "/opt/codex/bin/codex"])
    env = {"HOME": "/bench-home", "CODEX_HOME": str(account), "PATH": path,
           "SHELL": "/bin/bash", "LANG": "C.UTF-8", "TERM": "dumb",
           "SSL_CERT_FILE": str(cert), "CODEX_SQLITE_HOME": "/runner-state/sqlite", **mail}
    return args, env


def _settings(arm, env):
    fs = {":minimal": "read", ":workspace_roots": "write", "/usr": "read",
          "/bin": "read", "/sbin": "read", "/lib": "read", "/lib64": "read",
          "/opt/codex": "read", "/bench-home": "read", "/tmp": "write"}
    if arm == "treatment":
        fs.update({"/opt/cops": "read", "/opt/cops-bin": "read", "/bench-bin": "read", "/run/cops-meter": "write"})
    shell_env = {k: env[k] for k in ("HOME", "PATH", "SHELL", "TERM", "LANG")}
    mail_configs = []
    if "COPS_MAIL_URL" in env:
        fs["/fixture-mail.sock"] = "read"
        shell_env.update({k: env[k] for k in ("COPS_MAIL_URL", "COPS_MAIL_AGENT", "COPS_MAIL_PROJECT")})
        shell_env.update(http_proxy="socks5h://localhost/fixture-mail.sock", no_proxy="", NO_PROXY="")
        mail_configs = ['permissions.benchmark.network.unix_sockets={"/fixture-mail.sock"="allow"}',
                        'permissions.benchmark.network.domains={}',
                        'mcp_servers.agent_mail_fixture.url=' + json.dumps(env["COPS_MAIL_URL"])]
    def table(mapping):
        return "{" + ",".join(json.dumps(k) + "=" + json.dumps(v) for k, v in mapping.items()) + "}"
    configs = ["default_permissions=\"benchmark\"", "permissions.benchmark.filesystem=" + table(fs),
               'permissions.benchmark.network.enabled=' + ("true" if mail_configs else "false"), *mail_configs,
               'approval_policy="never"', 'log_dir="/runner-state/log"', 'history.persistence="none"',
               "agents.enabled=false", "suppress_unstable_features_warning=true",
               "allow_login_shell=false", 'shell_environment_policy.inherit="none"',
               "shell_environment_policy.set=" + table(shell_env), "project_doc_max_bytes=0",
               "skills.include_instructions=false", "skills.bundled.enabled=false", 'web_search="disabled"']
    options = ["--enable", "skip_host_skill_discovery"]
    for name in ("apps", "plugins", "memories", "hooks", "multi_agent", "multi_agent_v2", "shell_snapshot", "skill_search"):
        options.extend(["--disable", name])
    for value in configs:
        options.extend(["-c", value])
    return options


def launch(arm, directory, private_directory, prompt, model, effort, context=None):
    args, env = _namespace(arm, directory, private_directory, context)
    private = Path(private_directory)
    if arm == "control":
        checks = ["for n in c cops 8 25 124 170 502 508 525 624 670; do "
                  "if command -v \"$n\" >/dev/null; then exit 99; fi; done"]
        for dst in ("/bench-bin", "/opt/cops", "/opt/cops-bin", env["CODEX_HOME"] + "/auth.json",
                    str(Path.home() / ".local/bin"), str(private.resolve())):
            checks.append("test ! -e " + shlex.quote(dst) + " || exit 99")
        command = "; ".join(checks)
        probe, probe_env = shell_probe(arm, directory, private_directory, command, context=context)
        tested = subprocess.run(probe, env=probe_env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                stdin=subprocess.DEVNULL, timeout=20)
        leakage = {0: False, 99: True}.get(tested.returncode)
        (private / "baseline-leakage.json").write_text(json.dumps(leakage))
        if tested.returncode:
            raise RuntimeError(f"control namespace check exited {tested.returncode}: {tested.stderr.decode()[:500]}")
    else:
        (private / "dispatch-meter/count").write_bytes(b"")
    args.extend(["--no-daemon", "exec", "--ephemeral", "--ignore-user-config", "--ignore-rules",
                 "--skip-git-repo-check", "--strict-config", "--json", "--color", "never",
                 *_settings(arm, env), "-m", model, "-c", "model_reasoning_effort=" + json.dumps(effort),
                 "--", prompt])
    return args, env


def shell_probe(arm, directory, private_directory, command, context=None):
    """Run an offline command with the same OS mounts and Codex permissions."""
    args, env = _namespace(arm, directory, private_directory, context)
    return [*args, "sandbox", "-C", "/work", "-P", "benchmark", *_settings(arm, env),
            "--", "/usr/bin/env", "-i", "HOME=/bench-home", "SHELL=/bin/bash",
            "PATH=" + env["PATH"], "/bin/bash", "--noprofile", "--norc", "-c", command], env


def parse(private_directory, stdout_path):
    """Return completed-turn usage and counts of observable CLI tool items."""
    private = Path(private_directory)
    tools = {}
    final = None
    usage = {}
    began = False
    complete = False
    tool_types = {"command_execution", "mcp_tool_call", "file_change", "web_search",
                  "collab_tool_call", "dynamic_tool_call", "image_generation", "image_view"}
    with Path(stdout_path).open(errors="replace") as events:
        for line in events:
            try:
                event = json.loads(line)
            except ValueError:
                continue  # A process killed on timeout can leave a partial final line.
            kind = event.get("type")
            if kind == "turn.started":
                began = True
            elif kind == "turn.completed":
                complete = True
                usage = event.get("usage") or {}
            elif kind in {"item.started", "item.completed"}:
                item = event["item"]
                if item["type"] in tool_types:
                    tools[item["id"]] = item
                elif kind == "item.completed" and item["type"] == "agent_message":
                    final = item.get("text")
    commands = [v for v in tools.values() if v["type"] == "command_execution"]
    meter = private / "dispatch-meter/count"
    baseline = private / "baseline-leakage.json"
    return dict(final=final if complete else None, input_tokens=usage.get("input_tokens"),
                cached_input_tokens=usage.get("cached_input_tokens"), output_tokens=usage.get("output_tokens"),
                command_count=len(commands) if began else None, tool_calls=len(tools) if began else None,
                successful_shell_calls=sum(v.get("exit_code") == 0 for v in commands) if began else None,
                cops_commands=meter.stat().st_size if meter.exists() else (0 if baseline.exists() and began else None),
                baseline_leakage=json.loads(baseline.read_text()) if baseline.exists() else None)
