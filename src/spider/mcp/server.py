"""MCP server (stdio) for Spider: full agent workflow tools and resources."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer

from .. import config
from ..cli.client import Client, SpiderError
from ..rulebuild import YAML_SCHEMA_EXAMPLE, build_rule

mcp = MCPServer("spider")


def _cli() -> Client:
    return Client(client_name="mcp")


def _dump(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False)


def _call(fn) -> str:
    try:
        return _dump(fn())
    except SpiderError as e:
        return _dump(e.to_dict())


# ---------------------------------------------------------------- Resources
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


# ---------------------------------------------------------------- Status & Settings
@mcp.tool()
def spider_status() -> str:
    """Get Spider daemon status, proxy port, recording state, sessions, flow count, and active rule count."""
    return _call(lambda: _cli().get("/api/v1/status"))


@mcp.tool()
def settings_get() -> str:
    """Get current Spider runtime settings (recording, ssl_passthrough, host/path filters, max_flows, redact, active_session)."""
    return _call(lambda: _cli().get("/api/v1/settings"))


@mcp.tool()
def settings_update(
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
    """Update Spider runtime settings (hot-applied immediately: upstream, no_caching, local_capture, socks_port, reverse_proxies, dns_spoofing, access_control, throttle, mTLS, TLS keylog)."""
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


# ---------------------------------------------------------------- Marks & Baseline
@mcp.tool()
def mark_create(name: str | None = None, session: str | None = None) -> str:
    """Create a named action time-window mark before triggering a test action."""
    return _call(lambda: _cli().post("/api/v1/marks", {"name": name, "session": session}))


@mcp.tool()
def mark_list(session: str | None = None) -> str:
    """List saved action time-window marks."""
    return _call(lambda: _cli().get("/api/v1/marks", params={"session": session}))


@mcp.tool()
def baseline_record(
    since: str | None = None,
    since_mark: str | None = None,
    session: str | None = None,
) -> str:
    """Record idle/background endpoints into the baseline noise list for later filtering."""
    return _call(lambda: _cli().post("/api/v1/baseline", {"since": since, "since_mark": since_mark, "session": session}))


@mcp.tool()
def baseline_clear(session: str | None = None) -> str:
    """Clear recorded baseline endpoints."""
    return _call(lambda: _cli().delete("/api/v1/baseline", params={"session": session}))


# ---------------------------------------------------------------- Flows
@mcp.tool()
def flows_list(
    host: str | None = None,
    method: str | None = None,
    path: str | None = None,
    status: str | None = None,
    since: str | None = None,
    since_mark: str | None = None,
    between: str | None = None,
    exclude_baseline: bool = False,
    ws_only: bool = False,
    mocked: bool = False,
    rule: str | None = None,
    session: str | None = None,
    limit: int = 20,
) -> str:
    """List captured HTTP/HTTPS/WS flows (compact summaries to save tokens).

    Use `since_mark` / `between` ('markA,markB') and `exclude_baseline=True` to isolate traffic
    from a specific test action without background noise.
    """
    params = {
        "host": host,
        "method": method,
        "path": path,
        "status": status,
        "since": since,
        "since_mark": since_mark,
        "between": between,
        "exclude_baseline": "1" if exclude_baseline else None,
        "ws_only": "1" if ws_only else None,
        "mocked": "1" if mocked else None,
        "rule": rule,
        "session": session,
        "limit": limit,
    }
    return _call(lambda: _cli().get("/api/v1/flows", params=params))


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

    Pass `shape=True` to inspect a large JSON payload's compact schema first, or `path`
    (e.g. '.data.user') to extract just the fields you need.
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


@mcp.tool()
def flows_diff(flow_a: str, flow_b: str, redact: bool | None = None) -> str:
    """Compare metadata, headers, and JSON body differences between two flows (e.g. before vs after mock)."""
    params = {"a": flow_a, "b": flow_b, "redact": "1" if redact is True else None}
    return _call(lambda: _cli().get("/api/v1/flows/diff", params=params))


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


@mcp.tool()
def flows_curl(flow_id: str) -> str:
    """Generate a reproducible cURL command for a captured flow."""
    return _call(lambda: _cli().get(f"/api/v1/flows/{flow_id}/curl"))


@mcp.tool()
def flows_ws_messages(flow_id: str, limit: int = 100, offset: int = 0) -> str:
    """List captured WebSocket messages for a WebSocket flow."""
    return _call(lambda: _cli().get(f"/api/v1/flows/{flow_id}/ws", params={"limit": limit, "offset": offset}))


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
    """Wait until a matching flow is captured (by `match` pattern or `rule` ID) or timeout."""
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


@mcp.tool()
def flows_clear(session: str | None = None) -> str:
    """Clear captured flows (all or scoped to a session)."""
    return _call(lambda: _cli().delete("/api/v1/flows", params={"session": session}))


# ---------------------------------------------------------------- Rules
@mcp.tool()
def mock_add(
    match: str,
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
    """Add a mock / patch / fault / request-rewrite / map-remote / map-local / WebSocket rule (returns compact summary).

    Supports matching request bodies via `match_body` (substring/glob/re:) and `match_body_json`
    (e.g. `{".operationName": "GetUser"}`), forwarding via `map_remote`, serving local files/dirs
    via `map_local`, and rewriting upstream requests via `req_headers`/`req_patch`.
    """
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


@mcp.tool()
def mock_show(rule_id: str) -> str:
    """Get full details (including match config and full action/body) of a mock rule."""
    return _call(lambda: _cli().get(f"/api/v1/rules/{rule_id}"))


@mcp.tool()
def mock_update(
    rule_id: str,
    name: str | None = None,
    group: str | None = None,
    session: str | None = None,
    priority: int | None = None,
    times: int | None = None,
    ttl: str | None = None,
    enabled: bool | None = None,
    reset_hits: bool = False,
    match: dict[str, Any] | str | None = None,
    action: dict[str, Any] | None = None,
) -> str:
    """Update an existing mock rule's match, action, metadata, TTL, enabled state, or reset its hit counter."""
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
            "action": action,
        }.items()
        if v is not None
    }
    if reset_hits:
        payload["reset_hits"] = True
    return _call(lambda: _cli().patch(f"/api/v1/rules/{rule_id}", payload))


