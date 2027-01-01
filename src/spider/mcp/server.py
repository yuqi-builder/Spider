"""MCP server (stdio) for Spider: 20 high-cohesion tools + automatic headless daemon bootstrap."""

from __future__ import annotations

import argparse
import atexit
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer

from .. import config
from ..cli.client import Client, SpiderError
from ..rulebuild import YAML_SCHEMA_EXAMPLE, build_rule

mcp = MCPServer("spider")

# Headless auto-start state
_AUTO_START = os.environ.get("SPIDER_MCP_AUTO_START", "1").lower() not in ("0", "false", "no")
_OWNED_DAEMON_PID: int | None = None


def _cli() -> Client:
    return Client(client_name="mcp")


def _dump(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False)


def _start_headless_daemon(
    *,
    port: int = config.DEFAULT_PROXY_PORT,
    api_port: int = config.DEFAULT_API_PORT,
    listen_host: str = config.DEFAULT_HOST,
) -> dict[str, Any]:
    """Start Spider daemon headlessly (no UI window, no cert portal) and wait until ready."""
    global _OWNED_DAEMON_PID
    # Already running?
    try:
        st = _cli().get("/api/v1/status", timeout=1.5)
        st["already_running"] = True
        return st
    except SpiderError:
        pass

    cmd = [
        sys.executable,
        "-m",
        "spider.daemon.main",
        "--port",
        str(port),
        "--api-port",
        str(api_port),
        "--listen-host",
        listen_host,
        "--cert-port",
        "0",
    ]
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

    api_url = os.environ.get("SPIDER_API_URL") or f"http://127.0.0.1:{api_port}"
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise SpiderError(
                "START_FAILED",
                f"spider headless daemon exited early (code {proc.returncode})",
                f"check {config.log_path()}",
            )
        try:
            st = Client(url=api_url, client_name="mcp").get("/api/v1/status", timeout=1.5)
            _OWNED_DAEMON_PID = proc.pid
            st["auto_started"] = True
            return st
        except SpiderError:
            time.sleep(0.15)
    raise SpiderError("TIMEOUT", "timed out waiting for Spider headless daemon to start")


def _stop_daemon() -> dict[str, Any]:
    global _OWNED_DAEMON_PID
    try:
        res = _cli().post("/api/v1/shutdown", {}, timeout=2.0)
        _OWNED_DAEMON_PID = None
        return res
    except SpiderError:
        if _OWNED_DAEMON_PID:
            try:
                os.kill(_OWNED_DAEMON_PID, signal.SIGTERM)
            except OSError:
                pass
            _OWNED_DAEMON_PID = None
            return {"shutting_down": True}
        return {"shutting_down": False, "reason": "not running"}


def _cleanup_owned_daemon() -> None:
    if _OWNED_DAEMON_PID and os.environ.get("SPIDER_MCP_KEEP_ALIVE", "0") not in ("1", "true"):
        _stop_daemon()


atexit.register(_cleanup_owned_daemon)


def _call(fn, *, auto_start: bool = True) -> str:
    try:
        return _dump(fn())
    except SpiderError as e:
        if auto_start and _AUTO_START and e.code == "DAEMON_NOT_RUNNING":
            try:
                _start_headless_daemon()
                return _dump(fn())
            except SpiderError as e2:
                return _dump(e2.to_dict())
        return _dump(e.to_dict())


# ---------------------------------------------------------------- Resources (3)
@mcp.resource("spider://status")
def res_status() -> str:
    """Live Spider daemon status, ports, recording state, sessions, and active rules count."""
    return _call(lambda: _cli().get("/api/v1/status"))


@mcp.resource("spider://rules/active")
def res_active_rules() -> str:
    """Compact list of currently active mock/rewrite/map-remote rules."""
    return _call(lambda: _cli().get("/api/v1/rules", params={"status": "active", "compact": "1"}))


@mcp.resource("spider://schema/yaml")
def res_yaml_schema() -> str:
    """YAML rule specification and examples for batch loading."""
    return YAML_SCHEMA_EXAMPLE


# ==============================================================================
# 20 HIGH-COHESION MCP TOOLS (Covering 100% of Spider capabilities)
# ==============================================================================


