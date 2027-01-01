"""Spider CLI (Typer)."""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from typing import Annotated, Any

import click
import typer
import yaml

from .. import __version__, config
from ..daemon.setup import build_exec_env, install_cert, ios_sim_install_cert, ios_simulators
from ..rulebuild import (
    YAML_SCHEMA_EXAMPLE,
    build_rule,
    parse_json_arg,
    parse_kv,
    parse_match_json_kv,
    read_at,
    rule_to_yaml_obj,
    rules_from_yaml,
)
from ..sysproxy import get_proxy_status, set_proxy
from . import output as out
from .client import Client, SpiderError

app = typer.Typer(
    name="spider",
    help="Spider: Agent-first network interception & mock proxy with a built-in web UI.",
    no_args_is_help=True,
    add_completion=False,
)
flows_app = typer.Typer(help="Inspect, diff, replay, and export intercepted HTTP/HTTPS/WS flows.", no_args_is_help=True)
mock_app = typer.Typer(help="Create and manage mock / rewrite / map-remote / WS rules.", no_args_is_help=True)
cert_app = typer.Typer(help="Manage the Spider root CA certificate.", no_args_is_help=True)
sysproxy_app = typer.Typer(help="Toggle system HTTP/HTTPS proxy (macOS / Windows).", no_args_is_help=True)
mark_app = typer.Typer(help="Manage action time-window marks.", no_args_is_help=True)
baseline_app = typer.Typer(help="Record and manage background traffic baseline for denoising.", no_args_is_help=True)
settings_app = typer.Typer(help="View and update Spider runtime settings.", no_args_is_help=True)
session_app = typer.Typer(help="Manage logical multi-agent sessions.", no_args_is_help=True)
record_app = typer.Typer(help="Toggle flow recording on or off.", no_args_is_help=True)
bp_app = typer.Typer(help="Manage interactive breakpoints and resolve paused traffic.", no_args_is_help=True)
script_app = typer.Typer(help="Manage programmable Python scripts (on_request/on_response/on_ws).", no_args_is_help=True)

app.add_typer(flows_app, name="flows")
app.add_typer(mock_app, name="mock")
app.add_typer(bp_app, name="bp")
app.add_typer(script_app, name="script")
app.add_typer(cert_app, name="cert")
app.add_typer(sysproxy_app, name="sysproxy")
app.add_typer(mark_app, name="mark")
app.add_typer(baseline_app, name="baseline")
app.add_typer(settings_app, name="settings")
app.add_typer(session_app, name="session")
app.add_typer(record_app, name="record")


def _client() -> Client:
    return Client(client_name="cli")


def _run(fn):
    try:
        return fn()
    except SpiderError as e:
        out.fail(e)


def _pid_alive(pid: int) -> bool:
    if sys.platform == "win32":
        res = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
            capture_output=True,
            text=True,
            check=False,
        )
        return str(pid) in (res.stdout or "")
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _read_pid() -> int | None:
    p = config.pid_path()
    if not p.exists():
        return None
    try:
        return int(p.read_text().strip())
    except (OSError, ValueError):
        return None


def _help_schema(cmd: click.Command) -> dict[str, Any]:
    info: dict[str, Any] = {"name": cmd.name, "help": (cmd.help or "").strip()}
    params = []
    for p in cmd.params:
        ptype = getattr(p, "type", None)
        params.append(
            {
                "name": p.name,
                "opts": list(p.opts),
                "required": p.required,
                "type": getattr(ptype, "name", str(ptype)) if ptype is not None else "string",
                "default": p.default if isinstance(p.default, (str, int, float, bool, type(None))) else None,
                "help": getattr(p, "help", None) or "",
            }
        )
    if params:
        info["params"] = params
    cmds = getattr(cmd, "commands", None)
    if isinstance(cmds, dict) and cmds:
        info["commands"] = {name: _help_schema(sub) for name, sub in cmds.items()}
    return info


@app.callback()
def root_options(
    json_out: Annotated[bool, typer.Option("--json", help="Force JSON output.")] = False,
    table_out: Annotated[bool, typer.Option("--table", help="Force human-readable table output.")] = False,
):
    if json_out and table_out:
        out.fail(SpiderError("INVALID_ARGS", "cannot pass both --json and --table"))
    if json_out:
        out.set_mode("json")
    elif table_out:
        out.set_mode("table")
    else:
        out.set_mode(None)


# ---------------------------------------------------------------- lifecycle
@app.command()
def start(
    port: Annotated[int, typer.Option("--port", "-p", help="Proxy listen port.")] = config.DEFAULT_PROXY_PORT,
    ui_port: Annotated[
        int, typer.Option("--ui-port", "--api-port", help="Control API & Web UI port.")
    ] = config.DEFAULT_API_PORT,
    listen_host: Annotated[str, typer.Option("--listen-host", help="Proxy bind host.")] = config.DEFAULT_HOST,
    upstream: Annotated[
        str | None, typer.Option("--upstream", help="Upstream HTTP/HTTPS proxy URL, e.g. http://127.0.0.1:7890 ('' to clear).")
    ] = None,
    upstream_auth: Annotated[str | None, typer.Option("--upstream-auth", help="Upstream proxy auth 'user:password'.")] = None,
    ssl_insecure: Annotated[bool, typer.Option("--ssl-insecure", help="Skip upstream TLS verification.")] = False,
    open_ui: Annotated[bool, typer.Option("--open", help="Open Web UI in default browser after start.")] = False,
    foreground: Annotated[bool, typer.Option("--foreground", "-f", help="Run in foreground.")] = False,
):
    """Start the Spider proxy daemon and Web UI."""
    pid = _read_pid()
    if pid and _pid_alive(pid):
        try:
            st = _client().get("/api/v1/status")
            st["already_running"] = True
            if open_ui:
                webbrowser.open(st["ui"])
            out.emit(st, lambda d: f"Spider is already running (pid {d['pid']}) — proxy {d['proxy']}, UI {d['ui']}")
            return
        except SpiderError:
            pass

    cmd = [
        sys.executable,
        "-m",
        "spider.daemon.main",
        "--port",
        str(port),
        "--api-port",
        str(ui_port),
        "--listen-host",
        listen_host,
    ]
    if upstream is not None:
        cmd.extend(["--upstream", upstream])
    if upstream_auth is not None:
        cmd.extend(["--upstream-auth", upstream_auth])
    if ssl_insecure:
        cmd.append("--ssl-insecure")

    if foreground:
        raise SystemExit(subprocess.call(cmd))

    log_f = open(config.log_path(), "ab")  # noqa: SIM115
    popen_kw: dict[str, Any] = {
        "stdin": subprocess.DEVNULL,
        "stdout": log_f,
        "stderr": log_f,
    }
    if sys.platform == "win32":
        popen_kw["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(
            subprocess, "DETACHED_PROCESS", 0
        )
    else:
        popen_kw["start_new_session"] = True
    proc = subprocess.Popen(cmd, **popen_kw)
    log_f.close()

    api_url = f"http://127.0.0.1:{ui_port}"
    deadline = time.monotonic() + 10.0
    st = None
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            tail = ""
            try:
                tail = config.log_path().read_text()[-600:]
            except OSError:
                pass
            out.fail(
                SpiderError(
                    "START_FAILED",
                    f"spider daemon exited early (code {proc.returncode})",
                    tail.strip() or f"check {config.log_path()}",
                )
            )
        try:
            st = Client(url=api_url, client_name="cli").get("/api/v1/status", timeout=1.5)
            break
        except SpiderError:
            time.sleep(0.2)

    if not st:
        out.fail(SpiderError("TIMEOUT", "timed out waiting for spider daemon", f"check {config.log_path()}"))

    if open_ui:
        webbrowser.open(st["ui"])
    out.emit(
        st,
        lambda d: (
            f"Spider started (pid {d['pid']})\n"
            f"  Proxy:  http://{d['proxy']}\n"
            f"  Web UI: {d['ui']}\n"
            f"  Cert:   {d['cert']}"
        ),
    )


@app.command()
def stop():
    """Stop the running Spider daemon gracefully."""
    pid = _read_pid()
    if not pid or not _pid_alive(pid):
        for p in (config.pid_path(), config.runtime_path()):
            if p.exists():
                p.unlink(missing_ok=True)
        out.emit({"stopped": False, "reason": "not running"}, lambda _: "Spider is not running.")
        return

    # Prefer cross-platform graceful shutdown via Control API
    try:
        _client().post("/api/v1/shutdown", {}, timeout=2.0)
    except SpiderError:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, check=False)
        else:
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass

    deadline = time.monotonic() + 6.0
    while time.monotonic() < deadline:
        if not _pid_alive(pid):
            break
        time.sleep(0.1)
    if _pid_alive(pid):
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, check=False)
        else:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
    out.emit({"stopped": True, "pid": pid}, lambda d: f"Spider stopped (pid {d['pid']}).")