@mcp.tool()
def mock_batch(
    op: str,
    rules: list[dict[str, Any]] | None = None,
    ids: list[str] | None = None,
    group: str | None = None,
    session: str | None = None,
) -> str:
    """Batch create, enable, disable, or delete rules in one API call (`op`: create|enable|disable|delete)."""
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


@mcp.tool()
def mock_load_yaml(
    yaml_text: str,
    group: str | None = None,
    session: str | None = None,
    disabled: bool = False,
) -> str:
    """Batch-load mock rules from a YAML string."""
    payload = {"yaml": yaml_text, "group": group, "session": session, "disabled": disabled}
    return _call(lambda: _cli().post("/api/v1/rules/import.yaml", payload))


@mcp.tool()
def mock_dump_yaml(group: str | None = None, session: str | None = None) -> str:
    """Export current mock rules as YAML text."""
    try:
        return _cli().get_text("/api/v1/rules/export.yaml", params={"group": group, "session": session})
    except SpiderError as e:
        return _dump(e.to_dict())


@mcp.tool()
def mock_from_flow(
    flow_id: str,
    patch: list[str] | None = None,
    merge: dict[str, Any] | None = None,
    status: int | None = None,
    delay_ms: int | None = None,
    times: int | None = None,
    ttl: str = config.DEFAULT_TTL,
    name: str | None = None,
    group: str | None = None,
    session: str | None = None,
    disabled: bool = False,
) -> str:
    """Create a mock rule based on an existing captured flow (full replace or JSON patch)."""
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
    return _call(lambda: _cli().post(f"/api/v1/rules/from-flow/{flow_id}", payload))


@mcp.tool()
def mock_list(status: str | None = None, group: str | None = None, session: str | None = None) -> str:
    """List mock rules (compact summaries; filter by status, group, or session)."""
    return _call(
        lambda: _cli().get("/api/v1/rules", params={"status": status, "group": group, "session": session, "compact": "1"})
    )


@mcp.tool()
def mock_solo(rule_id: str, all_rules: bool = False) -> str:
    """Enable one rule exclusively and disable competing rules (same group or URL, or all_rules=True)."""
    return _call(lambda: _cli().post(f"/api/v1/rules/{rule_id}/solo", {"all": all_rules}))


@mcp.tool()
def mock_wait(rule_id: str, timeout: float = 30.0, since: str | None = None) -> str:
    """Block until a request hits `rule_id` and return the matched flow summary."""
    return _call(
        lambda: _cli().post("/api/v1/flows/wait", {"rule": rule_id, "timeout": timeout, "since": since}, timeout=timeout + 5)
    )


@mcp.tool()
def mock_hits(rule_id: str) -> str:
    """Check how many times a rule was hit and which flow IDs matched it."""
    return _call(lambda: _cli().get(f"/api/v1/rules/{rule_id}/hits"))


@mcp.tool()
def mock_toggle(rule_id: str, enabled: bool) -> str:
    """Enable or disable a mock rule (returns compact summary)."""
    def _do():
        r = _cli().patch(f"/api/v1/rules/{rule_id}", {"enabled": enabled})
        return {k: r.get(k) for k in ("id", "name", "group", "session", "status", "enabled", "hits", "times")}

    return _call(_do)