# 1. Daemon lifecycle, setup, exec_env, upstream detect, sysproxy, cert, simulators & ADB
@mcp.tool()
def spider_daemon(
    action: str = "status",
    enabled: bool | None = None,
    port: int = config.DEFAULT_PROXY_PORT,
    api_port: int = config.DEFAULT_API_PORT,
    listen_host: str = config.DEFAULT_HOST,
    serial: str | None = None,
    udid: str = "booted",
) -> str:
    """Control Spider daemon, environment setup, and device/system proxy integration.

    Actions:
    - `status`: daemon status, ports, counts, recording state (auto-starts headless if not running)
    - `start`: explicitly launch Spider headlessly
    - `stop`: gracefully shut down Spider daemon
    - `setup`: get LAN IP, CA cert path, `exec_env` (for Node/Python/Go/cURL), ADB devices & booted iOS Simulators
    - `detect_upstream`: auto-detect local Clash/Mihomo/Surge/V2Ray/OS proxy URLs
    - `sysproxy`: toggle OS system proxy (`enabled=True|False`)
    - `lan`: hot-rebind proxy between `0.0.0.0` and `127.0.0.1` (`enabled=True|False`)
    - `cert_install`: install & trust CA cert on macOS/Windows
    - `ios_sim_cert`: install CA cert into a booted macOS iOS Simulator (`udid`)
    - `adb_push_cert` / `adb_reverse`: push cert or toggle USB reverse proxy on Android (`serial`, `enabled`)
    """
    act = (action or "status").lower()
    if act == "status":
        return _call(lambda: _cli().get("/api/v1/status"))
    if act == "start":
        try:
            return _dump(_start_headless_daemon(port=port, api_port=api_port, listen_host=listen_host))
        except SpiderError as e:
            return _dump(e.to_dict())
    if act == "stop":
        return _dump(_stop_daemon())
    if act == "setup":
        return _call(lambda: _cli().get("/api/v1/setup"))
    if act == "detect_upstream":
        return _call(lambda: _cli().get("/api/v1/setup/detect-upstream"))
    if act == "sysproxy":
        return _call(lambda: _cli().post("/api/v1/setup/sysproxy", {"enabled": bool(enabled)}))
    if act == "lan":
        return _call(lambda: _cli().post("/api/v1/setup/lan", {"enabled": bool(enabled)}))
    if act == "cert_install":
        return _call(lambda: _cli().post("/api/v1/setup/cert-install", {}))
    if act == "ios_sim_cert":
        return _call(lambda: _cli().post("/api/v1/setup/ios-sim/install-cert", {"udid": udid}))
    if act == "adb_push_cert":
        return _call(lambda: _cli().post("/api/v1/setup/adb/push-cert", {"serial": serial}))
    if act == "adb_reverse":
        return _call(lambda: _cli().post("/api/v1/setup/adb/reverse", {"serial": serial, "enabled": True if enabled is None else bool(enabled)}))
    return _dump({"error": {"code": "INVALID_ARGS", "message": f"unknown spider_daemon action: {action!r}"}})


# 2. Runtime settings (get / update)
@mcp.tool()
def spider_settings(
    action: str = "get",
    recording: bool | None = None,
    no_caching: bool | None = None,
    local_capture: bool | None = None,
    local_capture_apps: list[str] | None = None,
    socks_port: int | None = None,
    reverse_proxies: list[dict[str, Any]] | None = None,
    dns_spoofing: list[dict[str, Any]] | None = None,
    access_control: dict[str, Any] | None = None,
    throttle: dict[str, Any] | None = None,
    client_certs: str | None = None,
    tls_keylog_path: str | None = None,
    upstream_proxy: str | None = None,
    upstream_auth: str | None = None,
    upstream_bypass: list[str] | None = None,
    ssl_passthrough: list[str] | None = None,
    include_hosts: list[str] | None = None,
    exclude_hosts: list[str] | None = None,
    exclude_paths: list[str] | None = None,
    exclude_static: bool | None = None,
    max_flows: int | None = None,
    redact: bool | None = None,
    active_session: str | None = None,
) -> str:
    """Get or hot-update Spider runtime settings (`action`: 'get' | 'update').

    Supports recording, no_caching, upstream_proxy chaining, local_capture, socks_port,
    reverse_proxies, dns_spoofing, access_control, throttle, mTLS client_certs, tls_keylog_path,
    ssl_passthrough, filters, redact, and active_session.
    """
    if (action or "get").lower() == "get":
        return _call(lambda: _cli().get("/api/v1/settings"))
    patch = {
        k: v
        for k, v in {
            "recording": recording,
            "no_caching": no_caching,
            "local_capture": local_capture,
            "local_capture_apps": local_capture_apps,
            "socks_port": socks_port,
            "reverse_proxies": reverse_proxies,
            "dns_spoofing": dns_spoofing,
            "access_control": access_control,
            "throttle": throttle,
            "client_certs": client_certs,
            "tls_keylog_path": tls_keylog_path,
            "upstream_proxy": upstream_proxy,
            "upstream_auth": upstream_auth,
            "upstream_bypass": upstream_bypass,
            "ssl_passthrough": ssl_passthrough,
            "include_hosts": include_hosts,
            "exclude_hosts": exclude_hosts,
            "exclude_paths": exclude_paths,
            "exclude_static": exclude_static,
            "max_flows": max_flows,
            "redact": redact,
            "active_session": active_session,
        }.items()
        if v is not None
    }
    return _call(lambda: _cli().patch("/api/v1/settings", patch))


