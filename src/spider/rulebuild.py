"""Build rule payloads from CLI / MCP style arguments."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .cli.client import SpiderError


def _bad(msg: str) -> SpiderError:
    return SpiderError("INVALID_ARGS", msg)


def read_at(value: str, base: Path | None = None) -> str:
    """'@file' -> file contents, otherwise the literal value."""
    if value.startswith("@"):
        p = Path(value[1:]).expanduser()
        if base and not p.is_absolute():
            p = base / p
        try:
            return p.read_text()
        except OSError as e:
            raise _bad(f"cannot read {p}: {e}") from e
    return value


def parse_json_arg(value: str, what: str) -> Any:
    raw = read_at(value)
    try:
        return json.loads(raw)
    except ValueError as e:
        raise _bad(f"{what} is not valid JSON: {e}") from e


def parse_kv(items: list[str] | None, sep: str, what: str) -> dict[str, str]:
    out = {}
    for it in items or []:
        if sep not in it:
            raise _bad(f"invalid {what} {it!r}, expected KEY{sep}VALUE")
        k, v = it.split(sep, 1)
        out[k.strip()] = v.strip()
    return out


def parse_match_json_kv(items: list[str] | None) -> dict[str, Any]:
    """Parse ['.operationName=GetUser', '.variables.id=123'] into a dict."""
    out: dict[str, Any] = {}
    for it in items or []:
        if "=" not in it:
            raise _bad(f"invalid --match-body-json {it!r}, expected PATH=VALUE")
        k, raw = it.split("=", 1)
        k = k.strip()
        raw = raw.strip()
        try:
            val = json.loads(raw)
        except ValueError:
            val = raw
        out[k] = val
    return out


def build_rule(
    spec: str,
    *,
    body: str | None = None,
    body_json: Any = None,
    patch: list[str] | None = None,
    merge: Any = None,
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
    req_merge: Any = None,
    req_body: str | None = None,
    req_body_json: Any = None,
    ws_mode: str | None = None,
    ws_direction: str | None = None,
    ws_contains: str | None = None,
    times: int | None = None,
    ttl: str | None = None,
    priority: int | None = None,
    name: str | None = None,
    group: str | None = None,
    session: str | None = None,
    enabled: bool = True,
    match_query: dict[str, str] | None = None,
    match_header: dict[str, str] | None = None,
    match_body: str | None = None,
    match_body_json: dict[str, Any] | None = None,
    url_regex: str | None = None,
) -> dict:
    from .daemon.rules import parse_match_spec

    try:
        match = parse_match_spec(spec)
    except ValueError as e:
        raise _bad(str(e)) from e
    if url_regex:
        match["url_regex"] = url_regex
    if match_query:
        match["query"] = match_query
    if match_header:
        match["header"] = match_header
    if match_body:
        match["body_contains"] = match_body
    if match_body_json:
        match["body_json"] = match_body_json
    if ws_direction:
        match["ws_direction"] = ws_direction
    if ws_contains:
        match["ws_contains"] = ws_contains

    headers = dict(headers or {})
    has_rewrite = any(
        [
            req_headers,
            del_req_headers,
            req_query,
            del_req_query,
            req_patch,
            req_merge is not None,
            req_body is not None,
            req_body_json is not None,
        ]
    )

    action: dict[str, Any]
    if ws_mode:
        action = {"type": "ws_mock", "mode": ws_mode}
        if ws_mode == "replace":
            if body_json is not None:
                action["body_json"] = body_json
            elif body is not None:
                action["body"] = body
            else:
                raise _bad("ws_mock replace requires --body or --body-json")
        elif ws_mode == "patch":
            action["ops"] = list(patch or [])
            if merge is not None:
                action["merge"] = merge
    elif map_remote:
        action = {"type": "map_remote", "target": map_remote}
        if strip_prefix:
            action["strip_prefix"] = strip_prefix
        if preserve_host:
            action["preserve_host"] = True
        if req_headers:
            action["req_headers"] = req_headers
    elif map_local:
        action = {"type": "map_local", "path": map_local}
        if strip_prefix:
            action["strip_prefix"] = strip_prefix
        if fallback_to_remote:
            action["fallback_to_remote"] = True
        if status:
            action["status"] = status
        if headers:
            action["headers"] = headers
    elif has_rewrite:
        action = {"type": "rewrite"}
        if req_headers:
            action["req_headers"] = req_headers
        if del_req_headers:
            action["del_req_headers"] = list(del_req_headers)
        if req_query:
            action["req_query"] = req_query
        if del_req_query:
            action["del_req_query"] = list(del_req_query)
        if req_patch:
            action["req_ops"] = list(req_patch)
        if req_merge is not None:
            action["req_merge"] = req_merge
        if req_body_json is not None:
            action["req_body_json"] = req_body_json
        elif req_body is not None:
            action["req_body"] = req_body
        if patch:
            action["resp_ops"] = list(patch)
        if merge is not None:
            action["resp_merge"] = merge
        if headers:
            action["resp_headers"] = headers
        if status:
            action["status"] = status
    elif body is not None and body_json is not None:
        raise _bad("use either --body or --body-json, not both")
    elif patch or merge is not None:
        if body is not None or body_json is not None:
            raise _bad("--patch/--merge cannot be combined with --body/--body-json")
        action = {"type": "patch", "ops": list(patch or [])}
        if merge is not None:
            action["merge"] = merge
        if status:
            action["status"] = status
        if headers:
            action["headers"] = headers
    elif body is not None or body_json is not None:
        action = {"type": "replace", "status": status or 200, "headers": headers}
        if body_json is not None:
            action["body_json"] = body_json
        else:
            action["body"] = body
            stripped = body.strip()
            if stripped[:1] in ("{", "[") and not any(k.lower() == "content-type" for k in headers):
                try:
                    json.loads(stripped)
                    headers["Content-Type"] = "application/json; charset=utf-8"
                except ValueError:
                    pass
    elif fault:
        action = {"type": "fault", "kind": fault}
    elif status:
        action = {"type": "error" if status >= 400 else "replace", "status": status, "headers": headers}
    elif delay_ms:
        action = {"type": "fault", "kind": "delay"}
    else:
        raise _bad(
            "no action given: use --body, --body-json, --patch, --merge, --status, "
            "--fault, --delay, --map-remote, --map-local, --req-header/--req-patch, or --ws-mode"
        )
    if delay_ms:
        action["delay_ms"] = delay_ms
    payload: dict[str, Any] = {"match": match, "action": action}
    if times:
        payload["times"] = times
    if ttl is not None:
        payload["ttl"] = ttl
    if priority:
        payload["priority"] = priority
    if name:
        payload["name"] = name
    if group:
        payload["group"] = group
    if session:
        payload["session"] = session
    if not enabled:
        payload["enabled"] = False
    return payload


def rules_from_yaml(text: str, base: Path | None = None) -> list[dict]:
    import yaml

    data = yaml.safe_load(text) or []
    items = data.get("rules", []) if isinstance(data, dict) else data
    if not isinstance(items, list):
        raise _bad("rules file must be a list or {rules: [...]}")
    out = []
    for i, r in enumerate(items):
        if not isinstance(r, dict) or "match" not in r or "action" not in r:
            raise _bad(f"rule #{i + 1}: requires 'match' and 'action'")
        r = dict(r)
        action = dict(r["action"])
        if "body_file" in action:
            action["body"] = read_at("@" + str(action.pop("body_file")), base)
            if "headers" not in action and action["body"].strip()[:1] in "{[":
                action["headers"] = {"Content-Type": "application/json; charset=utf-8"}
        if action.get("type") == "map_local" and action.get("path") and base is not None:
            raw_p = Path(str(action["path"])).expanduser()
            if not raw_p.is_absolute():
                action["path"] = str((base / raw_p).resolve())
        if "delay_ms" in r and "delay_ms" not in action:
            action["delay_ms"] = r.pop("delay_ms")
        r["action"] = action
        out.append(
            {
                k: r[k]
                for k in ("name", "group", "session", "match", "action", "times", "ttl", "priority", "enabled")
                if k in r
            }
        )
    return out


def rule_to_yaml_obj(rule: dict) -> dict:
    o: dict[str, Any] = {}
    if rule.get("name"):
        o["name"] = rule["name"]
    if rule.get("group"):
        o["group"] = rule["group"]
    if rule.get("session"):
        o["session"] = rule["session"]
    o["match"] = rule["match"]
    o["action"] = rule["action"]
    for k in ("times", "priority"):
        if rule.get(k):
            o[k] = rule[k]
    if rule.get("ttl_remaining"):
        o["ttl"] = f"{rule['ttl_remaining']}s"
    if not rule.get("enabled", True):
        o["enabled"] = False
    return o


YAML_SCHEMA_EXAMPLE = """# Spider mock rules YAML format (load with: spider mock load rules.yaml)
rules:
  - name: case-1-vip
    group: userProfile       # optional group for batch list / solo / rm
    session: default         # optional session scope (omit for global)
    enabled: false           # optional (default: true); create disabled for multi-case suites
    priority: 10             # optional (default: 0); higher matches first
    times: 1                 # optional; auto-exhaust after N hits
    ttl: 30m                 # optional; e.g. 10m, 2h, 0 (permanent)
    match:
      method: GET            # GET / POST / PUT / PATCH / DELETE / *
      url: "*://api.example.com/v1/user/*"  # glob or "re:^https://.*/v[12]/user/\\d+$"
      query: { env: "test" } # optional partial match
      header: { X-Env: "qa" }# optional partial match
      body_contains: ""      # optional request body substring / glob / re:
      body_json: {}          # optional request JSON field match, e.g. { ".operationName": "GetUser" }
    action:
      type: replace          # replace | patch | error | fault | rewrite | map_remote | map_local | ws_mock
      status: 200
      headers: { Content-Type: "application/json" }
      body_json: { code: 0, data: { vip: true } }  # or body / body_file
      delay_ms: 0            # optional

  - name: case-2-patch
    group: userProfile
    enabled: false
    match: "GET */v1/user/*"
    action:
      type: patch
      ops:
        - ".data.vip = true"
        - "del(.data.ads)"
      merge: { code: 0 }     # optional RFC 7386 JSON Merge Patch

  - name: case-3-map-remote
    group: devRouting
    enabled: false
    match: "GET *://api.prod.com/v1/*"
    action:
      type: map_remote
      target: "http://127.0.0.1:3000"
      strip_prefix: "/v1"

  - name: case-3b-map-local
    group: devRouting
    enabled: false
    match: "GET *://cdn.prod.com/static/*"
    action:
      type: map_local
      path: "/path/to/local/dist"    # single file or directory
      strip_prefix: "/static"        # optional for directory mapping
      fallback_to_remote: true       # optional: hit upstream if local file missing

  - name: case-4-rewrite-request
    group: devRouting
    enabled: false
    match: "POST */api/rpc"
    action:
      type: rewrite
      req_headers: { X-Gray-Env: "canary" }
      req_ops: [".meta.debug = true"]

  - name: case-5-ws-mock
    group: realtime
    enabled: false
    match:
      url: "*/ws/chat"
      ws_direction: server
      ws_contains: "hello"
    action:
      type: ws_mock
      mode: patch            # replace | patch | drop
      ops: [".text = \\"mocked!\\""]
"""