@app.command()
def status():
    """Show Spider daemon status, ports, recording state, sessions, and active rules count."""
    st = _run(lambda: _client().get("/api/v1/status"))
    out.emit(
        st,
        lambda d: (
            f"Spider v{d['version']} (pid {d['pid']}, uptime {d['uptime_s']}s)\n"
            f"  Proxy:     http://{d['proxy']}\n"
            f"  Web UI:    {d['ui']}\n"
            f"  Recording: {'ON' if d.get('recording', True) else 'OFF'} | Redact: {'ON' if d.get('redact') else 'OFF'}\n"
            f"  Session:   {d.get('active_session', 'default')} (all: {', '.join(d.get('sessions') or ['default'])})\n"
            f"  Flows:     {d['flows']}\n"
            f"  Rules:     {d['rules']['active']} active / {d['rules']['total']} total\n"
            f"  Cert:      {d['cert']}"
        ),
    )


# ---------------------------------------------------------------- cert
@cert_app.command("path")
def cert_path():
    """Print the path to the Spider root CA certificate."""
    p = config.ca_cert_path()
    out.emit({"path": str(p), "exists": p.exists()}, lambda d: d["path"])


@cert_app.command("export")
def cert_export(
    output_file: Annotated[Path, typer.Option("-o", "--output", help="Destination path.")] = Path("spider-ca-cert.pem"),
):
    """Copy the Spider root CA certificate to a file."""
    src = config.ca_cert_path()
    if not src.exists():
        out.fail(SpiderError("NOT_FOUND", "CA certificate not found", "run `spider start` once to generate it"))
    shutil.copyfile(src, output_file)
    out.emit({"exported": str(output_file.resolve())}, lambda d: f"Exported CA cert to {d['exported']}")


@cert_app.command("install")
def cert_install():
    """Install and trust the Spider root CA certificate (macOS login keychain / Windows CurrentUser Root)."""
    try:
        res = install_cert()
    except RuntimeError as e:
        out.fail(SpiderError("CERT_INSTALL_FAILED", str(e)))
    out.emit(res, lambda d: f"Trusted CA cert ({d['store']}): {d['cert']}")


@cert_app.command("install-ios-sim")
def cert_install_ios_sim(
    udid: Annotated[str, typer.Option("--udid", help="Simulator UDID (default: booted).")] = "booted",
):
    """Install Spider root CA certificate into a booted macOS iOS Simulator."""
    try:
        res = ios_sim_install_cert(udid)
    except RuntimeError as e:
        out.fail(SpiderError("IOS_SIM_FAILED", str(e)))
    out.emit(res, lambda d: f"Installed CA cert into iOS Simulator ({d['udid']}): {d['cert']}")


@cert_app.command("ios-sims")
def cert_ios_sims():
    """List booted iOS Simulators on macOS."""
    sims = ios_simulators()
    out.emit(
        {"simulators": sims},
        lambda d: out.table([[s["udid"], s["name"], s["runtime"]] for s in d["simulators"]], ["UDID", "NAME", "RUNTIME"])
        if d["simulators"]
        else "No booted iOS Simulators found.",
    )


# ---------------------------------------------------------------- automatic env & exec
@app.command("env")
def env_cmd(
    session: Annotated[str | None, typer.Option("--session", "-s", help="Tag traffic with Spider session.")] = None,
    port: Annotated[int | None, typer.Option("--port", "-p")] = None,
):
    """Print shell export commands to route Node.js/Python/Go/Ruby/cURL through Spider (use: eval $(spider env))."""
    rt = config.read_runtime() or {}
    p = port or int(rt.get("proxy_port") or config.DEFAULT_PROXY_PORT)
    env_map = build_exec_env(p, session=session)
    import shlex

    lines = [f"export {k}={shlex.quote(v)}" for k, v in env_map.items()]
    out.emit({"env": env_map, "shell": "\n".join(lines)}, lambda d: d["shell"])


@app.command("exec", context_settings={"allow_extra_args": True, "ignore_unknown_options": True})
def exec_cmd(
    ctx: typer.Context,
    session: Annotated[str | None, typer.Option("--session", "-s", help="Tag traffic with Spider session.")] = None,
    port: Annotated[int | None, typer.Option("--port", "-p")] = None,
):
    """Run any command with Spider HTTP/HTTPS proxy & CA cert env vars pre-configured (Node/Python/Go/cURL)."""
    cmd = list(ctx.args)
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    if not cmd:
        out.fail(SpiderError("INVALID_ARGS", "provide a command after --, e.g. `spider exec -- curl https://httpbin.org/get`"))
    rt = config.read_runtime() or {}
    p = port or int(rt.get("proxy_port") or config.DEFAULT_PROXY_PORT)
    env = dict(os.environ)
    env.update(build_exec_env(p, session=session))
    res = subprocess.run(cmd, env=env)
    raise SystemExit(res.returncode)


# ---------------------------------------------------------------- sysproxy
@sysproxy_app.command("on")
def sysproxy_on(
    port: Annotated[int | None, typer.Option("--port", "-p", help="Proxy port.")] = None,
    host: Annotated[str, typer.Option("--host", help="Proxy host.")] = config.DEFAULT_HOST,
):
    """Enable system HTTP/HTTPS proxy pointing to Spider."""
    if port is None:
        rt = config.read_runtime() or {}
        port = int(rt.get("proxy_port") or config.DEFAULT_PROXY_PORT)
    try:
        res = set_proxy(True, host=host, port=port)
    except RuntimeError as e:
        out.fail(SpiderError("UNSUPPORTED", str(e)))
    out.emit(res, lambda d: f"System proxy ON ({d['proxy']}) for: {', '.join(d['services'])}")


@sysproxy_app.command("off")
def sysproxy_off():
    """Disable system HTTP/HTTPS proxy."""
    try:
        res = set_proxy(False)
    except RuntimeError as e:
        out.fail(SpiderError("UNSUPPORTED", str(e)))
    out.emit(res, lambda d: f"System proxy OFF for: {', '.join(d['services'])}")


@sysproxy_app.command("status")
def sysproxy_status_cmd():
    """Show current system proxy status."""
    rt = config.read_runtime() or {}
    port = int(rt.get("proxy_port") or config.DEFAULT_PROXY_PORT)
    res = get_proxy_status(expected_port=port)
    out.emit(res, lambda d: f"System proxy: {'ON' if d['enabled'] else 'OFF'} (supported={d['supported']})")


# ---------------------------------------------------------------- record & settings & session
@record_app.command("on")
def record_on():
    """Enable flow recording."""
    res = _run(lambda: _client().patch("/api/v1/settings", {"recording": True}))
    out.emit(res, lambda _: "Flow recording ON.")


@record_app.command("off")
def record_off():
    """Pause flow recording (mock rules still apply)."""
    res = _run(lambda: _client().patch("/api/v1/settings", {"recording": False}))
    out.emit(res, lambda _: "Flow recording OFF (mock rules remain active).")


@settings_app.command("show")
def settings_show():
    """Show runtime proxy settings."""
    data = _run(lambda: _client().get("/api/v1/settings"))
    out.emit(data)


