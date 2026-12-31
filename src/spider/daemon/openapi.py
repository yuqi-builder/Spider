"""Infer OpenAPI 3.0.3 specification from captured Spider flows."""

from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import parse_qsl

from .. import __version__

_UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
_NUM_RE = re.compile(r"^\d+$")
_HEX_RE = re.compile(r"^[0-9a-fA-F]{16,}$")


def normalize_openapi_path(path: str) -> tuple[str, list[str]]:
    """Group concrete paths like /api/users/42 into /api/users/{id}."""
    raw = (path or "/").split("?", 1)[0]
    segs = raw.split("/")
    out: list[str] = []
    params: list[str] = []
    for idx, seg in enumerate(segs):
        if not seg:
            out.append("")
            continue
        if _UUID_RE.match(seg) or _NUM_RE.match(seg) or _HEX_RE.match(seg):
            prev = segs[idx - 1] if idx > 0 and segs[idx - 1] else "item"
            pname = f"{prev.rstrip('s')}_id" if prev.isalpha() else "id"
            if pname in params:
                pname = f"{pname}_{len(params) + 1}"
            params.append(pname)
            out.append(f"{{{pname}}}")
        else:
            out.append(seg)
    norm = "/".join(out) or "/"
    if not norm.startswith("/"):
        norm = "/" + norm
    return norm, params


def _infer_json_schema(val: Any, depth: int = 0) -> dict[str, Any]:
    if val is None:
        return {"nullable": True}
    if isinstance(val, bool):
        return {"type": "boolean"}
    if isinstance(val, int):
        return {"type": "integer"}
    if isinstance(val, float):
        return {"type": "number"}
    if isinstance(val, str):
        return {"type": "string"}
    if depth >= 6:
        return {"type": "object" if isinstance(val, dict) else "array"}
    if isinstance(val, list):
        if not val:
            return {"type": "array", "items": {}}
        item_schema = _infer_json_schema(val[0], depth + 1)
        for item in val[1:10]:
            item_schema = _merge_schema(item_schema, _infer_json_schema(item, depth + 1))
        return {"type": "array", "items": item_schema}
    if isinstance(val, dict):
        props: dict[str, Any] = {}
        for k, v in list(val.items())[:50]:
            props[str(k)] = _infer_json_schema(v, depth + 1)
        return {"type": "object", "properties": props}
    return {}


def _merge_schema(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    if not a:
        return b
    if not b or a == b:
        return a
    if a.get("type") == "object" and b.get("type") == "object":
        props = dict(a.get("properties") or {})
        for k, v in (b.get("properties") or {}).items():
            props[k] = _merge_schema(props[k], v) if k in props else v
        return {"type": "object", "properties": props}
    if a.get("type") == "array" and b.get("type") == "array":
        return {"type": "array", "items": _merge_schema(a.get("items") or {}, b.get("items") or {})}
    if a.get("nullable") or b.get("nullable"):
        base = dict(b if a.get("nullable") and not a.get("type") else a)
        base["nullable"] = True
        return base
    return a


def flows_to_openapi(
    store,
    rows: list,
    *,
    title: str = "Spider Captured API",
    version: str = "1.0.0",
) -> dict[str, Any]:
    servers: list[str] = []
    paths: dict[str, dict[str, Any]] = {}

    for row in rows:
        d = dict(row)
        scheme = d.get("scheme") or "https"
        host = d.get("host") or "example.com"
        port = d.get("port")
        default_port = 443 if scheme == "https" else 80
        srv = f"{scheme}://{host}" + (f":{port}" if port and port != default_port else "")
        if srv not in servers:
            servers.append(srv)

        norm_path, path_params = normalize_openapi_path(d.get("path") or "/")
        method = (d.get("method") or "GET").lower()
        if method not in ("get", "post", "put", "patch", "delete", "head", "options"):
            continue

        path_item = paths.setdefault(norm_path, {})
        op = path_item.setdefault(
            method,
            {
                "summary": f"{method.upper()} {norm_path}",
                "parameters": [],
                "responses": {},
            },
        )

        # Path parameters
        existing_params = {(p["in"], p["name"]) for p in op["parameters"]}
        for pname in path_params:
            if ("path", pname) not in existing_params:
                op["parameters"].append({"name": pname, "in": "path", "required": True, "schema": {"type": "string"}})
                existing_params.add(("path", pname))

        # Query parameters
        for qk, qv in parse_qsl(d.get("query") or "", keep_blank_values=True):
            if ("query", qk) not in existing_params:
                op["parameters"].append(
                    {"name": qk, "in": "query", "required": False, "schema": {"type": "string"}, "example": qv}
                )
                existing_params.add(("query", qk))

        # Request body
        req_body = store.read_body(row, "req")
        if req_body and method in ("post", "put", "patch", "delete"):
            req_headers = json.loads(d.get("req_headers") or "[]")
            req_ct = next((v for k, v in req_headers if k.lower() == "content-type"), "application/json")
            mime = req_ct.split(";")[0].strip() or "application/json"
            rb = op.setdefault("requestBody", {"content": {}})
            try:
                jdoc = json.loads(req_body.decode("utf-8"))
                cur_schema = (rb["content"].get(mime) or {}).get("schema") or {}
                rb["content"][mime] = {
                    "schema": _merge_schema(cur_schema, _infer_json_schema(jdoc)),
                    "example": jdoc,
                }
            except (ValueError, UnicodeDecodeError):
                rb["content"].setdefault(mime, {"schema": {"type": "string"}})

        # Response body
        status = str(d.get("status") or 200)
        resp_body = store.read_body(row, "resp")
        resp_ct = (d.get("content_type") or "application/json").split(";")[0].strip() or "application/json"
        resp_obj = op["responses"].setdefault(status, {"description": f"HTTP {status}"})
        if resp_body:
            content = resp_obj.setdefault("content", {})
            try:
                jdoc = json.loads(resp_body.decode("utf-8"))
                cur_schema = (content.get(resp_ct) or {}).get("schema") or {}
                content[resp_ct] = {
                    "schema": _merge_schema(cur_schema, _infer_json_schema(jdoc)),
                    "example": jdoc,
                }
            except (ValueError, UnicodeDecodeError):
                content.setdefault(resp_ct, {"schema": {"type": "string"}})

    return {
        "openapi": "3.0.3",
        "info": {
            "title": title,
            "version": version,
            "description": f"Generated by Spider v{__version__} from {len(rows)} captured flow(s).",
        },
        "servers": [{"url": u} for u in servers] or [{"url": "https://api.example.com"}],
        "paths": paths,
    }