# 3. Flows list + full-text Body/Header/LLM search
@mcp.tool()
def flows_list(
    host: str | None = None,
    method: str | None = None,
    path: str | None = None,
    status: str | None = None,
    q: str | None = None,
    body_q: str | None = None,
    header_q: str | None = None,
    since: str | None = None,
    since_mark: str | None = None,
    between: str | None = None,
    exclude_baseline: bool = False,
    ws_only: bool = False,
    llm_only: bool = False,
    mocked: bool = False,
    rule: str | None = None,
    session: str | None = None,
    limit: int = 20,
) -> str:
    """List and search captured HTTP/HTTPS/WS/LLM flows (compact summaries to save tokens).

    Supports full-text or `re:` regex search in request/response bodies (`body_q`) and headers (`header_q`),
    filtering LLM/AI calls (`llm_only=True`), and isolating test actions via `since_mark`/`between` + `exclude_baseline=True`.
    """
    params = {
        "host": host,
        "method": method,
        "path": path,
        "status": status,
        "q": q,
        "body_q": body_q,
        "header_q": header_q,
        "since": since,
        "since_mark": since_mark,
        "between": between,
        "exclude_baseline": "1" if exclude_baseline else None,
        "ws_only": "1" if ws_only else None,
        "llm_only": "1" if llm_only else None,
        "mocked": "1" if mocked else None,
        "rule": rule,
        "session": session,
        "limit": limit,
    }
    return _call(lambda: _cli().get("/api/v1/flows", params=params))


# 4. Inspect single flow (with shape, path, GraphQL, Multipart, Cookies, LLM parsed chat)
@mcp.tool()
def flows_show(
    flow_id: str,
    path: str | None = None,
    shape: bool = False,
    headers: bool = False,
    body: bool = True,
    side: str = "resp",
    max_bytes: int = 4096,
    redact: bool | None = None,
    raw: bool = False,
) -> str:
    """Inspect a captured flow by ID (e.g. 'f12').

    Pass `shape=True` to inspect a large JSON payload's compact schema first, or `path` (e.g. '.data.user')
    to extract specific fields. LLM API calls automatically include a parsed `llm` summary (model, messages,
    reassembled SSE text/thinking/tool_calls, token usage & cost estimate).
    """
    params: dict[str, Any] = {
        "view": "shape" if shape else ("full" if (headers or body) else "summary"),
        "shape": "1" if shape else None,
        "headers": "1" if headers else None,
        "body": "1" if body else None,
        "side": side,
        "max_bytes": max_bytes,
        "path": path,
        "redact": "1" if redact is True else ("0" if redact is False else None),
        "raw": "1" if raw else None,
    }
    return _call(lambda: _cli().get(f"/api/v1/flows/{flow_id}", params=params))


# 5. Blocking wait for flow or rule hit
@mcp.tool()
def flows_wait(
    match: str | None = None,
    rule: str | None = None,
    timeout: float = 30.0,
    since: str | None = None,
    status: str | None = None,
    session: str | None = None,
    mocked: bool = False,
) -> str:
    """Block until a matching flow is captured (by `match` pattern or `rule` ID) or timeout."""
    payload = {
        "match": match,
        "rule": rule,
        "timeout": timeout,
        "since": since,
        "status": status,
        "session": session,
        "mocked": mocked,
    }
    return _call(lambda: _cli().post("/api/v1/flows/wait", payload, timeout=timeout + 5))


# 6. Flow Diff
@mcp.tool()
def flows_diff(flow_a: str, flow_b: str, redact: bool | None = None) -> str:
    """Compare metadata, headers, and JSON/text body differences between two captured flows."""
    params = {"a": flow_a, "b": flow_b, "redact": "1" if redact is True else None}
    return _call(lambda: _cli().get("/api/v1/flows/diff", params=params))


# 7. Replay / Edit & Replay
@mcp.tool()
def flows_replay(
    flow_id: str,
    method: str | None = None,
    url: str | None = None,
    headers: dict[str, str] | None = None,
    body: str | None = None,
    body_json: Any = None,
    session: str | None = None,
) -> str:
    """Replay a captured request through Spider proxy (optionally overriding method/url/headers/body)."""
    payload = {
        k: v
        for k, v in {
            "method": method,
            "url": url,
            "headers": headers,
            "body": body,
            "body_json": body_json,
            "session": session,
        }.items()
        if v is not None
    }
    return _call(lambda: _cli().post(f"/api/v1/flows/{flow_id}/replay", payload, timeout=35))