@settings_app.command("set")
def settings_set(
    recording: Annotated[bool | None, typer.Option("--recording/--no-recording", help="Toggle recording.")] = None,
    no_caching: Annotated[bool | None, typer.Option("--no-caching/--allow-caching", help="Strip/override HTTP cache headers.")] = None,
    local_capture: Annotated[bool | None, typer.Option("--local-capture/--no-local-capture", help="Transparent capture of local apps ignoring proxy settings.")] = None,
    local_capture_app: Annotated[list[str] | None, typer.Option("--local-capture-app", help="Restrict local capture to specific app names.")] = None,
    socks_port: Annotated[int | None, typer.Option("--socks-port", help="SOCKS5 proxy port (0 to disable, e.g. 8889).")] = None,
    tls_keylog: Annotated[str | None, typer.Option("--tls-keylog", help="Path to write SSLKEYLOGFILE for Wireshark ('' to disable).")] = None,
    client_certs: Annotated[str | None, typer.Option("--client-certs", help="Path to client certificate PEM/dir for mTLS ('' to disable).")] = None,
    upstream: Annotated[
        str | None, typer.Option("--upstream", help="Upstream HTTP/HTTPS proxy URL, e.g. http://127.0.0.1:7890 ('' to disable).")
    ] = None,
    upstream_auth: Annotated[
        str | None, typer.Option("--upstream-auth", help="Upstream proxy credentials 'user:password' ('' to clear).")
    ] = None,
    upstream_bypass: Annotated[
        list[str] | None, typer.Option("--upstream-bypass", help="Hosts that bypass upstream proxy (repeatable, '' to clear).")
    ] = None,
    ssl_passthrough: Annotated[
        list[str] | None, typer.Option("--ssl-passthrough", help="Host glob/regex to bypass MITM (repeatable, pass '' to clear).")
    ] = None,
    include_host: Annotated[
        list[str] | None, typer.Option("--include-host", help="Only record matching hosts (repeatable, '' to clear).")
    ] = None,
    exclude_host: Annotated[
        list[str] | None, typer.Option("--exclude-host", help="Skip recording matching hosts (repeatable, '' to clear).")
    ] = None,
    exclude_path: Annotated[
        list[str] | None, typer.Option("--exclude-path", help="Skip recording matching paths (repeatable, '' to clear).")
    ] = None,
    exclude_static: Annotated[bool | None, typer.Option("--exclude-static/--no-exclude-static")] = None,
    max_flows: Annotated[int | None, typer.Option("--max-flows", help="Max flows retained in DB (0 = unlimited).")] = None,
    redact: Annotated[bool | None, typer.Option("--redact/--no-redact", help="Auto-redact sensitive headers & JSON fields.")] = None,
    session: Annotated[str | None, typer.Option("--session", help="Default active session name.")] = None,
):
    """Update runtime proxy settings."""
    patch: dict[str, Any] = {}
    if recording is not None:
        patch["recording"] = recording
    if no_caching is not None:
        patch["no_caching"] = no_caching
    if local_capture is not None:
        patch["local_capture"] = local_capture
    if local_capture_app is not None:
        patch["local_capture_apps"] = [x for x in local_capture_app if x]
    if socks_port is not None:
        patch["socks_port"] = socks_port
    if tls_keylog is not None:
        patch["tls_keylog_path"] = tls_keylog
    if client_certs is not None:
        patch["client_certs"] = client_certs
    if upstream is not None:
        patch["upstream_proxy"] = upstream
    if upstream_auth is not None:
        patch["upstream_auth"] = upstream_auth
    if upstream_bypass is not None:
        patch["upstream_bypass"] = [x for x in upstream_bypass if x]
    if ssl_passthrough is not None:
        patch["ssl_passthrough"] = [x for x in ssl_passthrough if x]
    if include_host is not None:
        patch["include_hosts"] = [x for x in include_host if x]
    if exclude_host is not None:
        patch["exclude_hosts"] = [x for x in exclude_host if x]
    if exclude_path is not None:
        patch["exclude_paths"] = [x for x in exclude_path if x]
    if exclude_static is not None:
        patch["exclude_static"] = exclude_static
    if max_flows is not None:
        patch["max_flows"] = max_flows
    if redact is not None:
        patch["redact"] = redact
    if session is not None:
        patch["active_session"] = session
    if not patch:
        out.fail(SpiderError("INVALID_ARGS", "provide at least one setting option"))
    data = _run(lambda: _client().patch("/api/v1/settings", patch))
    out.emit(data)


@session_app.command("list")
def session_list():
    """List known sessions and show the active default session."""
    data = _run(lambda: _client().get("/api/v1/sessions"))
    out.emit(data, lambda d: f"Active: {d['active']}\nSessions: {', '.join(d['sessions'])}")


@session_app.command("use")
def session_use(name: Annotated[str, typer.Argument(help="Session name to set as default active.")]):
    """Switch the default active session."""
    data = _run(lambda: _client().patch("/api/v1/settings", {"active_session": name}))
    out.emit({"active_session": data["active_session"]}, lambda d: f"Active session -> {d['active_session']}")


# ---------------------------------------------------------------- marks & baseline
@mark_app.command("add")
def mark_add(
    name: Annotated[str | None, typer.Argument(help="Optional mark name (e.g. before-checkout).")] = None,
    session: Annotated[str | None, typer.Option("--session", "-s")] = None,
):
    """Create a time-window mark at the current flow sequence."""
    data = _run(lambda: _client().post("/api/v1/marks", {"name": name, "session": session}))
    out.emit(data, lambda d: f"Created mark {d['id']} ({d['name']}) at seq {d['flow_seq']}")


@mark_app.command("list")
def mark_list(session: Annotated[str | None, typer.Option("--session", "-s")] = None):
    """List marks."""
    data = _run(lambda: _client().get("/api/v1/marks", params={"session": session}))
    out.emit(
        data,
        lambda d: out.table(
            [[m["id"], m["name"], m["session"], m["flow_seq"], out.fmt_time(m["ts"])] for m in d["items"]],
            ["ID", "NAME", "SESSION", "FLOW_SEQ", "TIME"],
        ),
    )


@mark_app.command("rm")
def mark_rm(ref: Annotated[str, typer.Argument(help="Mark ID or name.")]):
    """Delete a mark."""
    data = _run(lambda: _client().delete(f"/api/v1/marks/{ref}"))
    out.emit(data, lambda d: f"Deleted mark {d['deleted']}.")


@mark_app.command("clear")
def mark_clear(session: Annotated[str | None, typer.Option("--session", "-s")] = None):
    """Delete all marks."""
    data = _run(lambda: _client().delete("/api/v1/marks", params={"session": session}))
    out.emit(data, lambda d: f"Cleared {d['deleted']} marks.")


@baseline_app.command("record")
def baseline_record(
    since: Annotated[str | None, typer.Option("--since", help="Record endpoints seen in last duration (e.g. 30s).")] = None,
    since_mark: Annotated[str | None, typer.Option("--since-mark", help="Record endpoints seen since mark.")] = None,
    session: Annotated[str | None, typer.Option("--session", "-s")] = None,
):
    """Record current background endpoints as baseline noise."""
    payload = {"since": since, "since_mark": since_mark, "session": session}
    data = _run(lambda: _client().post("/api/v1/baseline", payload))
    out.emit(data, lambda d: f"Recorded {d['recorded']} baseline endpoint(s).")


@baseline_app.command("list")
def baseline_list(session: Annotated[str | None, typer.Option("--session", "-s")] = None):
    """List recorded baseline noise endpoints."""
    data = _run(lambda: _client().get("/api/v1/baseline", params={"session": session}))
    out.emit(
        data,
        lambda d: out.table(
            [[b["method"], b["host"], b["path"], b["session"]] for b in d["items"]],
            ["METHOD", "HOST", "PATH", "SESSION"],
        ),
    )


@baseline_app.command("clear")
def baseline_clear(session: Annotated[str | None, typer.Option("--session", "-s")] = None):
    """Clear recorded baseline endpoints."""
    data = _run(lambda: _client().delete("/api/v1/baseline", params={"session": session}))
    out.emit(data, lambda d: f"Cleared {d['deleted']} baseline endpoint(s).")


# ---------------------------------------------------------------- declarative assertions
@app.command("expect")
def expect_cmd(
    match: Annotated[str | None, typer.Option("--match", "-m", help="Match pattern like 'POST */order'.")] = None,
    flow_id: Annotated[str | None, typer.Option("--flow", help="Assert against a specific flow ID.")] = None,
    since: Annotated[str | None, typer.Option("--since", help="Only inspect flows from last duration.")] = None,
    since_mark: Annotated[str | None, typer.Option("--since-mark", help="Only inspect flows after mark.")] = None,
    session: Annotated[str | None, typer.Option("--session", "-s")] = None,
    count: Annotated[int | None, typer.Option("--count", help="Exact expected flow count.")] = None,
    min_count: Annotated[int | None, typer.Option("--min-count", help="Minimum expected flow count.")] = None,
    max_count: Annotated[int | None, typer.Option("--max-count", help="Maximum expected flow count.")] = None,
    status_code: Annotated[str | None, typer.Option("--status", help="Expected status (e.g. 200, 2xx).")] = None,
    mocked: Annotated[bool | None, typer.Option("--mocked/--not-mocked", help="Assert mocked or real upstream.")] = None,
    rule: Annotated[str | None, typer.Option("--rule", help="Assert hit by specific rule ID.")] = None,
    no_errors: Annotated[bool, typer.Option("--no-errors", help="Assert no transport/patch errors.")] = False,
    max_ms: Annotated[float | None, typer.Option("--max-ms", help="Assert duration <= ms.")] = None,
    req_json: Annotated[list[str] | None, typer.Option("--req-json", help="Assert request JSON path=value.")] = None,
    resp_json: Annotated[list[str] | None, typer.Option("--resp-json", help="Assert response JSON path=value.")] = None,
):
    """Run declarative assertions on captured flows (exits with code 5 on failure)."""
    payload: dict[str, Any] = {
        "match": match,
        "flow_id": flow_id,
        "since": since,
        "since_mark": since_mark,
        "session": session,
        "count": count,
        "min_count": min_count,
        "max_count": max_count,
        "status": status_code,
        "mocked": mocked,
        "mocked_by": rule,
        "no_errors": no_errors or None,
        "max_ms": max_ms,
    }
    if req_json:
        payload["req_json"] = parse_match_json_kv(req_json)
    if resp_json:
        payload["resp_json"] = parse_match_json_kv(resp_json)
    payload = {k: v for k, v in payload.items() if v is not None}
    res = _run(lambda: _client().post("/api/v1/assert", payload))
    out.emit(
        res,
        lambda d: (
            f"PASS ({d['matched_count']} flow(s): {', '.join(d['flow_ids']) or '-'})"
            if d["passed"]
            else "FAIL:\n" + "\n".join(f"  - {f}" for f in d["failures"])
        ),
    )
    if not res.get("passed"):
        raise SystemExit(out.EXIT_ASSERT_FAILED)