@mcp.tool()
def mock_remove(
    rule_id: str | None = None,
    group: str | None = None,
    session: str | None = None,
    all_rules: bool = False,
) -> str:
    """Delete a mock rule by ID, all rules in a `group`/`session`, or set `all_rules=True` to clear all."""
    if all_rules or group or session:
        return _call(lambda: _cli().delete("/api/v1/rules", params={"group": group, "session": session}))
    if not rule_id:
        return _dump({"error": {"code": "INVALID_ARGS", "message": "provide rule_id, group, session, or set all_rules=True"}})
    return _call(lambda: _cli().delete(f"/api/v1/rules/{rule_id}"))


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
    """Compose and send a new HTTP/HTTPS request through Spider (supports raw URL/method/body or a pasted cURL command)."""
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


@mcp.tool()
def flows_codegen(flow_id: str, lang: str = "python_httpx") -> str:
    """Generate runnable client code for a captured flow (curl, python_httpx, python_requests, js_fetch, node_axios, go, swift, kotlin, rust, http_raw)."""
    return _call(lambda: _cli().get(f"/api/v1/flows/{flow_id}/codegen", params={"lang": lang}))


@mcp.tool()
def flows_export_openapi(
    host: str | None = None,
    session: str | None = None,
    title: str = "Spider Captured API",
    fmt: str = "yaml",
) -> str:
    """Export captured flows as an OpenAPI 3.0.3 YAML or JSON specification."""
    try:
        return _cli().get_text(
            "/api/v1/flows/export.openapi",
            params={"host": host, "session": session, "title": title, "format": fmt},
        )
    except SpiderError as e:
        return _dump(e.to_dict())


# ---------------------------------------------------------------- Breakpoints
@mcp.tool()
def breakpoint_add(
    match: str,
    on_request: bool = True,
    on_response: bool = False,
    name: str | None = None,
) -> str:
    """Create a breakpoint rule to pause matching HTTP requests and/or responses for live inspection and editing."""
    return _call(
        lambda: _cli().post(
            "/api/v1/breakpoints",
            {"match": match, "on_request": on_request, "on_response": on_response, "name": name},
        )
    )


@mcp.tool()
def breakpoint_list() -> str:
    """List all configured breakpoint rules."""
    return _call(lambda: _cli().get("/api/v1/breakpoints"))


@mcp.tool()
def breakpoint_toggle(bp_id: str, enabled: bool) -> str:
    """Enable or disable a breakpoint rule."""
    return _call(lambda: _cli().patch(f"/api/v1/breakpoints/{bp_id}", {"enabled": enabled}))


@mcp.tool()
def breakpoint_remove(bp_id: str) -> str:
    """Delete a breakpoint rule by ID."""
    return _call(lambda: _cli().delete(f"/api/v1/breakpoints/{bp_id}"))


@mcp.tool()
def breakpoint_pending() -> str:
    """List currently paused flows waiting at a breakpoint (with full request/response snapshots)."""
    return _call(lambda: _cli().get("/api/v1/breakpoints/pending"))


@mcp.tool()
def breakpoint_resolve(
    pending_id: str,
    action: str = "continue",
    method: str | None = None,
    url: str | None = None,
    status: int | None = None,
    headers: dict[str, str] | list[list[str]] | None = None,
    body: str | None = None,
    body_json: Any = None,
) -> str:
    """Resolve a paused breakpoint (`action`: continue | original | drop | abort) with optional edits."""
    payload = {
        k: v
        for k, v in {
            "action": action,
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


# ---------------------------------------------------------------- Programmable Scripts
@mcp.tool()
def script_add(
    match: str,
    code: str,
    name: str | None = None,
    lang: str = "python",
    enabled: bool = True,
) -> str:
    """Create a programmable Python script with `on_request(flow, ctx)`, `on_response(flow, ctx)`, or `on_ws(msg, flow, ctx)` hooks."""
    return _call(
        lambda: _cli().post(
            "/api/v1/scripts",
            {"match": match, "code": code, "name": name, "lang": lang, "enabled": enabled},
        )
    )


@mcp.tool()
def script_list() -> str:
    """List programmable scripts with their detected hooks, hit counts, and last error."""
    return _call(lambda: _cli().get("/api/v1/scripts"))


@mcp.tool()
def script_update(
    script_id: str,
    code: str | None = None,
    match: str | None = None,
    name: str | None = None,
    enabled: bool | None = None,
) -> str:
    """Hot-reload and update a script's code, match condition, name, or enabled state."""
    payload = {k: v for k, v in {"code": code, "match": match, "name": name, "enabled": enabled}.items() if v is not None}
    return _call(lambda: _cli().patch(f"/api/v1/scripts/{script_id}", payload))


@mcp.tool()
def script_remove(script_id: str) -> str:
    """Delete a programmable script."""
    return _call(lambda: _cli().delete(f"/api/v1/scripts/{script_id}"))


@mcp.tool()
def script_logs(script_id: str | None = None, limit: int = 100) -> str:
    """Read recent console logs emitted by scripts via `ctx.log(...)` or `print(...)`."""
    return _call(lambda: _cli().get("/api/v1/scripts/logs", params={"script_id": script_id, "limit": limit}))


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