# 8. Compose new request (or import & send cURL)
@mcp.tool()
def flows_compose(
    url: str | None = None,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    body: str | None = None,
    body_json: Any = None,
    curl: str | None = None,
    session: str | None = None,
) -> str:
    """Compose and send a new HTTP/HTTPS request through Spider (supports URL/method/body or pasted `curl`)."""
    payload = {
        k: v
        for k, v in {
            "url": url,
            "method": method,
            "headers": headers,
            "body": body,
            "body_json": body_json,
            "curl": curl,
            "session": session,
        }.items()
        if v is not None
    }
    return _call(lambda: _cli().post("/api/v1/flows/compose", payload, timeout=35))


# 9. Multi-language Code Generator (includes cURL)
@mcp.tool()
def flows_codegen(flow_id: str, lang: str = "curl") -> str:
    """Generate runnable client code for a captured flow (`curl`, `python_httpx`, `python_requests`, `js_fetch`, `node_axios`, `go`, `swift`, `kotlin`, `rust`, `http_raw`)."""
    return _call(lambda: _cli().get(f"/api/v1/flows/{flow_id}/codegen", params={"lang": lang}))


# 10. HAR & OpenAPI 3.0 Import / Export
@mcp.tool()
def flows_export(
    action: str = "export_openapi",
    fmt: str = "yaml",
    host: str | None = None,
    session: str | None = None,
    title: str = "Spider Captured API",
    har_json: dict[str, Any] | str | None = None,
) -> str:
    """Export captured traffic as OpenAPI 3.0 or HAR 1.2, or import a HAR archive for analysis.

    Actions:
    - `export_openapi`: infer OpenAPI 3.0.3 spec (`fmt`: 'yaml' | 'json')
    - `export_har`: export HAR 1.2 JSON
    - `import_har`: import a HAR 1.2 JSON dict or string (`har_json`, optional `session`)
    """
    act = (action or "export_openapi").lower()
    if act == "export_openapi":
        def _do():
            return _cli().get_text(
                "/api/v1/flows/export.openapi",
                params={"host": host, "session": session, "title": title, "format": fmt},
            )
        try:
            return _do()
        except SpiderError as e:
            if _AUTO_START and e.code == "DAEMON_NOT_RUNNING":
                try:
                    _start_headless_daemon()
                    return _do()
                except SpiderError as e2:
                    return _dump(e2.to_dict())
            return _dump(e.to_dict())
    if act == "export_har":
        return _call(lambda: _cli().get("/api/v1/flows/export.har", params={"host": host, "session": session}))
    if act == "import_har":
        payload = json.loads(har_json) if isinstance(har_json, str) else (har_json or {})
        return _call(lambda: _cli().post("/api/v1/flows/import.har", payload, params={"session": session}))
    return _dump({"error": {"code": "INVALID_ARGS", "message": f"unknown flows_export action: {action!r}"}})


# 11. WebSocket messages
@mcp.tool()
def flows_ws_messages(flow_id: str, limit: int = 100, offset: int = 0) -> str:
    """List captured WebSocket frames for a WebSocket flow."""
    return _call(lambda: _cli().get(f"/api/v1/flows/{flow_id}/ws", params={"limit": limit, "offset": offset}))


# 12. Declarative Assertions
@mcp.tool()
def flows_assert(
    match: str | None = None,
    flow_id: str | None = None,
    since: str | None = None,
    since_mark: str | None = None,
    session: str | None = None,
    count: int | None = None,
    min_count: int | None = None,
    max_count: int | None = None,
    status: str | None = None,
    mocked: bool | None = None,
    mocked_by: str | None = None,
    no_errors: bool | None = None,
    max_ms: float | None = None,
    req_json: dict[str, Any] | None = None,
    resp_json: dict[str, Any] | None = None,
) -> str:
    """Run declarative assertions on captured flows and return structured {passed, matched_count, flow_ids, failures}."""
    payload = {
        k: v
        for k, v in {
            "match": match,
            "flow_id": flow_id,
            "since": since,
            "since_mark": since_mark,
            "session": session,
            "count": count,
            "min_count": min_count,
            "max_count": max_count,
            "status": status,
            "mocked": mocked,
            "mocked_by": mocked_by,
            "no_errors": no_errors,
            "max_ms": max_ms,
            "req_json": req_json,
            "resp_json": resp_json,
        }.items()
        if v is not None
    }
    return _call(lambda: _cli().post("/api/v1/assert", payload))