# ---------------------------------------------------------------- flows
@flows_app.command("list")
def flows_list(
    host: Annotated[str | None, typer.Option("--host", help="Filter by host (substring or glob).")] = None,
    method: Annotated[str | None, typer.Option("--method", "-X", help="Filter by HTTP method.")] = None,
    path: Annotated[str | None, typer.Option("--path", help="Filter by path (substring or glob).")] = None,
    status_code: Annotated[str | None, typer.Option("--status", help="Filter by status (e.g. 200, 2xx, 5xx, error).")] = None,
    since: Annotated[str | None, typer.Option("--since", help="Only flows in last duration (e.g. 5m, 30s).")] = None,
    since_mark: Annotated[str | None, typer.Option("--since-mark", help="Only flows captured after mark ID/name.")] = None,
    between: Annotated[str | None, typer.Option("--between", help="Flows between two marks 'markA,markB'.")] = None,
    no_baseline: Annotated[bool, typer.Option("--no-baseline", help="Exclude recorded baseline noise endpoints.")] = False,
    ws_only: Annotated[bool, typer.Option("--ws", help="Only WebSocket flows.")] = False,
    llm_only: Annotated[bool, typer.Option("--llm", help="Only detected LLM / AI API flows.")] = False,
    mocked: Annotated[bool, typer.Option("--mocked", help="Only flows hit by a mock rule.")] = False,
    rule: Annotated[str | None, typer.Option("--rule", help="Only flows hit by a specific rule ID.")] = None,
    session: Annotated[str | None, typer.Option("--session", "-s", help="Filter by session.")] = None,
    q: Annotated[str | None, typer.Option("--q", help="Search substring in URL.")] = None,
    body_q: Annotated[str | None, typer.Option("--body-q", help="Search request/response body (substring or 're:<regex>').")] = None,
    header_q: Annotated[str | None, typer.Option("--header-q", help="Search request/response headers (substring or 're:<regex>').")] = None,
    limit: Annotated[int, typer.Option("--limit", "-n", help="Max flows to return.")] = 20,
    offset: Annotated[int, typer.Option("--offset", help="Pagination offset.")] = 0,
):
    """List captured flows."""
    params = {
        "host": host,
        "method": method,
        "path": path,
        "status": status_code,
        "since": since,
        "since_mark": since_mark,
        "between": between,
        "exclude_baseline": "1" if no_baseline else None,
        "ws_only": "1" if ws_only else None,
        "llm_only": "1" if llm_only else None,
        "mocked": "1" if mocked else None,
        "rule": rule,
        "session": session,
        "q": q,
        "body_q": body_q,
        "header_q": header_q,
        "limit": limit,
        "offset": offset,
    }
    data = _run(lambda: _client().get("/api/v1/flows", params=params))
    out.emit(data, out.flows_table)


@flows_app.command("show")
def flows_show(
    flow_id: Annotated[str, typer.Argument(help="Flow ID, e.g. f12.")],
    headers: Annotated[bool, typer.Option("--headers", help="Include request/response headers.")] = False,
    body: Annotated[bool, typer.Option("--body", help="Include request/response body.")] = False,
    path: Annotated[str | None, typer.Option("--path", help="Extract JSON path from body, e.g. '.data.vip'.")] = None,
    shape: Annotated[bool, typer.Option("--shape", help="Return compact JSON schema/shape summary instead of raw body.")] = False,
    side: Annotated[str, typer.Option("--side", help="Which side: req, resp, or both.")] = "both",
    max_bytes: Annotated[int, typer.Option("--max-bytes", help="Max body bytes (0 = unlimited).")] = 4096,
    redact: Annotated[bool, typer.Option("--redact", help="Mask sensitive headers and JSON fields.")] = False,
    raw: Annotated[bool, typer.Option("--raw", help="Bypass default redaction setting and return unredacted data.")] = False,
):
    """Show details, JSON path value, or compact schema shape of a captured flow."""
    view = "shape" if shape else ("summary" if not (headers or body or path) else "full")
    params: dict[str, Any] = {"view": view, "side": side, "max_bytes": max_bytes}
    if headers:
        params["headers"] = "1"
    if body:
        params["body"] = "1"
    if path:
        params["path"] = path
    if shape:
        params["shape"] = "1"
    if redact:
        params["redact"] = "1"
    if raw:
        params["raw"] = "1"
    data = _run(lambda: _client().get(f"/api/v1/flows/{flow_id}", params=params))
    out.emit(data)


@flows_app.command("diff")
def flows_diff(
    flow_a: Annotated[str, typer.Argument(help="First flow ID (e.g. f1).")],
    flow_b: Annotated[str, typer.Argument(help="Second flow ID (e.g. f2).")],
    redact: Annotated[bool, typer.Option("--redact", help="Redact sensitive headers/fields before diffing.")] = False,
):
    """Compare headers, metadata, and JSON bodies between two captured flows."""
    params = {"a": flow_a, "b": flow_b, "redact": "1" if redact else None}
    data = _run(lambda: _client().get("/api/v1/flows/diff", params=params))
    out.emit(data)


@flows_app.command("replay")
def flows_replay(
    flow_id: Annotated[str, typer.Argument(help="Flow ID to replay through Spider proxy.")],
    method: Annotated[str | None, typer.Option("--method", "-X")] = None,
    url: Annotated[str | None, typer.Option("--url")] = None,
    header: Annotated[list[str] | None, typer.Option("--header", "-H", help="Override header 'K: V'.")] = None,
    body: Annotated[str | None, typer.Option("--body", help="Override body text or @file.")] = None,
    body_json: Annotated[str | None, typer.Option("--body-json", help="Override JSON body or @file.")] = None,
    session: Annotated[str | None, typer.Option("--session", "-s")] = None,
):
    """Replay a captured request through Spider (optionally with edited method/url/headers/body)."""
    def _do():
        payload: dict[str, Any] = {}
        if method:
            payload["method"] = method
        if url:
            payload["url"] = url
        if header:
            payload["headers"] = parse_kv(header, ":", "--header")
        if body is not None:
            payload["body"] = read_at(body)
        if body_json is not None:
            payload["body_json"] = parse_json_arg(body_json, "--body-json")
        if session:
            payload["session"] = session
        return _client().post(f"/api/v1/flows/{flow_id}/replay", payload, timeout=35)

    data = _run(_do)
    out.emit(
        data,
        lambda d: f"Replayed {d['replayed_from']} -> status {d['status']} ({out.fmt_size(d['size'])})"
        + (f" new flow {d['flow']['id']}" if d.get("flow") else ""),
    )


@flows_app.command("curl")
def flows_curl(flow_id: Annotated[str, typer.Argument(help="Flow ID.")]):
    """Generate a reproducible cURL command for a captured flow."""
    data = _run(lambda: _client().get(f"/api/v1/flows/{flow_id}/curl"))
    out.emit(data, lambda d: d["curl"])


@flows_app.command("ws")
def flows_ws(
    flow_id: Annotated[str, typer.Argument(help="WebSocket flow ID.")],
    limit: Annotated[int, typer.Option("--limit", "-n")] = 100,
    offset: Annotated[int, typer.Option("--offset")] = 0,
):
    """List captured WebSocket messages for a flow."""
    data = _run(lambda: _client().get(f"/api/v1/flows/{flow_id}/ws", params={"limit": limit, "offset": offset}))
    out.emit(
        data,
        lambda d: out.table(
            [
                [
                    m["seq"],
                    out.fmt_time(m["ts"]),
                    "->" if m["direction"] == "client" else "<-",
                    m["size"],
                    m.get("mocked_by") or ("DROPPED" if m.get("dropped") else ""),
                    (m.get("text") or "[binary]")[:80],
                ]
                for m in d["items"]
            ],
            ["SEQ", "TIME", "DIR", "SIZE", "MOCK", "DATA"],
        ),
    )


@flows_app.command("export")
def flows_export(
    output_file: Annotated[Path | None, typer.Option("-o", "--output", help="Output HAR file path.")] = None,
    host: Annotated[str | None, typer.Option("--host")] = None,
    session: Annotated[str | None, typer.Option("--session", "-s")] = None,
    since_mark: Annotated[str | None, typer.Option("--since-mark")] = None,
    limit: Annotated[int, typer.Option("--limit", "-n")] = 500,
):
    """Export captured flows as HAR 1.2 JSON."""
    params = {"host": host, "session": session, "since_mark": since_mark, "limit": limit}
    text = _run(lambda: _client().get_text("/api/v1/flows/export.har", params=params))
    if output_file:
        output_file.write_text(text)
        out.emit({"exported": str(output_file.resolve())}, lambda d: f"Exported HAR to {d['exported']}")
    else:
        print(text, end="")


