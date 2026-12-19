"""Run an authenticated Linux Codex CLI against a synthetic benchmark tree."""
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
from urllib.parse import urlsplit


def _mail_settings(context):
    if not context:
        return {}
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
    return mail


def _namespace(arm, directory, private_directory, context=None, *, read_only=False):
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
            "--bind", str(account), str(account), "--ro-bind" if read_only else "--bind", str(work), "/work"]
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
    instructions = empty
    if context and context.get("profile_rule"):
        # Only mount over an existing file. Creating a new mount point here
        # could also create a file on the host's writable account directory.
        target = account / "AGENTS.md"
        if not target.is_file() or target.is_symlink():
            raise ValueError("profile trials require a regular AGENTS.md in CODEX_HOME")
        if arm == "treatment":
            instructions = empty.with_name("profile-instructions")
            instructions.write_text(context["profile_rule"])
    for name in ("AGENTS.md", "AGENTS.override.md", "config.toml"):
        src = account / name
        if src.is_file():
            args.extend(["--ro-bind", str(instructions if name == "AGENTS.md" else empty), str(src)])
    for name in ("skills", "plugins", "memories", "rules", "sessions", "tmp"):
        src = account / name
        if src.is_dir():
            args.extend(["--tmpfs", str(src)])
    # A cold pytest comparison keeps the ordinary shell and its tool schemas in
    # both arms. An observation-only plugin records completed tests in /tmp.
    pytest_env = {}
    maintenance = context and context.get("kind") == "maintenance"
    if context and (context.get("kind") == "pytest-output" or maintenance):
        if not maintenance and arm != "control":
            raise ValueError("pytest output trials require the ordinary shell")
        site = subprocess.check_output(
            ["/usr/bin/python3", "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"],
            text=True,
        ).strip()
        overlay = str(Path(context["overlay"]).resolve(strict=True))
        receipts = str(Path(context["receipts"]).resolve(strict=True))
        args.extend(["--bind", receipts, "/tmp/.run-receipts"])
        if maintenance:
            # Keep the observer importable even for PYTHONPATH=src and on hosts without overlayfs.
            user_site = subprocess.check_output(
                ["/usr/bin/python3", "-m", "site", "--user-site"], env={"HOME": "/bench-home"},
                text=True,
            ).strip()
            args.extend(["--ro-bind", overlay, user_site])
        else:
            args.extend(["--overlay-src", site, "--overlay-src", overlay, "--ro-overlay", site])
        if context.get("writable_doc_cache"):
            # Every arm has a new private tmpfs. Keep HOME and host caches outside the workspace.
            pytest_env["XDG_CACHE_HOME"] = "/tmp/bench-cache"
        if maintenance:
            pytest_env.update(PYTHONPATH="/work/src", PYTEST_PLUGINS="_run_observer",
                              PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", PYTHONDONTWRITEBYTECODE="1",
                              USER="bench", XDG_CACHE_HOME="/tmp/cache", XDG_STATE_HOME="/tmp/state")
            if arm == "treatment" and not context.get("links_only"):
                pytest_env.update(COPS_PYTEST="1", PYTEST_PLUGINS="_run_observer,cops_pytest_optin")
        elif context.get("installed_pytest_entrypoint"):
            pytest_env["PYTEST_PLUGINS"] = "_run_observer"
            pytest_env["PYTHONPATH"] = "/work/src"
            if context["enabled"]:
                pytest_env["COPS_PYTEST"] = "1"
        else:
            names = "_run_observer" + (",cops_pytest_agent" if context["enabled"] else "")
            pytest_env["PYTEST_PLUGINS"] = names
        mail = {}
    elif context and context.get("kind") == "tomlkit":
        if arm != "control":
            raise ValueError("framing requires identical ordinary command access")
        site = Path(subprocess.check_output(
            ["/usr/bin/python3", "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"],
            text=True).strip())
        runtime = Path(context["runtime"]).resolve(strict=True)
        args.extend(["--ro-bind", str(runtime), "/usr/local/lib/bench-python"])
        for command in ("pytest", "py.test"):
            args.extend(["--ro-bind", str(runtime / "pytest-entry"), "/usr/bin/" + command])
        for item in [site / "tomlkit", *sorted(site.glob("tomlkit-*.dist-info"))]:
            if item.is_dir():
                args.extend(["--tmpfs", str(item)])
        pytest_env.update(PYTHONPATH="/work:/usr/local/lib/bench-python", USER="bench",
                          PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", PYTHONDONTWRITEBYTECODE="1")
        mail = {}
    else:
        mail = _mail_settings(context)
    broker = None
    path = "/usr/bin:/bin"
    if context and "source_reader" in context:
        reader = str(Path(context["source_reader"]).resolve(strict=True))
        state = str(Path(context["source_state"]).resolve(strict=True))
        args.extend(["--dir", "/usr/local/bin", "--ro-bind", reader, "/usr/local/bin/r",
                     "--bind", state, "/tmp/.reader-state"])
        path = "/usr/local/bin:" + path
        if context["source_references"]:
            pytest_env["COPS_READ_SESSION"] = "/tmp/.reader-state"
    if context and "edit_feedback" in context:
        settings = context["edit_feedback"]
        assets = str(Path(settings["assets"]).resolve(strict=True))
        requirements = str(Path(settings["requirements"]).resolve(strict=True))
        args.extend(["--ro-bind", assets, "/usr/local/lib/agent-check",
                     "--dir", "/usr/local/bin", "--symlink", "/usr/local/lib/agent-check/atomic_check.py",
                     "/usr/local/bin/atomic-check", "--ro-bind", requirements, "/etc/codex/requirements.toml"])
        path = "/usr/local/bin:" + path
        pytest_env.update(COPS_BENCH_EDIT_HOOKS="1" if settings.get("startup_hooks", True) else "0",
                          PYTHONPATH="/work/src")
    if arm == "treatment":
        source = Path(os.environ.get("COPS_BENCH_SOURCE", Path(__file__).resolve().parents[1])).resolve(strict=True)
        engine = (source / "build/cops").resolve(strict=True)
        clean_env = {"PATH": "/usr/bin:/bin", "LC_ALL": "C"}
        listing = subprocess.check_output([str(engine), "id"], env=clean_env, text=True)
        ids = [line.split()[0] for line in listing.splitlines() if line.split() and line.split()[0].isdigit()]
        if not ids:
            raise ValueError("built cops returned no operation IDs")
        args.extend(["--ro-bind", str(engine), "/usr/local/cops/build/cops"])
        for src in sorted([*source.glob("cops*.py"), *source.glob("src/cops_*.py")]):
            args.extend(["--ro-bind", str(src), f"/usr/local/cops/{src.relative_to(source)}"])
        for name in ("mail_transport.so", "hash.so"):
            plugin = source / "build" / name
            if plugin.is_file():
                args.extend(["--ro-bind", str(plugin), f"/usr/local/cops/build/{name}"])
        private = Path(private_directory).resolve()
        meter_dir = private / "dispatch-meter"
        meter_dir.mkdir(mode=0o700, exist_ok=True)
        counter = meter_dir / "count"
        counter.touch(mode=0o600)
        shim = private / "meter-cops"
        script = "#!/bin/bash\nprintf . >> /tmp/.cops-meter/count || exit 125\n"
        if mail:
            broker = private / "mail-ipc"
            broker.mkdir(mode=0o700, exist_ok=True)
            pipe = broker / "request"
            if not pipe.exists():
                os.mkfifo(pipe, mode=0o600)
            if not pipe.is_fifo():
                raise ValueError("invalid fixture FIFO")
            client = Path(__file__).with_name("agent_mail_client.py")
            args.extend(["--ro-bind", str(client), "/usr/local/cops/mail-client.py",
                         "--ro-bind", str(broker), "/usr/local/fixture-mail"])
            script += ('case "${0##*/}" in 17[0-8]|67[0-8]|c|cops)\n'
                       'exec /usr/bin/python3 -I /usr/local/cops/mail-client.py "${0##*/}" "$@" ;;\nesac\n')
        script += 'exec "/usr/local/cops-bin/${0##*/}" "$@"\n'
        shim.write_text(script)
        shim.chmod(0o700)
        args.extend(["--bind", str(meter_dir), "/tmp/.cops-meter",
                     "--ro-bind", str(shim), "/usr/local/cops/meter", "--dir", "/usr/local/bench-bin"])
        report = subprocess.check_output([str(engine), "--native-ids"], env=clean_env, text=True)
        native = {int(n) for n in report.split()}
        args.extend(["--dir", "/usr/local/cops-bin"])
        if maintenance and not context.get("links_only"):
            args.extend(["--ro-bind", str(source / "build/cops-context"), "/usr/local/cops-bin/g",
                         "--symlink", "/usr/local/cops/meter", "/usr/local/bench-bin/g"])
        for alias in ["c", "cops", *ids, *(str(500 + int(i)) for i in ids)]:
            use_native = alias in {"c", "cops"} or int(alias) % 500 in native
            target = "/usr/local/cops/build/cops" if use_native else "/usr/local/cops/cops.py"
            args.extend(["--symlink", target, "/usr/local/cops-bin/" + alias,
                         "--symlink", "/usr/local/cops/meter", "/usr/local/bench-bin/" + alias])
        path = "/usr/local/bench-bin:" + path
    args.extend(["--chdir", "/work", "--", "/opt/codex/bin/codex"])
    env = {"HOME": "/bench-home", "CODEX_HOME": str(account), "PATH": path,
           "SHELL": "/bin/bash", "LANG": "C.UTF-8", "TERM": "dumb",
           "SSL_CERT_FILE": str(cert), "CODEX_SQLITE_HOME": "/runner-state/sqlite", **mail, **pytest_env}
    if broker:
        helper = Path(__file__).with_name("agent_mail_broker.py")
        args = [sys.executable, "-I", str(helper), str(broker), str(engine), *args]
    return args, env


def _shell_env(env):
    shell_env = {key: env[key] for key in ("HOME", "SHELL", "PATH", "TERM", "LANG")}
    for key in ("PYTEST_PLUGINS", "COPS_READ_SESSION", "PYTHONPATH", "COPS_PYTEST", "XDG_CACHE_HOME",
                 "USER", "XDG_STATE_HOME", "PYTEST_DISABLE_PLUGIN_AUTOLOAD", "PYTHONDONTWRITEBYTECODE"):
        if key in env:
            shell_env[key] = env[key]
    if "COPS_MAIL_URL" in env:
        shell_env.update({key: env[key] for key in ("COPS_MAIL_URL", "COPS_MAIL_AGENT", "COPS_MAIL_PROJECT")})
    return shell_env


def _toml_table(mapping):
    return "{" + ",".join(json.dumps(k) + "=" + json.dumps(v) for k, v in mapping.items()) + "}"


def _settings(arm, env, read_only=False):
    fs = {":minimal": "read", ":workspace_roots": "read" if read_only else "write", "/usr": "read",
          "/bin": "read", "/sbin": "read", "/lib": "read", "/lib64": "read",
          "/opt/codex": "read", "/bench-home": "read", "/tmp": "write"}
    # Codex includes these roots in the prompt. The treatment mounts its tools
    # under the private /usr/local and its counter under /tmp in the outer sandbox.
    mail_configs = []
    if "COPS_MAIL_URL" in env:
        mail_configs = ['mcp_servers.agent_mail_fixture.url=' + json.dumps(env["COPS_MAIL_URL"]),
                        'mcp_servers.agent_mail_fixture.default_tools_approval_mode="approve"']
    configs = ["default_permissions=\"benchmark\"", "permissions.benchmark.filesystem=" + _toml_table(fs),
               "permissions.benchmark.network.enabled=false", *mail_configs,
               'approval_policy="never"', 'log_dir="/runner-state/log"', 'history.persistence="none"',
               "agents.enabled=false", "suppress_unstable_features_warning=true",
               "allow_login_shell=false", 'shell_environment_policy.inherit="none"',
               "shell_environment_policy.set=" + _toml_table(_shell_env(env)), "project_doc_max_bytes=0",
               "skills.include_instructions=false", "skills.bundled.enabled=false", 'web_search="disabled"']
    options = ["--enable", "skip_host_skill_discovery"]
    for name in ("apps", "plugins", "memories", "hooks", "multi_agent", "multi_agent_v2", "shell_snapshot", "skill_search"):
        active = name == "hooks" and env.get("COPS_BENCH_EDIT_HOOKS") == "1"
        options.extend(["--enable" if active else "--disable", name])
    for value in configs:
        options.extend(["-c", value])
    return options


def launch(arm, directory, private_directory, prompt, model, effort, context=None, *, read_only=False):
    args, env = _namespace(arm, directory, private_directory, context, read_only=read_only)
    private = Path(private_directory)
    if arm == "control":
        checks = ["for n in c cops 8 25 124 170 502 508 525 624 670; do "
                  "if command -v \"$n\" >/dev/null; then exit 99; fi; done"]
        for dst in ("/usr/local/bench-bin", "/usr/local/cops", "/usr/local/cops-bin",
                    "/tmp/.cops-meter", "/usr/local/fixture-mail", env["CODEX_HOME"] + "/auth.json",
                    str(Path.home() / ".local/bin"), str(private.resolve())):
            checks.append("test ! -e " + shlex.quote(dst) + " || exit 99")
        if read_only:
            checks.append("test ! -w /work || exit 99")
        command = "; ".join(checks)
        probe, probe_env = shell_probe(arm, directory, private_directory, command, context=context, read_only=read_only)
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
                 *_settings(arm, env, read_only), "-m", model, "-c", "model_reasoning_effort=" + json.dumps(effort),
                 "--", prompt])
    return args, env


def shell_probe(arm, directory, private_directory, command, context=None, *, read_only=False):
    """Run an offline command with the same OS mounts and Codex permissions."""
    args, env = _namespace(arm, directory, private_directory, context, read_only=read_only)
    shell_env = _shell_env(env)
    return [*args, "sandbox", "-C", "/work", "-P", "benchmark", *_settings(arm, env, read_only),
            "--", "/usr/bin/env", "-i", *(f"{k}={v}" for k, v in shell_env.items()),
            "/bin/bash", "--noprofile", "--norc", "-c", command], env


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