# 13. Clear captured flows
@mcp.tool()
def flows_clear(session: str | None = None) -> str:
    """Clear captured flows (all or scoped to a session)."""
    return _call(lambda: _cli().delete("/api/v1/flows", params={"session": session}))


# 14. Create Mock / Patch / Map Local / Map Remote / Rewrite / WS / VCR rule
@mcp.tool()
def mock_add(
    match: str | None = None,
    from_flow_id: str | None = None,
    vcr: bool = False,
    body_json: Any = None,
    body: str | None = None,
    patch: list[str] | None = None,
    merge: dict[str, Any] | None = None,
    status: int | None = None,
    headers: dict[str, str] | None = None,
    delay_ms: int | None = None,
    fault: str | None = None,
    map_remote: str | None = None,
    map_local: str | None = None,
    strip_prefix: str | None = None,
    preserve_host: bool = False,
    fallback_to_remote: bool = False,
    req_headers: dict[str, str] | None = None,
    del_req_headers: list[str] | None = None,
    req_query: dict[str, str] | None = None,
    del_req_query: list[str] | None = None,
    req_patch: list[str] | None = None,
    req_merge: dict[str, Any] | None = None,
    ws_mode: str | None = None,
    ws_direction: str | None = None,
    ws_contains: str | None = None,
    match_query: dict[str, str] | None = None,
    match_header: dict[str, str] | None = None,
    match_body: str | None = None,
    match_body_json: dict[str, Any] | None = None,
    url_regex: str | None = None,
    times: int | None = None,
    ttl: str = config.DEFAULT_TTL,
    priority: int = 0,
    name: str | None = None,
    group: str | None = None,
    session: str | None = None,
    disabled: bool = False,
) -> str:
    """Create a mock / patch / fault / rewrite / map_remote / map_local / ws_mock / LLM VCR rule.

    - Provide `match` (e.g. `'GET */api/user/*'`) for a fresh rule;
    - Or pass `from_flow_id='f12'` (with optional `patch`/`merge`, or `vcr=True` to record an exact JSON/SSE LLM VCR replay rule!).
    """
    if from_flow_id:
        if vcr:
            payload = {
                k: v
                for k, v in {
                    "name": name,
                    "group": group,
                    "session": session,
                    "times": times,
                    "ttl": ttl if ttl != config.DEFAULT_TTL else "0",
                }.items()
                if v is not None
            }
            return _call(lambda: _cli().post(f"/api/v1/rules/vcr-from-flow/{from_flow_id}", payload))
        payload = {
            "patch": patch or [],
            "merge": merge,
            "status": status,
            "delay_ms": delay_ms,
            "times": times,
            "ttl": ttl,
            "name": name,
            "group": group,
            "session": session,
            "enabled": not disabled,
        }
        return _call(lambda: _cli().post(f"/api/v1/rules/from-flow/{from_flow_id}", payload))

    if not match:
        return _dump({"error": {"code": "INVALID_ARGS", "message": "provide either `match` or `from_flow_id`"}})

    def _do():
        ml = str(Path(map_local).expanduser().resolve()) if map_local else None
        payload = build_rule(
            match,
            body=body,
            body_json=body_json,
            patch=patch,
            merge=merge,
            status=status,
            headers=headers,
            delay_ms=delay_ms,
            fault=fault,
            map_remote=map_remote,
            map_local=ml,
            strip_prefix=strip_prefix,
            preserve_host=preserve_host,
            fallback_to_remote=fallback_to_remote,
            req_headers=req_headers,
            del_req_headers=del_req_headers,
            req_query=req_query,
            del_req_query=del_req_query,
            req_patch=req_patch,
            req_merge=req_merge,
            ws_mode=ws_mode,
            ws_direction=ws_direction,
            ws_contains=ws_contains,
            match_query=match_query,
            match_header=match_header,
            match_body=match_body,
            match_body_json=match_body_json,
            url_regex=url_regex,
            times=times,
            ttl=ttl,
            priority=priority,
            name=name,
            group=group,
            session=session,
            enabled=not disabled,
        )
        return _cli().post("/api/v1/rules", payload, params={"compact": "1"})

    return _call(_do)


# 15. List or inspect mock rules
@mcp.tool()
def mock_list(
    rule_id: str | None = None,
    status: str | None = None,
    group: str | None = None,
    session: str | None = None,
) -> str:
    """List mock rules (compact summaries) or pass `rule_id` to inspect one rule's full match/action details."""
    if rule_id:
        return _call(lambda: _cli().get(f"/api/v1/rules/{rule_id}"))
    return _call(
        lambda: _cli().get("/api/v1/rules", params={"status": status, "group": group, "session": session, "compact": "1"})
    )