@flows_app.command("import")
def flows_import(
    har_file: Annotated[Path, typer.Argument(help="HAR 1.2 file to import.")],
    session: Annotated[str | None, typer.Option("--session", "-s")] = None,
):
    """Import flows from a HAR 1.2 file."""
    def _do():
        try:
            payload = json.loads(har_file.read_text())
        except (OSError, ValueError) as e:
            raise SpiderError("INVALID_ARGS", f"cannot read HAR file {har_file}: {e}") from e
        return _client().post("/api/v1/flows/import.har", payload, params={"session": session})

    data = _run(_do)
    out.emit(data, lambda d: f"Imported {d['imported']} flows: {', '.join(d['ids'][:10])}")


@flows_app.command("watch")
def flows_watch(
    host: Annotated[str | None, typer.Option("--host")] = None,
    method: Annotated[str | None, typer.Option("--method", "-X")] = None,
    path: Annotated[str | None, typer.Option("--path")] = None,
    status_code: Annotated[str | None, typer.Option("--status")] = None,
    mocked: Annotated[bool, typer.Option("--mocked")] = False,
    rule: Annotated[str | None, typer.Option("--rule")] = None,
    session: Annotated[str | None, typer.Option("--session", "-s")] = None,
    q: Annotated[str | None, typer.Option("--q")] = None,
):
    """Stream captured flows in real time (NDJSON when piped)."""
    params = {
        "host": host,
        "method": method,
        "path": path,
        "status": status_code,
        "mocked": "1" if mocked else None,
        "rule": rule,
        "session": session,
        "q": q,
    }
    try:
        for ev, data in _client().stream("/api/v1/flows/stream", params=params):
            if ev != "flow":
                continue
            if out.json_mode():
                print(json.dumps(data, ensure_ascii=False), flush=True)
            else:
                r = out.flow_row(data)
                print(f"{r[0]:<5} {r[1]} {r[2]:<6} {str(r[3]):<4} {r[4]:<7} {r[5]:<7} {r[6]:<4} {r[7]}", flush=True)
    except KeyboardInterrupt:
        return
    except SpiderError as e:
        out.fail(e)


@flows_app.command("wait")
def flows_wait(
    match: Annotated[str | None, typer.Option("--match", "-m", help="Pattern like 'POST */order'.")] = None,
    rule: Annotated[str | None, typer.Option("--rule", help="Wait for next flow hit by rule ID (e.g. m1).")] = None,
    timeout: Annotated[float, typer.Option("--timeout", "-t", help="Timeout in seconds.")] = 30.0,
    since: Annotated[str | None, typer.Option("--since", help="Also match recent flows from last duration.")] = None,
    status_code: Annotated[str | None, typer.Option("--status")] = None,
    session: Annotated[str | None, typer.Option("--session", "-s")] = None,
    mocked: Annotated[bool, typer.Option("--mocked")] = False,
):
    """Block until a matching flow arrives, or exit with code 4 on timeout."""
    payload = {
        "match": match,
        "rule": rule,
        "timeout": timeout,
        "since": since,
        "status": status_code,
        "session": session,
        "mocked": mocked,
    }
    data = _run(lambda: _client().post("/api/v1/flows/wait", payload, timeout=timeout + 5))
    out.emit(data)


@flows_app.command("clear")
def flows_clear(session: Annotated[str | None, typer.Option("--session", "-s")] = None):
    """Delete captured flows (optionally scoped to a session)."""
    data = _run(lambda: _client().delete("/api/v1/flows", params={"session": session}))
    out.emit(data, lambda d: f"Cleared {d['deleted']} flows.")


# ---------------------------------------------------------------- mock
@mock_app.command("add")
def mock_add(
    spec: Annotated[str, typer.Argument(help="Match pattern, e.g. 'GET */api/v1/user/*' or 're:...'.")],
    body: Annotated[str | None, typer.Option("--body", help="Response body text or @filepath.")] = None,
    body_json: Annotated[str | None, typer.Option("--body-json", help="Response JSON string or @filepath.")] = None,
    patch: Annotated[list[str] | None, typer.Option("--patch", help="Patch expression, e.g. '.data.vip = true'.")] = None,
    merge: Annotated[str | None, typer.Option("--merge", help="JSON Merge Patch object or @filepath.")] = None,
    status_code: Annotated[int | None, typer.Option("--status", help="HTTP status code.")] = None,
    header: Annotated[list[str] | None, typer.Option("--header", "-H", help="Response header 'K: V'.")] = None,
    match_query: Annotated[list[str] | None, typer.Option("--match-query", help="Match query param 'k=v'.")] = None,
    match_header: Annotated[list[str] | None, typer.Option("--match-header", help="Match request header 'K: V'.")] = None,
    match_body: Annotated[str | None, typer.Option("--match-body", help="Match request body substring / glob / re:.")] = None,
    match_body_json: Annotated[
        list[str] | None, typer.Option("--match-body-json", help="Match request JSON field '.op=GetUser' (repeatable).")
    ] = None,
    url_regex: Annotated[str | None, typer.Option("--url-regex", help="Additional regex match on full URL.")] = None,
    map_remote: Annotated[str | None, typer.Option("--map-remote", help="Forward request to target URL, e.g. http://127.0.0.1:3000.")] = None,
    map_local: Annotated[str | None, typer.Option("--map-local", help="Serve a local file or directory, e.g. ./dist/app.js or ./dist.")] = None,
    strip_prefix: Annotated[str | None, typer.Option("--strip-prefix", help="Path prefix to strip for --map-remote or --map-local.")] = None,
    preserve_host: Annotated[bool, typer.Option("--preserve-host", help="Keep original Host header for --map-remote.")] = False,
    fallback_to_remote: Annotated[
        bool, typer.Option("--fallback-to-remote", help="For --map-local directory: fall back to upstream if local file is missing.")
    ] = False,
    req_header: Annotated[list[str] | None, typer.Option("--req-header", help="Set/rewrite upstream request header 'K: V'.")] = None,
    del_req_header: Annotated[list[str] | None, typer.Option("--del-req-header", help="Remove upstream request header.")] = None,
    req_query: Annotated[list[str] | None, typer.Option("--req-query", help="Set/rewrite upstream query param 'k=v'.")] = None,
    del_req_query: Annotated[list[str] | None, typer.Option("--del-req-query", help="Remove upstream query param.")] = None,
    req_patch: Annotated[list[str] | None, typer.Option("--req-patch", help="Patch upstream request JSON body.")] = None,
    req_merge: Annotated[str | None, typer.Option("--req-merge", help="Merge patch upstream request JSON body.")] = None,
    req_body: Annotated[str | None, typer.Option("--req-body", help="Replace upstream request body text or @file.")] = None,
    req_body_json: Annotated[str | None, typer.Option("--req-body-json", help="Replace upstream request JSON body.")] = None,
    ws_mode: Annotated[str | None, typer.Option("--ws-mode", help="WebSocket mock mode: replace | patch | drop.")] = None,
    ws_direction: Annotated[str | None, typer.Option("--ws-direction", help="WebSocket direction: client | server | *.")] = None,
    ws_contains: Annotated[str | None, typer.Option("--ws-contains", help="Match WebSocket message content.")] = None,
    delay: Annotated[int | None, typer.Option("--delay", help="Response/request delay in milliseconds.")] = None,
    fault: Annotated[str | None, typer.Option("--fault", help="Fault type: delay, timeout, reset.")] = None,
    times: Annotated[int | None, typer.Option("--times", help="Max number of hits before expiring.")] = None,
    ttl: Annotated[str, typer.Option("--ttl", help="Time-to-live (e.g. 10m, 30m, 0 for permanent).")] = config.DEFAULT_TTL,
    priority: Annotated[int, typer.Option("--priority", help="Higher priority matches first.")] = 0,
    name: Annotated[str | None, typer.Option("--name", help="Optional label for this rule.")] = None,
    group: Annotated[str | None, typer.Option("--group", "-g", help="Optional group name for batch management.")] = None,
    session: Annotated[str | None, typer.Option("--session", "-s", help="Optional session scope.")] = None,
    disabled: Annotated[bool, typer.Option("--disabled", help="Create the rule in disabled state.")] = False,
    verbose: Annotated[bool, typer.Option("--verbose", "-v", help="Include full action/body in JSON output.")] = False,
):
    """Add a mock / rewrite / map-remote / map-local / WebSocket rule."""
    def _do():
        b = read_at(body) if body is not None else None
        bj = parse_json_arg(body_json, "--body-json") if body_json is not None else None
        mg = parse_json_arg(merge, "--merge") if merge is not None else None
        rb = read_at(req_body) if req_body is not None else None
        rbj = parse_json_arg(req_body_json, "--req-body-json") if req_body_json is not None else None
        rmg = parse_json_arg(req_merge, "--req-merge") if req_merge is not None else None
        ml = str(Path(map_local).expanduser().resolve()) if map_local else None
        payload = build_rule(
            spec,
            body=b,
            body_json=bj,
            patch=patch,
            merge=mg,
            status=status_code,
            headers=parse_kv(header, ":", "--header"),
            delay_ms=delay,
            fault=fault,
            map_remote=map_remote,
            map_local=ml,
            strip_prefix=strip_prefix,
            preserve_host=preserve_host,
            fallback_to_remote=fallback_to_remote,
            req_headers=parse_kv(req_header, ":", "--req-header") or None,
            del_req_headers=del_req_header,
            req_query=parse_kv(req_query, "=", "--req-query") or None,
            del_req_query=del_req_query,
            req_patch=req_patch,
            req_merge=rmg,
            req_body=rb,
            req_body_json=rbj,
            ws_mode=ws_mode,
            ws_direction=ws_direction,
            ws_contains=ws_contains,
            times=times,
            ttl=ttl,
            priority=priority,
            name=name,
            group=group,
            session=session,
            enabled=not disabled,
            match_query=parse_kv(match_query, "=", "--match-query"),
            match_header=parse_kv(match_header, ":", "--match-header"),
            match_body=match_body,
            match_body_json=parse_match_json_kv(match_body_json) or None,
            url_regex=url_regex,
        )
        return _client().post("/api/v1/rules", payload, params={"compact": "1"} if not verbose else None)

    rule = _run(_do)
    out.emit(rule, lambda r: f"Created rule {r['id']} ({r['status']}): {r['match_spec']} -> {r['summary']}")


@mock_app.command("update")
def mock_update(
    rule_id: Annotated[str, typer.Argument(help="Rule ID to update, e.g. m1.")],
    name: Annotated[str | None, typer.Option("--name")] = None,
    group: Annotated[str | None, typer.Option("--group", "-g")] = None,
    session: Annotated[str | None, typer.Option("--session", "-s")] = None,
    priority: Annotated[int | None, typer.Option("--priority")] = None,
    times: Annotated[int | None, typer.Option("--times")] = None,
    ttl: Annotated[str | None, typer.Option("--ttl")] = None,
    enabled: Annotated[bool | None, typer.Option("--enabled/--disabled")] = None,
    reset_hits: Annotated[bool, typer.Option("--reset-hits", help="Reset hit counter to 0.")] = False,
):
    """Update metadata, TTL, priority, or hit counter of an existing rule."""
    payload: dict[str, Any] = {}
    if name is not None:
        payload["name"] = name
    if group is not None:
        payload["group"] = group
    if session is not None:
        payload["session"] = session
    if priority is not None:
        payload["priority"] = priority
    if times is not None:
        payload["times"] = times
    if ttl is not None:
        payload["ttl"] = ttl
    if enabled is not None:
        payload["enabled"] = enabled
    if reset_hits:
        payload["reset_hits"] = True
    if not payload:
        out.fail(SpiderError("INVALID_ARGS", "provide at least one field to update"))
    r = _run(lambda: _client().patch(f"/api/v1/rules/{rule_id}", payload))
    out.emit(out.compact_rule(r), lambda d: f"Updated rule {d['id']} ({d['status']}).")


@mock_app.command("from-flow")
def mock_from_flow(
    flow_id: Annotated[str, typer.Argument(help="Existing flow ID to turn into a mock rule.")],
    patch: Annotated[list[str] | None, typer.Option("--patch", help="Patch expression(s) instead of full replace.")] = None,
    merge: Annotated[str | None, typer.Option("--merge", help="JSON Merge Patch object or @filepath.")] = None,
    status_code: Annotated[int | None, typer.Option("--status", help="Override HTTP status code.")] = None,
    delay: Annotated[int | None, typer.Option("--delay", help="Delay in ms.")] = None,
    times: Annotated[int | None, typer.Option("--times", help="Max hits.")] = None,
    ttl: Annotated[str, typer.Option("--ttl", help="TTL (e.g. 30m, 0 for permanent).")] = config.DEFAULT_TTL,
    priority: Annotated[int, typer.Option("--priority")] = 0,
    name: Annotated[str | None, typer.Option("--name")] = None,
    group: Annotated[str | None, typer.Option("--group", "-g", help="Optional group name.")] = None,
    session: Annotated[str | None, typer.Option("--session", "-s")] = None,
    disabled: Annotated[bool, typer.Option("--disabled", help="Create in disabled state.")] = False,
    with_query: Annotated[bool, typer.Option("--with-query", help="Include query string in URL match.")] = False,
    verbose: Annotated[bool, typer.Option("--verbose", "-v", help="Include full action/body in JSON output.")] = False,
):
    """Create a mock rule based on an already captured flow."""
    def _do():
        payload: dict[str, Any] = {
            "patch": patch or [],
            "status": status_code,
            "delay_ms": delay,
            "times": times,
            "ttl": ttl,
            "priority": priority,
            "name": name,
            "group": group,
            "session": session,
            "enabled": not disabled,
            "with_query": with_query,
        }
        if merge is not None:
            payload["merge"] = parse_json_arg(merge, "--merge")
        r = _client().post(f"/api/v1/rules/from-flow/{flow_id}", payload)
        return r if verbose else out.compact_rule(r)

    rule = _run(_do)
    out.emit(rule, lambda r: f"Created rule {r['id']} from {flow_id}: {r['match_spec']} -> {r['summary']}")


@mock_app.command("list")
def mock_list(
    status_filter: Annotated[str | None, typer.Option("--status", help="Filter: active, disabled, expired, exhausted.")] = None,
    group: Annotated[str | None, typer.Option("--group", "-g", help="Filter by group name.")] = None,
    session: Annotated[str | None, typer.Option("--session", "-s", help="Filter by session.")] = None,
    verbose: Annotated[bool, typer.Option("--verbose", "-v", help="Include full action/body in JSON output.")] = False,
):
    """List mock rules (compact summaries by default; use --verbose for full body)."""
    params = {"status": status_filter, "group": group, "session": session, "compact": None if verbose else "1"}
    data = _run(lambda: _client().get("/api/v1/rules", params=params))
    out.emit(data, out.rules_table)


@mock_app.command("show")
def mock_show(rule_id: Annotated[str, typer.Argument(help="Rule ID, e.g. m1.")]):
    """Show full details (including action body) of a mock rule."""
    data = _run(lambda: _client().get(f"/api/v1/rules/{rule_id}"))
    out.emit(data)


@mock_app.command("rm")
def mock_rm(
    rule_ids: Annotated[list[str] | None, typer.Argument(help="One or more rule IDs to delete.")] = None,
    all_rules: Annotated[bool, typer.Option("--all", help="Delete all mock rules.")] = False,
    group: Annotated[str | None, typer.Option("--group", "-g", help="Delete all rules in a group.")] = None,
    session: Annotated[str | None, typer.Option("--session", "-s", help="Delete all rules in a session.")] = None,
    verbose: Annotated[bool, typer.Option("--verbose", "-v", help="Include full deleted rule in output.")] = False,
):
    """Delete one or more mock rules, a group, a session, or all rules."""
    if all_rules or group or session:
        data = _run(lambda: _client().delete("/api/v1/rules", params={"group": group, "session": session}))
        out.emit(data, lambda d: f"Deleted {d['deleted']} rules.")
        return
    if not rule_ids:
        out.fail(SpiderError("INVALID_ARGS", "provide rule ID(s), --group, --session, or --all"))
    if len(rule_ids) == 1:
        r = _run(lambda: _client().delete(f"/api/v1/rules/{rule_ids[0]}"))
        data = r if verbose else out.compact_rule(r)
        out.emit(data, lambda d: f"Deleted rule {d['id']}.")
        return
    data = _run(lambda: _client().post("/api/v1/rules/batch", {"op": "delete", "ids": rule_ids}))
    out.emit(data, lambda d: f"Deleted {d['deleted']} rules: {', '.join(d['ids'])}.")


@mock_app.command("enable")
def mock_enable(
    rule_ids: Annotated[list[str] | None, typer.Argument(help="One or more rule IDs to enable.")] = None,
    all_rules: Annotated[bool, typer.Option("--all", help="Enable all mock rules.")] = False,
    group: Annotated[str | None, typer.Option("--group", "-g", help="Enable all rules in a group.")] = None,
    session: Annotated[str | None, typer.Option("--session", "-s")] = None,
    verbose: Annotated[bool, typer.Option("--verbose", "-v", help="Include full rule body in output.")] = False,
):
    """Enable one or more mock rules, a group, a session, or all rules."""
    if all_rules or group or session:
        data = _run(lambda: _client().post("/api/v1/rules/batch", {"op": "enable", "group": group, "session": session}))
        out.emit(data, lambda d: f"Enabled {d['enabled']} rules.")
        return
    if not rule_ids:
        out.fail(SpiderError("INVALID_ARGS", "provide rule ID(s), --group, --session, or --all"))
    if len(rule_ids) == 1:
        r = _run(lambda: _client().patch(f"/api/v1/rules/{rule_ids[0]}", {"enabled": True}))
        data = r if verbose else out.compact_rule(r)
        out.emit(data, lambda d: f"Enabled rule {d['id']} ({d['status']}).")
        return
    data = _run(lambda: _client().post("/api/v1/rules/batch", {"op": "enable", "ids": rule_ids}))
    out.emit(data, lambda d: f"Enabled {d['enabled']} rules: {', '.join(d['ids'])}.")