# 16. Manage existing mock rules (update/toggle/solo/remove/hits/wait/batch/yaml)
@mcp.tool()
def mock_manage(
    action: str,
    rule_id: str | None = None,
    enabled: bool | None = None,
    all_rules: bool = False,
    group: str | None = None,
    session: str | None = None,
    ids: list[str] | None = None,
    rules: list[dict[str, Any]] | None = None,
    yaml_text: str | None = None,
    disabled: bool = False,
    name: str | None = None,
    priority: int | None = None,
    times: int | None = None,
    ttl: str | None = None,
    reset_hits: bool = False,
    match: dict[str, Any] | str | None = None,
    rule_action: dict[str, Any] | None = None,
    timeout: float = 30.0,
    since: str | None = None,
) -> str:
    """Manage mock rules.

    Actions: `update`, `toggle`, `solo`, `remove`, `hits`, `wait`, `batch_create`, `batch_enable`,
    `batch_disable`, `batch_delete`, `load_yaml`, `dump_yaml`.
    """
    act = (action or "").lower()
    if act == "toggle":
        return _call(lambda: _cli().patch(f"/api/v1/rules/{rule_id}", {"enabled": bool(enabled)}))
    if act == "update":
        payload = {
            k: v
            for k, v in {
                "name": name,
                "group": group,
                "session": session,
                "priority": priority,
                "times": times,
                "ttl": ttl,
                "enabled": enabled,
                "match": match,
                "action": rule_action,
            }.items()
            if v is not None
        }
        if reset_hits:
            payload["reset_hits"] = True
        return _call(lambda: _cli().patch(f"/api/v1/rules/{rule_id}", payload))
    if act == "solo":
        return _call(lambda: _cli().post(f"/api/v1/rules/{rule_id}/solo", {"all": all_rules}))
    if act == "hits":
        return _call(lambda: _cli().get(f"/api/v1/rules/{rule_id}/hits"))
    if act == "wait":
        return _call(
            lambda: _cli().post(
                "/api/v1/flows/wait", {"rule": rule_id, "timeout": timeout, "since": since}, timeout=timeout + 5
            )
        )
    if act == "remove":
        if all_rules or group or session:
            return _call(lambda: _cli().delete("/api/v1/rules", params={"group": group, "session": session}))
        return _call(lambda: _cli().delete(f"/api/v1/rules/{rule_id}"))
    if act.startswith("batch_"):
        op = act.split("_", 1)[1]
        payload: dict[str, Any] = {"op": op, "source": "mcp"}
        if rules is not None:
            payload["rules"] = rules
        if ids is not None:
            payload["ids"] = ids
        if group is not None:
            payload["group"] = group
        if session is not None:
            payload["session"] = session
        return _call(lambda: _cli().post("/api/v1/rules/batch", payload))
    if act == "load_yaml":
        return _call(
            lambda: _cli().post(
                "/api/v1/rules/import.yaml",
                {"yaml": yaml_text or "", "group": group, "session": session, "disabled": disabled},
            )
        )
    if act == "dump_yaml":
        try:
            return _cli().get_text("/api/v1/rules/export.yaml", params={"group": group, "session": session})
        except SpiderError as e:
            return _dump(e.to_dict())
    return _dump({"error": {"code": "INVALID_ARGS", "message": f"unknown mock_manage action: {action!r}"}})


# 17. Time-window Marks
@mcp.tool()
def spider_mark(
    action: str = "create",
    name: str | None = None,
    ref: str | None = None,
    session: str | None = None,
) -> str:
    """Manage action time-window marks (`action`: 'create' | 'list' | 'delete' | 'clear')."""
    act = (action or "create").lower()
    if act == "create":
        return _call(lambda: _cli().post("/api/v1/marks", {"name": name, "session": session}))
    if act == "list":
        return _call(lambda: _cli().get("/api/v1/marks", params={"session": session}))
    if act == "delete":
        return _call(lambda: _cli().delete(f"/api/v1/marks/{ref or name}"))
    if act == "clear":
        return _call(lambda: _cli().delete("/api/v1/marks", params={"session": session}))
    return _dump({"error": {"code": "INVALID_ARGS", "message": f"unknown spider_mark action: {action!r}"}})


# 18. Baseline noise filter
@mcp.tool()
def spider_baseline(
    action: str = "record",
    since: str | None = None,
    since_mark: str | None = None,
    session: str | None = None,
) -> str:
    """Manage background traffic baseline for denoising (`action`: 'record' | 'list' | 'clear')."""
    act = (action or "record").lower()
    if act == "record":
        return _call(
            lambda: _cli().post("/api/v1/baseline", {"since": since, "since_mark": since_mark, "session": session})
        )
    if act == "list":
        return _call(lambda: _cli().get("/api/v1/baseline", params={"session": session}))
    if act == "clear":
        return _call(lambda: _cli().delete("/api/v1/baseline", params={"session": session}))
    return _dump({"error": {"code": "INVALID_ARGS", "message": f"unknown spider_baseline action: {action!r}"}})


# 19. Interactive Breakpoints (rules + headless pending resolution)
@mcp.tool()
def spider_breakpoint(
    action: str = "list",
    bp_id: str | None = None,
    pending_id: str | None = None,
    match: str | None = None,
    on_request: bool = True,
    on_response: bool = False,
    name: str | None = None,
    enabled: bool | None = None,
    resolve_action: str = "continue",
    method: str | None = None,
    url: str | None = None,
    status: int | None = None,
    headers: dict[str, str] | list[list[str]] | None = None,
    body: str | None = None,
    body_json: Any = None,
) -> str:
    """Manage interactive breakpoints and resolve paused flows headlessly.

    Actions: `add`, `list`, `toggle`, `remove`, `pending`, `resolve` (`resolve_action`: continue|original|drop|abort), `resolve_all`.
    """
    act = (action or "list").lower()
    if act == "add":
        return _call(
            lambda: _cli().post(
                "/api/v1/breakpoints",
                {"match": match, "on_request": on_request, "on_response": on_response, "name": name},
            )
        )
    if act == "list":
        return _call(lambda: _cli().get("/api/v1/breakpoints"))
    if act == "toggle":
        return _call(lambda: _cli().patch(f"/api/v1/breakpoints/{bp_id}", {"enabled": bool(enabled)}))
    if act == "remove":
        return _call(lambda: _cli().delete(f"/api/v1/breakpoints/{bp_id}"))
    if act == "pending":
        return _call(lambda: _cli().get("/api/v1/breakpoints/pending"))
    if act == "resolve":
        payload = {
            k: v
            for k, v in {
                "action": resolve_action,
                "method": method,
                "url": url,
                "status": status,
                "headers": headers,
                "body": body,
                "body_json": body_json,
            }.items()
            if v is not None
        }
        return _call(lambda: _cli().post(f"/api/v1/breakpoints/pending/{pending_id}/resolve", payload))
    if act == "resolve_all":
        return _call(lambda: _cli().post("/api/v1/breakpoints/pending/resolve-all", {"action": resolve_action or "original"}))
    return _dump({"error": {"code": "INVALID_ARGS", "message": f"unknown spider_breakpoint action: {action!r}"}})


# 20. Programmable Python Scripts
@mcp.tool()
def spider_script(
    action: str = "list",
    script_id: str | None = None,
    match: str | None = None,
    code: str | None = None,
    name: str | None = None,
    lang: str = "python",
    enabled: bool | None = None,
    limit: int = 100,
) -> str:
    """Manage programmable Python scripts (`on_request`, `on_response`, `on_ws`) and console logs.

    Actions: `add`, `list` (compact metadata without full code), `get` (single script with full code),
    `update` (hot-reload), `remove`, `logs`, `clear_logs`, `templates`.
    """
    act = (action or "list").lower()
    if act == "add":
        return _call(
            lambda: _cli().post(
                "/api/v1/scripts",
                {
                    "match": match or "*",
                    "code": code or "",
                    "name": name,
                    "lang": lang,
                    "enabled": True if enabled is None else bool(enabled),
                },
            )
        )
    if act == "list":
        def _compact_list():
            res = _cli().get("/api/v1/scripts")
            res["items"] = [{k: v for k, v in s.items() if k != "code"} for s in res.get("items") or []]
            return res
        return _call(_compact_list)
    if act == "get":
        return _call(lambda: _cli().get(f"/api/v1/scripts/{script_id}"))
    if act == "update":
        payload = {k: v for k, v in {"code": code, "match": match, "name": name, "enabled": enabled}.items() if v is not None}
        return _call(lambda: _cli().patch(f"/api/v1/scripts/{script_id}", payload))
    if act == "remove":
        return _call(lambda: _cli().delete(f"/api/v1/scripts/{script_id}"))
    if act == "logs":
        return _call(lambda: _cli().get("/api/v1/scripts/logs", params={"script_id": script_id, "limit": limit}))
    if act == "clear_logs":
        return _call(lambda: _cli().delete("/api/v1/scripts/logs", params={"script_id": script_id}))
    if act == "templates":
        return _call(lambda: _cli().get("/api/v1/scripts/templates"))
    return _dump({"error": {"code": "INVALID_ARGS", "message": f"unknown spider_script action: {action!r}"}})


# ---------------------------------------------------------------- Python compatibility wrappers (NOT registered as MCP tools)
def spider_status() -> str:
    return spider_daemon(action="status")