@mock_app.command("disable")
def mock_disable(
    rule_ids: Annotated[list[str] | None, typer.Argument(help="One or more rule IDs to disable.")] = None,
    all_rules: Annotated[bool, typer.Option("--all", help="Disable all mock rules.")] = False,
    group: Annotated[str | None, typer.Option("--group", "-g", help="Disable all rules in a group.")] = None,
    session: Annotated[str | None, typer.Option("--session", "-s")] = None,
    verbose: Annotated[bool, typer.Option("--verbose", "-v", help="Include full rule body in output.")] = False,
):
    """Disable one or more mock rules, a group, a session, or all rules."""
    if all_rules or group or session:
        data = _run(lambda: _client().post("/api/v1/rules/batch", {"op": "disable", "group": group, "session": session}))
        out.emit(data, lambda d: f"Disabled {d['disabled']} rules.")
        return
    if not rule_ids:
        out.fail(SpiderError("INVALID_ARGS", "provide rule ID(s), --group, --session, or --all"))
    if len(rule_ids) == 1:
        r = _run(lambda: _client().patch(f"/api/v1/rules/{rule_ids[0]}", {"enabled": False}))
        data = r if verbose else out.compact_rule(r)
        out.emit(data, lambda d: f"Disabled rule {d['id']}.")
        return
    data = _run(lambda: _client().post("/api/v1/rules/batch", {"op": "disable", "ids": rule_ids}))
    out.emit(data, lambda d: f"Disabled {d['disabled']} rules: {', '.join(d['ids'])}.")


@mock_app.command("solo")
def mock_solo(
    rule_id: Annotated[str, typer.Argument(help="Rule ID to enable exclusively.")],
    all_rules: Annotated[
        bool, typer.Option("--all", help="Disable all other rules instead of only same group / same URL.")
    ] = False,
):
    """Enable a single rule and auto-disable competing rules (same group or URL, or --all)."""
    data = _run(lambda: _client().post(f"/api/v1/rules/{rule_id}/solo", {"all": all_rules}))
    out.emit(
        data,
        lambda d: f"Solo {d['rule']['id']} ({d['rule']['status']}); disabled {len(d['disabled'])} rule(s): {', '.join(d['disabled']) or '-'}",
    )


@mock_app.command("wait")
def mock_wait(
    rule_id: Annotated[str, typer.Argument(help="Rule ID to wait for, e.g. m1.")],
    timeout: Annotated[float, typer.Option("--timeout", "-t", help="Timeout in seconds.")] = 30.0,
    since: Annotated[str | None, typer.Option("--since", help="Also match recent flows from last duration.")] = None,
):
    """Block until a rule is hit by a request and return the matched flow (exit code 4 on timeout)."""
    payload = {"rule": rule_id, "timeout": timeout, "since": since}
    data = _run(lambda: _client().post("/api/v1/flows/wait", payload, timeout=timeout + 5))
    out.emit(
        data,
        lambda d: f"Hit {rule_id} -> {d['flow']['id']} {d['flow']['method']} {d['flow']['status']} ({d['flow']['ms']}ms) {d['flow']['url']}",
    )


@mock_app.command("hits")
def mock_hits(rule_id: Annotated[str, typer.Argument()]):
    """Show hit count and matched flow IDs for a rule."""
    data = _run(lambda: _client().get(f"/api/v1/rules/{rule_id}/hits"))
    out.emit(data, lambda d: f"{d['id']}: {d['hits']} hits ({d['status']}), flows: {', '.join(d['flows']) or '-'}")


@mock_app.command("load")
def mock_load(
    file: Annotated[Path, typer.Argument(help="YAML rules file (run `spider mock schema` to see the format).")],
    group: Annotated[str | None, typer.Option("--group", "-g", help="Default group for rules without one.")] = None,
    session: Annotated[str | None, typer.Option("--session", "-s")] = None,
    disabled: Annotated[bool, typer.Option("--disabled", help="Force all loaded rules to start disabled.")] = False,
):
    """Batch-load mock rules from a YAML file in a single API call."""
    def _do():
        try:
            text = file.read_text()
        except OSError as e:
            raise SpiderError("INVALID_ARGS", f"cannot read {file}: {e}") from e
        items = rules_from_yaml(text, file.parent)
        if disabled:
            items = [{**r, "enabled": False} for r in items]
        res = _client().post(
            "/api/v1/rules/batch",
            {"op": "create", "group": group, "session": session, "source": "file", "rules": items},
        )
        return {"loaded": res["created"], "items": res["items"]}

    data = _run(_do)
    out.emit(data, lambda d: f"Loaded {d['loaded']} rules from {file}.")


@mock_app.command("dump")
def mock_dump(
    output_file: Annotated[Path | None, typer.Option("-o", "--output", help="Write YAML to file.")] = None,
    group: Annotated[str | None, typer.Option("--group", "-g", help="Only dump rules in this group.")] = None,
    session: Annotated[str | None, typer.Option("--session", "-s")] = None,
):
    """Export current mock rules as YAML."""
    data = _run(lambda: _client().get("/api/v1/rules", params={"group": group, "session": session}))
    doc = {"rules": [rule_to_yaml_obj(r) for r in data["items"]]}
    text = yaml.safe_dump(doc, sort_keys=False, allow_unicode=True)
    if output_file:
        output_file.write_text(text)
        out.emit(
            {"exported": str(output_file), "count": len(doc["rules"])},
            lambda d: f"Exported {d['count']} rules to {d['exported']}",
        )
    else:
        print(text, end="")


@mock_app.command("vcr")
def mock_vcr(
    flow_id: Annotated[str, typer.Argument(help="Captured flow ID (e.g. an LLM API call) to save as a VCR replay mock.")],
    name: Annotated[str | None, typer.Option("--name", "-n")] = None,
    group: Annotated[str | None, typer.Option("--group", "-g")] = None,
    ttl: Annotated[str, typer.Option("--ttl", help="Rule TTL (default 0 = permanent).")] = "0",
    session: Annotated[str | None, typer.Option("--session", "-s")] = None,
):
    """Record a deterministic VCR replay mock rule from a captured HTTP or LLM (JSON/SSE) flow."""
    payload = {k: v for k, v in {"name": name, "group": group, "ttl": ttl, "session": session}.items() if v is not None}
    data = _run(lambda: _client().post(f"/api/v1/rules/vcr-from-flow/{flow_id}", payload))
    out.emit(data, lambda d: f"Created VCR mock {d['id']} ({d.get('name') or d['match_spec']})")


@mock_app.command("schema")
def mock_schema():
    """Print the YAML rules schema/example and Control API endpoints."""
    info = {
        "yaml_example": YAML_SCHEMA_EXAMPLE,
        "api": {
            "base_url": "http://127.0.0.1:9999",
            "auth": "Authorization: Bearer <~/.spider/token>",
            "endpoints": [
                "GET/PATCH /api/v1/settings",
                "GET/POST/DELETE /api/v1/marks",
                "GET/POST/DELETE /api/v1/baseline",
                "POST /api/v1/assert",
                "GET /api/v1/flows/diff?a=f1&b=f2",
                "POST /api/v1/flows/{id}/replay",
                "GET /api/v1/flows/{id}/curl",
                "GET /api/v1/flows/{id}/ws",
                "GET/POST /api/v1/flows/export.har | import.har",
                "GET  /api/v1/rules?group=&status=&session=&compact=1",
                "POST /api/v1/rules?compact=1",
                "POST /api/v1/rules/batch  (op: create|enable|disable|delete)",
                "POST /api/v1/rules/{id}/solo  ({all: false})",
                "POST /api/v1/flows/wait  ({rule: 'm1', match: 'GET */foo', timeout: 10})",
            ],
        },
    }
    out.emit(info, lambda d: d["yaml_example"])


@flows_app.command("compose")
def flows_compose(
    url: Annotated[str | None, typer.Argument(help="Target URL (or omit if using --curl).")] = None,
    method: Annotated[str, typer.Option("--method", "-X", help="HTTP method.")] = "GET",
    header: Annotated[list[str] | None, typer.Option("--header", "-H", help="Header 'K: V' (repeatable).")] = None,
    body: Annotated[str | None, typer.Option("--body", help="Body string or @file.")] = None,
    body_json: Annotated[str | None, typer.Option("--body-json", help="JSON body string or @file.")] = None,
    curl_cmd: Annotated[str | None, typer.Option("--curl", help="Import and send a cURL command.")] = None,
    session: Annotated[str | None, typer.Option("--session", "-s")] = None,
):
    """Compose and send a new HTTP/HTTPS request through Spider."""
    payload: dict[str, Any] = {}
    if curl_cmd:
        payload["curl"] = curl_cmd
    if url:
        payload["url"] = url
        payload["method"] = method.upper()
    if header:
        payload["headers"] = parse_kv(header)
    if body is not None:
        payload["body"] = read_at(body)
    if body_json is not None:
        payload["body_json"] = parse_json_arg(body_json)
    if session:
        payload["session"] = session
    data = _run(lambda: _client().post("/api/v1/flows/compose", payload, timeout=35))
    out.emit(
        data,
        lambda d: f"Composed -> HTTP {d['status']} ({d['size']}B)"
        + (f" [flow {d['flow']['id']}]" if d.get("flow") else ""),
    )


@flows_app.command("codegen")
def flows_codegen(
    flow_id: Annotated[str, typer.Argument(help="Flow ID, e.g. f12.")],
    lang: Annotated[str, typer.Option("--lang", "-l", help="Target language: curl, python_httpx, python_requests, js_fetch, node_axios, go, swift, kotlin, rust, http_raw.")] = "python_httpx",
):
    """Generate code snippet for a captured flow in 10+ languages."""
    data = _run(lambda: _client().get(f"/api/v1/flows/{flow_id}/codegen", params={"lang": lang}))
    out.emit(data, lambda d: d["code"])


@flows_app.command("export-openapi")
def flows_export_openapi(
    output_file: Annotated[Path | None, typer.Option("-o", "--output", help="Write OpenAPI 3.0 YAML/JSON to file.")] = None,
    fmt: Annotated[str, typer.Option("--format", help="yaml or json")] = "yaml",
    host: Annotated[str | None, typer.Option("--host")] = None,
    session: Annotated[str | None, typer.Option("--session", "-s")] = None,
    title: Annotated[str, typer.Option("--title")] = "Spider Captured API",
):
    """Export captured flows as an OpenAPI 3.0 specification."""
    text = _run(
        lambda: _client().get_text(
            "/api/v1/flows/export.openapi",
            params={"format": fmt, "host": host, "session": session, "title": title},
        )
    )
    if output_file:
        output_file.write_text(text)
        out.emit({"exported": str(output_file), "format": fmt}, lambda d: f"Exported OpenAPI ({d['format']}) to {d['exported']}")
    else:
        print(text, end="")


# ---------------------------------------------------------------- breakpoints
@bp_app.command("add")
def bp_add(
    match: Annotated[str, typer.Argument(help="Match pattern, e.g. 'POST */api/orders'.")],
    on_request: Annotated[bool, typer.Option("--request/--no-request", help="Pause on request.")] = True,
    on_response: Annotated[bool, typer.Option("--response/--no-response", help="Pause on response.")] = False,
    name: Annotated[str | None, typer.Option("--name", "-n")] = None,
):
    """Create a breakpoint rule."""
    data = _run(
        lambda: _client().post(
            "/api/v1/breakpoints",
            {"match": match, "on_request": on_request, "on_response": on_response, "name": name},
        )
    )
    out.emit(data, lambda d: f"Created breakpoint {d['id']}: {d['match_spec']} (req={d['on_request']}, resp={d['on_response']})")


@bp_app.command("list")
def bp_list():
    """List breakpoint rules."""
    data = _run(lambda: _client().get("/api/v1/breakpoints"))
    out.emit(
        data,
        lambda d: out.table(
            [[r["id"], "ON" if r["enabled"] else "OFF", r["match_spec"], f"req={r['on_request']} resp={r['on_response']}", r["hits"]] for r in d["items"]],
            ["ID", "STATE", "MATCH", "PHASES", "HITS"],
        ),
    )


@bp_app.command("pending")
def bp_pending():
    """List currently paused flows waiting at a breakpoint."""
    data = _run(lambda: _client().get("/api/v1/breakpoints/pending"))
    out.emit(
        data,
        lambda d: out.table(
            [[p["id"], p["breakpoint_id"], p["phase"], p["request"]["method"], p["request"]["url"]] for p in d["items"]],
            ["PENDING_ID", "BP_ID", "PHASE", "METHOD", "URL"],
        )
        if d["items"]
        else "No pending breakpoints.",
    )


@bp_app.command("resolve")
def bp_resolve(
    pending_id: Annotated[str, typer.Argument(help="Pending breakpoint ID, e.g. p1.")],
    action: Annotated[str, typer.Option("--action", "-a", help="continue | original | drop | abort")] = "continue",
    status_code: Annotated[int | None, typer.Option("--status")] = None,
    body: Annotated[str | None, typer.Option("--body")] = None,
    body_json: Annotated[str | None, typer.Option("--body-json")] = None,
    header: Annotated[list[str] | None, typer.Option("--header", "-H")] = None,
):
    """Resume, edit, drop, or abort a paused flow at a breakpoint."""
    payload: dict[str, Any] = {"action": action}
    if status_code is not None:
        payload["status"] = status_code
    if body is not None:
        payload["body"] = read_at(body)
    if body_json is not None:
        payload["body_json"] = parse_json_arg(body_json)
    if header:
        payload["headers"] = parse_kv(header)
    data = _run(lambda: _client().post(f"/api/v1/breakpoints/pending/{pending_id}/resolve", payload))
    out.emit(data, lambda d: f"Resolved {d['id']} ({d['action']}).")


@bp_app.command("rm")
def bp_rm(bp_id: Annotated[str, typer.Argument(help="Breakpoint ID, e.g. bp1.")]):
    """Delete a breakpoint rule."""
    data = _run(lambda: _client().delete(f"/api/v1/breakpoints/{bp_id}"))
    out.emit(data, lambda d: f"Deleted breakpoint {d['id']}.")


# ---------------------------------------------------------------- scripts
@script_app.command("add")
def script_add(
    match: Annotated[str, typer.Argument(help="Match pattern, e.g. '*://api.example.com/*'.")],
    file: Annotated[Path | None, typer.Option("--file", "-f", help="Path to Python script file.")] = None,
    code: Annotated[str | None, typer.Option("--code", "-c", help="Inline Python code.")] = None,
    name: Annotated[str | None, typer.Option("--name", "-n")] = None,
    lang: Annotated[str, typer.Option("--lang", help="Script language (default: python).")] = "python",
):
    """Create a programmable script rule."""
    src_code = file.read_text() if file else (code or "")
    if not src_code.strip():
        out.fail(SpiderError("INVALID_ARGS", "provide --file or --code"))
    data = _run(
        lambda: _client().post("/api/v1/scripts", {"match": match, "code": src_code, "name": name, "lang": lang})
    )
    out.emit(data, lambda d: f"Created script {d['id']} ({d['name']}) hooks={d.get('detected_hooks')}")


@script_app.command("list")
def script_list():
    """List scripts."""
    data = _run(lambda: _client().get("/api/v1/scripts"))
    out.emit(
        data,
        lambda d: out.table(
            [[s["id"], "ON" if s["enabled"] else "OFF", s["name"], s["lang"], s["match_spec"], ",".join(s.get("detected_hooks") or []), s["hits"]] for s in d["items"]],
            ["ID", "STATE", "NAME", "LANG", "MATCH", "HOOKS", "HITS"],
        ),
    )


@script_app.command("logs")
def script_logs(
    script_id: Annotated[str | None, typer.Option("--script", "-s")] = None,
    limit: Annotated[int, typer.Option("--limit", "-n")] = 50,
):
    """Show script console logs."""
    data = _run(lambda: _client().get("/api/v1/scripts/logs", params={"script_id": script_id, "limit": limit}))
    out.emit(
        data,
        lambda d: "\n".join(f"[{x['script_id']}] {x['level'].upper()}: {x['message']}" for x in d["items"])
        or "No script logs.",
    )


@script_app.command("rm")
def script_rm(script_id: Annotated[str, typer.Argument(help="Script ID, e.g. s1.")]):
    """Delete a script."""
    data = _run(lambda: _client().delete(f"/api/v1/scripts/{script_id}"))
    out.emit(data, lambda d: f"Deleted script {d['id']}.")


def _hoist_global_flags(argv: list[str]) -> list[str]:
    """Allow --json / --table anywhere on the command line (before or after subcommands)."""
    hoisted: list[str] = []
    rest: list[str] = []
    after_sep = False
    for tok in argv:
        if tok == "--":
            after_sep = True
            rest.append(tok)
        elif not after_sep and tok in ("--json", "--table"):
            hoisted.append(tok)
        else:
            rest.append(tok)
    return hoisted + rest


def main() -> None:
    if "--help" in sys.argv and "--json" in sys.argv:
        cmd = typer.main.get_command(app)
        print(json.dumps({"version": __version__, "cli": _help_schema(cmd)}, ensure_ascii=False, indent=2))
        return
    sys.argv = [sys.argv[0], *_hoist_global_flags(sys.argv[1:])]
    app()


if __name__ == "__main__":
    main()