def settings_get() -> str:
    return spider_settings(action="get")


def settings_update(**kwargs) -> str:
    return spider_settings(action="update", **kwargs)


def mark_create(name: str | None = None, session: str | None = None) -> str:
    return spider_mark(action="create", name=name, session=session)


def mark_list(session: str | None = None) -> str:
    return spider_mark(action="list", session=session)


def baseline_record(since: str | None = None, since_mark: str | None = None, session: str | None = None) -> str:
    return spider_baseline(action="record", since=since, since_mark=since_mark, session=session)


def baseline_clear(session: str | None = None) -> str:
    return spider_baseline(action="clear", session=session)


def flows_curl(flow_id: str) -> str:
    return _call(lambda: _cli().get(f"/api/v1/flows/{flow_id}/curl"))


def flows_export_openapi(host: str | None = None, session: str | None = None, title: str = "Spider Captured API", fmt: str = "yaml") -> str:
    return flows_export(action="export_openapi", fmt=fmt, host=host, session=session, title=title)


def mock_show(rule_id: str) -> str:
    return mock_list(rule_id=rule_id)


def mock_update(rule_id: str, **kwargs) -> str:
    if "action" in kwargs:
        kwargs["rule_action"] = kwargs.pop("action")
    return mock_manage(action="update", rule_id=rule_id, **kwargs)


def mock_batch(op: str, **kwargs) -> str:
    return mock_manage(action=f"batch_{op}", **kwargs)


def mock_load_yaml(yaml_text: str, group: str | None = None, session: str | None = None, disabled: bool = False) -> str:
    return mock_manage(action="load_yaml", yaml_text=yaml_text, group=group, session=session, disabled=disabled)


def mock_dump_yaml(group: str | None = None, session: str | None = None) -> str:
    return mock_manage(action="dump_yaml", group=group, session=session)


def mock_from_flow(flow_id: str, **kwargs) -> str:
    return mock_add(from_flow_id=flow_id, **kwargs)


def mock_solo(rule_id: str, all_rules: bool = False) -> str:
    return mock_manage(action="solo", rule_id=rule_id, all_rules=all_rules)


def mock_wait(rule_id: str, timeout: float = 30.0, since: str | None = None) -> str:
    return mock_manage(action="wait", rule_id=rule_id, timeout=timeout, since=since)


def mock_hits(rule_id: str) -> str:
    return mock_manage(action="hits", rule_id=rule_id)


def mock_toggle(rule_id: str, enabled: bool) -> str:
    return mock_manage(action="toggle", rule_id=rule_id, enabled=enabled)


def mock_remove(rule_id: str | None = None, group: str | None = None, session: str | None = None, all_rules: bool = False) -> str:
    return mock_manage(action="remove", rule_id=rule_id, group=group, session=session, all_rules=all_rules)


def breakpoint_add(match: str, on_request: bool = True, on_response: bool = False, name: str | None = None) -> str:
    return spider_breakpoint(action="add", match=match, on_request=on_request, on_response=on_response, name=name)


def breakpoint_list() -> str:
    return spider_breakpoint(action="list")


def breakpoint_toggle(bp_id: str, enabled: bool) -> str:
    return spider_breakpoint(action="toggle", bp_id=bp_id, enabled=enabled)


def breakpoint_remove(bp_id: str) -> str:
    return spider_breakpoint(action="remove", bp_id=bp_id)


def breakpoint_pending() -> str:
    return spider_breakpoint(action="pending")


def breakpoint_resolve(pending_id: str, action: str = "continue", **kwargs) -> str:
    return spider_breakpoint(action="resolve", pending_id=pending_id, resolve_action=action, **kwargs)


def script_add(match: str, code: str, name: str | None = None, lang: str = "python", enabled: bool = True) -> str:
    return spider_script(action="add", match=match, code=code, name=name, lang=lang, enabled=enabled)


def script_list() -> str:
    return spider_script(action="list")


def script_update(script_id: str, **kwargs) -> str:
    return spider_script(action="update", script_id=script_id, **kwargs)


def script_remove(script_id: str) -> str:
    return spider_script(action="remove", script_id=script_id)


def script_logs(script_id: str | None = None, limit: int = 100) -> str:
    return spider_script(action="logs", script_id=script_id, limit=limit)


def main(argv: list[str] | None = None) -> None:
    global _AUTO_START
    ap = argparse.ArgumentParser(prog="spider-mcp", add_help=True)
    ap.add_argument(
        "--no-auto-start",
        action="store_true",
        help="Disable automatic headless daemon startup when Spider is not running.",
    )
    args, _ = ap.parse_known_args(argv)
    if args.no_auto_start:
        _AUTO_START = False
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
