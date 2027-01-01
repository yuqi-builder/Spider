"""Control API + SSE + static web UI."""

from __future__ import annotations

import asyncio
import base64
import json
import os
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import yaml
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response, StreamingResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from .. import __version__, config
from ..rulebuild import rule_to_yaml_obj, rules_from_yaml
from . import setup as setup_mod
from .analysis import diff_flows, evaluate_assertions, flow_to_curl, flows_to_har, import_har_entries
from .breakpoints import BreakpointManager
from .codegen import LANGUAGES as CODEGEN_LANGUAGES
from .codegen import generate_code, parse_curl_command
from .common import (
    EventBus,
    build_url,
    filter_flows_by_content,
    flow_detail,
    flow_pred,
    header_value,
    match_spec_pred,
    sql_filters,
    summary,
)
from .llm import build_vcr_rule_from_flow
from .openapi import flows_to_openapi
from .rules import RuleEngine, RuleError
from .scripts import SCRIPT_TEMPLATES, ScriptEngine
from .settings import THROTTLE_PRESETS, SettingsManager, parse_upstream_proxy, validate_upstream_not_self
from .store import Store


class _NoCacheStaticFiles(StaticFiles):
    async def get_response(self, path: str, scope):
        resp = await super().get_response(path, scope)
        resp.headers["Cache-Control"] = "no-cache"
        return resp


def _resolve_static_dir() -> Path:
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        p = Path(meipass) / "spider" / "static"
        if p.exists():
            return p
    return Path(__file__).resolve().parent.parent / "static"


STATIC_DIR = _resolve_static_dir()
ALLOWED_HOSTS = {"127.0.0.1", "localhost", "[::1]", "::1"}


@dataclass
class AppState:
    store: Store
    engine: RuleEngine
    bus: EventBus
    token: str
    settings: SettingsManager = field(default_factory=SettingsManager)
    breakpoints: BreakpointManager | None = None
    scripts: ScriptEngine | None = None
    proxy_host: str = config.DEFAULT_HOST
    proxy_port: int = config.DEFAULT_PROXY_PORT
    api_host: str = config.DEFAULT_HOST
    api_port: int = config.DEFAULT_API_PORT
    cert_port: int = config.DEFAULT_CERT_PORT
    set_lan_enabled: Callable[[bool], Any] | None = None
    reload_proxy_mode: Callable[[], Any] | None = None
    request_shutdown: Callable[[], None] | None = None
    started_at: float = field(default_factory=time.time)


def err(code: str, message: str, status: int = 400, hint: str | None = None) -> JSONResponse:
    e: dict[str, Any] = {"code": code, "message": message}
    if hint:
        e["hint"] = hint
    return JSONResponse({"error": e}, status_code=status)


def _bool(v: str | None) -> bool:
    return str(v).lower() in ("1", "true", "yes", "on") if v is not None else False


def _int(v: Any, default: int) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def create_app(state: AppState) -> Starlette:
    store, engine, bus, settings = state.store, state.engine, state.bus, state.settings
    breakpoints = state.breakpoints or BreakpointManager(store, on_change=lambda ev, p: bus.publish(ev, p))
    scripts = state.scripts or ScriptEngine(store, on_event=lambda ev, p: bus.publish(ev, p))

    def _effective_redact(qp) -> tuple[bool, list[str], list[str]]:
        s = settings.get()
        if qp.get("raw") is not None and _bool(qp.get("raw")):
            return False, [], []
        if qp.get("redact") is not None:
            on = _bool(qp.get("redact"))
        else:
            on = bool(s.get("redact"))
        return on, list(s.get("redact_headers") or []), list(s.get("redact_fields") or [])

    async def read_json(request: Request) -> dict:
        try:
            body = await request.body()
            return json.loads(body) if body else {}
        except ValueError as e:
            raise RuleError(f"invalid JSON body: {e}", "BAD_REQUEST") from e

    # ------------------------------------------------------------ status & shutdown
    async def status(request: Request):
        s = settings.get()
        return JSONResponse(
            {
                "version": __version__,
                "pid": os.getpid(),
                "proxy": f"{state.proxy_host}:{state.proxy_port}",
                "proxy_host": state.proxy_host,
                "proxy_port": state.proxy_port,
                "ui": f"http://{state.api_host}:{state.api_port}/",
                "started_at": state.started_at,
                "uptime_s": round(time.time() - state.started_at),
                "flows": store.count_flows(),
                "rules": {"total": len(engine.rules), "active": engine.active_count()},
                "breakpoints": {
                    "total": len(breakpoints.rules),
                    "enabled": sum(1 for r in breakpoints.rules.values() if r["enabled"]),
                    "pending": len(breakpoints.list_pending()),
                },
                "scripts": {
                    "total": len(scripts.scripts),
                    "enabled": sum(1 for r in scripts.scripts.values() if r["enabled"]),
                },
                "recording": s["recording"],
                "no_caching": bool(s.get("no_caching")),
                "local_capture": bool(s.get("local_capture")),
                "socks_port": int(s.get("socks_port") or 0),
                "throttle_enabled": bool((s.get("throttle") or {}).get("enabled")),
                "redact": s["redact"],
                "upstream_proxy": s.get("upstream_proxy") or "",
                "active_session": s["active_session"],
                "sessions": store.list_sessions(),
                "cert": str(config.ca_cert_path()),
                "data_dir": str(config.home()),
            }
        )

    async def shutdown(request: Request):
        if state.request_shutdown:
            asyncio.get_running_loop().call_later(0.05, state.request_shutdown)
            return JSONResponse({"shutting_down": True, "pid": os.getpid()})
        return err("UNSUPPORTED", "shutdown handler not configured", 501)

    # ------------------------------------------------------------ settings & sessions
    async def settings_get(request: Request):
        return JSONResponse(settings.get())

    async def settings_update(request: Request):
        payload = await read_json(request)
        prev = settings.get()
        if "upstream_proxy" in payload or "upstream_auth" in payload:
            raw_u = payload["upstream_proxy"] if "upstream_proxy" in payload else prev.get("upstream_proxy", "")
            raw_a = payload["upstream_auth"] if "upstream_auth" in payload else prev.get("upstream_auth", "")
            try:
                clean_u, _ = parse_upstream_proxy(raw_u, raw_a)
                validate_upstream_not_self(clean_u, state.proxy_port, extra_hosts=(setup_mod.detect_lan_ip(),))
            except ValueError as e:
                return err("BAD_REQUEST", str(e))
        try:
            updated = settings.update(payload)
        except ValueError as e:
            return err("BAD_REQUEST", str(e))
        mode_keys = (
            "upstream_proxy",
            "upstream_auth",
            "local_capture",
            "local_capture_apps",
            "socks_port",
            "reverse_proxies",
        )
        mode_changed = any(updated.get(k) != prev.get(k) for k in mode_keys)
        if mode_changed and state.reload_proxy_mode is not None:
            try:
                res = state.reload_proxy_mode()
                if asyncio.iscoroutine(res):
                    await res
            except Exception as e:
                settings.update({k: prev.get(k) for k in mode_keys if k in prev})
                return err("PROXY_MODE_ERROR", f"failed to apply proxy mode settings: {e}", 500)
        if updated.get("max_flows"):
            await asyncio.to_thread(store.prune_flows, int(updated["max_flows"]))
        bus.publish("settings", updated)
        return JSONResponse(updated)

    async def sessions_list(request: Request):
        s = settings.get()
        return JSONResponse({"active": s["active_session"], "sessions": store.list_sessions()})

    # ------------------------------------------------------------ marks & baseline
    async def marks_list(request: Request):
        sess = request.query_params.get("session")
        items = store.list_marks(session=sess)
        return JSONResponse({"total": len(items), "items": items})

    async def marks_create(request: Request):
        payload = await read_json(request)
        name = (payload.get("name") or "").strip() or f"mark-{int(time.time())}"
        sess = payload.get("session") or settings.get().get("active_session") or config.DEFAULT_SESSION
        meta = payload.get("meta")
        mk = store.create_mark(name=name, session=sess, meta=meta)
        bus.publish("mark", mk)
        return JSONResponse(mk, status_code=201)

    async def marks_clear(request: Request):
        sess = request.query_params.get("session")
        n = store.clear_marks(session=sess)
        return JSONResponse({"deleted": n})

    async def mark_delete(request: Request):
        ref = request.path_params["ref"]
        if not store.delete_mark(ref):
            return err("MARK_NOT_FOUND", f"mark {ref} not found", 404)
        return JSONResponse({"deleted": ref})

    async def baseline_list(request: Request):
        sess = request.query_params.get("session")
        items = store.list_baseline(session=sess)
        return JSONResponse({"total": len(items), "items": items})

    async def baseline_record(request: Request):
        payload = await read_json(request)
        sess = payload.get("session") or settings.get().get("active_session") or config.DEFAULT_SESSION
        f: dict[str, Any] = {}
        if payload.get("session"):
            f["session"] = payload["session"]
        if payload.get("since"):
            f["since"] = config.parse_duration(payload["since"])
        if payload.get("since_mark"):
            mk = store.get_mark(payload["since_mark"], session=payload.get("session"))
            if not mk:
                return err("MARK_NOT_FOUND", f"mark {payload['since_mark']} not found", 404)
            f["seq_gt"] = mk["flow_seq"]
        where, params = sql_filters(f)
        _, rows = store.query_flows(where, params, limit=2000, offset=0, order="DESC")
        entries = [(r["method"], r["host"], r["path"]) for r in rows]
        added = store.record_baseline(entries, session=sess)
        return JSONResponse({"recorded": len(added), "signatures": added, "session": sess})

    async def baseline_clear(request: Request):
        sess = request.query_params.get("session")
        n = store.clear_baseline(session=sess)
        return JSONResponse({"deleted": n})

    # ------------------------------------------------------------ flows
    def filters_from(qp) -> dict:
        f: dict[str, Any] = {
            k: qp.get(k) for k in ("host", "method", "path", "status", "q", "rule", "after", "session")
        }
        if qp.get("since"):
            f["since"] = config.parse_duration(qp["since"])
        f["mocked"] = _bool(qp.get("mocked"))
        f["ws_only"] = _bool(qp.get("ws_only"))
        f["llm_only"] = _bool(qp.get("llm_only"))
        if qp.get("since_mark"):
            mk = store.get_mark(qp["since_mark"], session=f.get("session"))
            if not mk:
                raise RuleError(f"mark {qp['since_mark']} not found", "MARK_NOT_FOUND")
            f["seq_gt"] = mk["flow_seq"]
        if qp.get("between"):
            parts = [p.strip() for p in qp["between"].split(",", 1)]
            if len(parts) != 2 or not parts[0] or not parts[1]:
                raise ValueError("between must be 'markA,markB'")
            m1 = store.get_mark(parts[0], session=f.get("session"))
            m2 = store.get_mark(parts[1], session=f.get("session"))
            if not m1:
                raise RuleError(f"mark {parts[0]} not found", "MARK_NOT_FOUND")
            if not m2:
                raise RuleError(f"mark {parts[1]} not found", "MARK_NOT_FOUND")
            f["seq_gt"] = m1["flow_seq"]
            f["seq_le"] = m2["flow_seq"]
        if _bool(qp.get("exclude_baseline")):
            f["exclude_signatures"] = store.baseline_signatures(session=f.get("session"))
        return f

    async def flows_list(request: Request):
        qp = request.query_params
        try:
            f = filters_from(qp)
            where, params = sql_filters(f)
        except ValueError as e:
            return err("BAD_REQUEST", str(e))
        limit = max(1, min(_int(qp.get("limit"), 20), 1000))
        offset = max(0, _int(qp.get("offset"), 0))
        order = "ASC" if qp.get("order") == "asc" else "DESC"
        body_q = (qp.get("body_q") or "").strip() or None
        header_q = (qp.get("header_q") or "").strip() or None
        if body_q or header_q:
            scan_limit = max(limit + offset, 500)
            rows = await asyncio.to_thread(store.query_flows_full, where, params, scan_limit, 0, order)
            try:
                matched = await asyncio.to_thread(
                    filter_flows_by_content, store, rows, body_q=body_q, header_q=header_q
                )
            except RuleError as e:
                return err(e.code, str(e))
            total = len(matched)
            page = matched[offset : offset + limit]
            return JSONResponse({"total": total, "truncated": total > offset + len(page), "items": page})
        total, rows = store.query_flows(where, params, limit, offset, order)
        return JSONResponse(
            {"total": total, "truncated": total > offset + len(rows), "items": [summary(r) for r in rows]}
        )

    async def flows_clear(request: Request):
        sess = request.query_params.get("session")
        n = store.clear_flows(session=sess)
        bus.publish("clear", {"deleted": n, "session": sess})
        return JSONResponse({"deleted": n, "session": sess})

    async def flows_diff_ep(request: Request):
        qp = request.query_params
        a_id, b_id = qp.get("a"), qp.get("b")
        if not a_id or not b_id:
            return err("BAD_REQUEST", "query parameters 'a' and 'b' flow IDs are required")
        ra, rb = store.get_flow(a_id), store.get_flow(b_id)
        if not ra:
            return err("FLOW_NOT_FOUND", f"flow {a_id} not found", 404)
        if not rb:
            return err("FLOW_NOT_FOUND", f"flow {b_id} not found", 404)
        redact, rh, rf = _effective_redact(qp)
        return JSONResponse(diff_flows(store, ra, rb, redact=redact, redact_headers_list=rh, redact_fields_list=rf))

    async def flows_export_har(request: Request):
        qp = request.query_params
        try:
            f = filters_from(qp)
            where, params = sql_filters(f)
        except ValueError as e:
            return err("BAD_REQUEST", str(e))
        limit = max(1, min(_int(qp.get("limit"), 500), 2000))
        rows = store.query_flows_full(where, params, limit=limit, offset=0, order="ASC")
        har = flows_to_har(store, rows, url_builder=build_url)
        headers = {}
        if _bool(qp.get("download")):
            headers["Content-Disposition"] = 'attachment; filename="spider-flows.har"'
        return Response(
            json.dumps(har, ensure_ascii=False, indent=2),
            media_type="application/json",
            headers=headers,
        )

    async def flows_import_har(request: Request):
        payload = await read_json(request)
        sess = request.query_params.get("session") or settings.get().get("active_session") or config.DEFAULT_SESSION
        max_flows = int(settings.get().get("max_flows") or 0)
        try:
            ids = await asyncio.to_thread(import_har_entries, store, payload, sess, max_flows)
        except ValueError as e:
            return err("BAD_REQUEST", str(e))
        bus.publish("har_import", {"imported": len(ids), "ids": ids})
        return JSONResponse({"imported": len(ids), "ids": ids}, status_code=201)

    async def flow_show(request: Request):
        fid = request.path_params["id"]
        row = store.get_flow(fid)
        if not row:
            return err("FLOW_NOT_FOUND", f"flow {fid} not found", 404, "run `spider flows list`")
        qp = request.query_params
        view = qp.get("view", "full")
        side = qp.get("side", "both")
        if side not in ("both", "req", "resp"):
            return err("BAD_REQUEST", "side must be req, resp or both")
        shape = view == "shape" or _bool(qp.get("shape"))
        headers = view in ("full", "headers") or _bool(qp.get("headers"))
        body = view in ("full", "body") or _bool(qp.get("body"))
        if view == "summary":
            headers = _bool(qp.get("headers"))
            body = _bool(qp.get("body"))
        max_bytes = max(0, _int(qp.get("max_bytes"), 4096))
        redact, rh, rf = _effective_redact(qp)
        return JSONResponse(
            flow_detail(
                store,
                row,
                headers=headers,
                body=body,
                side=side,
                max_bytes=max_bytes,
                path=qp.get("path"),
                shape=shape,
                redact=redact,
                redact_headers_list=rh,
                redact_fields_list=rf,
            )
        )

    async def flow_body(request: Request):
        fid = request.path_params["id"]
        row = store.get_flow(fid)
        if not row:
            return err("FLOW_NOT_FOUND", f"flow {fid} not found", 404)
        side = request.query_params.get("side", "resp")
        data = store.read_body(row, "req" if side == "req" else "resp")
        if side == "req":
            ct = header_value(json.loads(row["req_headers"] or "[]"), "content-type")
        else:
            ct = row["content_type"]
        headers = {}
        if _bool(request.query_params.get("download")):
            headers["Content-Disposition"] = f'attachment; filename="{fid}.{side}"'
        return Response(data, media_type=ct or "application/octet-stream", headers=headers)

    async def flow_curl(request: Request):
        fid = request.path_params["id"]
        row = store.get_flow(fid)
        if not row:
            return err("FLOW_NOT_FOUND", f"flow {fid} not found", 404)
        return JSONResponse({"id": fid, "curl": flow_to_curl(store, row, url_builder=build_url)})

    async def flow_codegen(request: Request):
        fid = request.path_params["id"]
        row = store.get_flow(fid)
        if not row:
            return err("FLOW_NOT_FOUND", f"flow {fid} not found", 404)
        lang = request.query_params.get("lang") or "curl"
        d = dict(row)
        req_headers = json.loads(d["req_headers"] or "[]")
        body = store.read_body(row, "req")
        try:
            code = generate_code(
                lang,
                method=d["method"] or "GET",
                url=build_url(d),
                headers=req_headers,
                body=body,
                http_version=d.get("http_version") or "HTTP/1.1",
            )
        except ValueError as e:
            return err("BAD_REQUEST", str(e))
        return JSONResponse({"id": fid, "lang": lang, "code": code, "languages": CODEGEN_LANGUAGES})

    async def codegen_languages(request: Request):
        return JSONResponse({"languages": CODEGEN_LANGUAGES, "throttle_presets": THROTTLE_PRESETS})

    async def flows_export_openapi(request: Request):
        qp = request.query_params
        try:
            f = filters_from(qp)
            where, params = sql_filters(f)
        except ValueError as e:
            return err("BAD_REQUEST", str(e))
        limit = max(1, min(_int(qp.get("limit"), 500), 2000))
        rows = store.query_flows_full(where, params, limit=limit, offset=0, order="ASC")
        spec = flows_to_openapi(
            store,
            rows,
            title=qp.get("title") or "Spider Captured API",
            version=qp.get("version") or "1.0.0",
        )
        fmt = (qp.get("format") or "yaml").lower()
        headers = {}
        if fmt == "json":
            if _bool(qp.get("download")):
                headers["Content-Disposition"] = 'attachment; filename="spider-openapi.json"'
            return Response(json.dumps(spec, ensure_ascii=False, indent=2), media_type="application/json", headers=headers)
        if _bool(qp.get("download")):
            headers["Content-Disposition"] = 'attachment; filename="spider-openapi.yaml"'
        return Response(
            yaml.safe_dump(spec, sort_keys=False, allow_unicode=True),
            media_type="text/yaml; charset=utf-8",
            headers=headers,
        )

    async def flows_parse_curl(request: Request):
        payload = await read_json(request)
        try:
            parsed = parse_curl_command(str(payload.get("curl") or ""))
        except ValueError as e:
            return err("BAD_REQUEST", str(e))
        return JSONResponse(parsed)

    async def flows_compose(request: Request):
        payload = await read_json(request)
        if payload.get("curl") and not payload.get("url"):
            try:
                parsed = parse_curl_command(str(payload["curl"]))
            except ValueError as e:
                return err("BAD_REQUEST", str(e))
            payload = {**parsed, **{k: v for k, v in payload.items() if k != "curl" and v is not None}}

        method = str(payload.get("method") or "GET").upper()
        url = str(payload.get("url") or "").strip()
        if not url:
            return err("BAD_REQUEST", "url is required")
        if "://" not in url:
            url = "https://" + url

        raw_h = payload.get("headers") or {}
        if isinstance(raw_h, dict):
            hdrs = {str(k): str(v) for k, v in raw_h.items() if str(k).strip()}
        elif isinstance(raw_h, list):
            hdrs = {str(k): str(v) for k, v in raw_h if str(k).strip()}
        else:
            return err("BAD_REQUEST", "headers must be an object or list of pairs")

        if payload.get("session"):
            hdrs["X-Spider-Session"] = str(payload["session"])

        if "body_json" in payload and payload["body_json"] is not None:
            content = json.dumps(payload["body_json"], ensure_ascii=False).encode("utf-8")
            if not any(k.lower() == "content-type" for k in hdrs):
                hdrs["Content-Type"] = "application/json; charset=utf-8"
        elif payload.get("body") is not None:
            content = str(payload["body"]).encode("utf-8")
        else:
            content = b""

        proxy_url = f"http://127.0.0.1:{state.proxy_port}"
        timeout = float(payload.get("timeout") or 30)
        q = bus.subscribe()
        new_flow: dict[str, Any] | None = None
        try:
            async with httpx.AsyncClient(proxy=proxy_url, verify=False, timeout=timeout) as client:
                r = await client.request(method, url, headers=hdrs, content=content)
            deadline = time.monotonic() + 1.5
            while time.monotonic() < deadline:
                try:
                    ev, ev_data = await asyncio.wait_for(q.get(), timeout=max(0.05, deadline - time.monotonic()))
                except TimeoutError:
                    break
                if ev == "flow" and ev_data.get("method") == method:
                    new_flow = summary(ev_data)
                    break
        except httpx.HTTPError as e:
            return err("COMPOSE_FAILED", f"compose request failed: {e}", 502)
        finally:
            bus.unsubscribe(q)

        return JSONResponse(
            {
                "status": r.status_code,
                "size": len(r.content),
                "headers": [[k, v] for k, v in r.headers.multi_items()],
                "mocked_by": r.headers.get("x-spider-mock"),
                "flow": new_flow,
            }
        )

    async def flow_ws_messages(request: Request):
        fid = request.path_params["id"]
        row = store.get_flow(fid)
        if not row:
            return err("FLOW_NOT_FOUND", f"flow {fid} not found", 404)
        qp = request.query_params
        limit = max(1, min(_int(qp.get("limit"), 200), 1000))
        offset = max(0, _int(qp.get("offset"), 0))
        total, items = store.get_ws_messages(fid, limit=limit, offset=offset)
        return JSONResponse({"flow_id": fid, "total": total, "items": items})

    async def flow_replay(request: Request):
        fid = request.path_params["id"]
        row = store.get_flow(fid)
        if not row:
            return err("FLOW_NOT_FOUND", f"flow {fid} not found", 404)
        payload = await read_json(request)
        d = dict(row)
        method = (payload.get("method") or d["method"] or "GET").upper()
        url = payload.get("url") or build_url(d)

        if "headers" in payload and payload["headers"] is not None:
            raw_h = payload["headers"]
            if isinstance(raw_h, dict):
                hdrs = {str(k): str(v) for k, v in raw_h.items()}
            else:
                hdrs = {str(k): str(v) for k, v in raw_h}
        else:
            hdrs = {}
            for k, v in json.loads(d["req_headers"] or "[]"):
                if k.lower() in ("host", "content-length", "connection", "proxy-connection", "transfer-encoding"):
                    continue
                hdrs[k] = v

        if payload.get("session"):
            hdrs["X-Spider-Session"] = str(payload["session"])
        elif d.get("session") and d["session"] != config.DEFAULT_SESSION:
            hdrs["X-Spider-Session"] = d["session"]

        if "body_json" in payload and payload["body_json"] is not None:
            content = json.dumps(payload["body_json"], ensure_ascii=False).encode("utf-8")
            if not any(k.lower() == "content-type" for k in hdrs):
                hdrs["Content-Type"] = "application/json; charset=utf-8"
        elif "body" in payload and payload["body"] is not None:
            content = str(payload["body"]).encode("utf-8")
        else:
            content = store.read_body(row, "req")

        proxy_url = f"http://127.0.0.1:{state.proxy_port}"
        timeout = float(payload.get("timeout") or 30)
        q = bus.subscribe()
        new_flow: dict[str, Any] | None = None
        try:
            async with httpx.AsyncClient(proxy=proxy_url, verify=False, timeout=timeout) as client:
                r = await client.request(method, url, headers=hdrs, content=content)
            # Briefly collect newly recorded flow event from bus
            deadline = time.monotonic() + 1.5
            while time.monotonic() < deadline:
                try:
                    ev, ev_data = await asyncio.wait_for(q.get(), timeout=max(0.05, deadline - time.monotonic()))
                except TimeoutError:
                    break
                if ev == "flow" and ev_data.get("method") == method:
                    new_flow = summary(ev_data)
                    break
        except httpx.HTTPError as e:
            return err("REPLAY_FAILED", f"replay request failed: {e}", 502)
        finally:
            bus.unsubscribe(q)

        return JSONResponse(
            {
                "replayed_from": fid,
                "status": r.status_code,
                "size": len(r.content),
                "mocked_by": r.headers.get("x-spider-mock"),
                "flow": new_flow,
            }
        )

    async def flows_assert(request: Request):
        payload = await read_json(request)
        if payload.get("flow_id"):
            row = store.get_flow(payload["flow_id"])
            rows = [row] if row else []
        else:
            f: dict[str, Any] = {k: payload.get(k) for k in ("host", "method", "path", "rule", "session")}
            if payload.get("since"):
                f["since"] = config.parse_duration(payload["since"])
            if payload.get("since_mark"):
                mk = store.get_mark(payload["since_mark"], session=f.get("session"))
                if not mk:
                    return err("MARK_NOT_FOUND", f"mark {payload['since_mark']} not found", 404)
                f["seq_gt"] = mk["flow_seq"]
            if payload.get("mocked") is True:
                f["mocked"] = True
            where, params = sql_filters(f)
            rows = store.query_flows_full(where, params, limit=500, offset=0, order="ASC")
            spec = payload.get("match")
            if spec:
                rows = [r for r in rows if match_spec_pred(spec, dict(r))]

        result = evaluate_assertions(store, rows, payload)
        return JSONResponse(result)

    async def flows_stream(request: Request):
        try:
            f = filters_from(request.query_params)
        except ValueError as e:
            return err("BAD_REQUEST", str(e))
        q = bus.subscribe()

        async def gen():
            try:
                yield ": connected\n\n"
                while True:
                    try:
                        event, data = await asyncio.wait_for(q.get(), timeout=15)
                    except TimeoutError:
                        if await request.is_disconnected():
                            break
                        yield ": ping\n\n"
                        continue
                    if event == "flow":
                        if not flow_pred(f, data):
                            continue
                        data = summary(data)
                    yield f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
            finally:
                bus.unsubscribe(q)

        return StreamingResponse(
            gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
        )

    async def flows_wait(request: Request):
        payload = await read_json(request)
        spec = payload.get("match")
        timeout = float(payload.get("timeout") or 30)
        f = {k: payload.get(k) for k in ("host", "method", "path", "status", "rule", "session")}
        f["mocked"] = bool(payload.get("mocked"))

        def ok(d: dict) -> bool:
            if spec and not match_spec_pred(spec, d):
                return False
            return flow_pred(f, d)

        q = bus.subscribe()
        try:
            since = payload.get("since")
            if since:
                total, rows = store.query_flows(
                    *sql_filters({"since": config.parse_duration(since), "session": f.get("session")}),
                    limit=1000,
                    offset=0,
                    order="ASC",
                )
                for r in rows:
                    full = dict(store.get_flow(r["id"]))
                    if ok(full):
                        return JSONResponse({"flow": summary(full)})
            deadline = time.monotonic() + timeout
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                try:
                    event, data = await asyncio.wait_for(q.get(), timeout=remaining)
                except TimeoutError:
                    break
                if event == "flow" and ok(data):
                    return JSONResponse({"flow": summary(data)})
        finally:
            bus.unsubscribe(q)
        return err("TIMEOUT", f"no matching flow within {timeout:g}s", 408, "check the match pattern and proxy config")

    # ------------------------------------------------------------ rules
    async def rules_list(request: Request):
        qp = request.query_params
        items = engine.list(
            group=qp.get("group"),
            status=qp.get("status"),
            session=qp.get("session"),
            compact=_bool(qp.get("compact")),
        )
        return JSONResponse({"total": len(items), "items": items})

    async def rules_create(request: Request):
        payload = await read_json(request)
        src = payload.pop("source", None) or request.headers.get("x-spider-client", "api")
        rule = engine.create(payload, source=src)
        if _bool(request.query_params.get("compact")):
            rule = engine.compact(engine.rules[rule["id"]])
        return JSONResponse(rule, status_code=201)

    async def rules_clear(request: Request):
        qp = request.query_params
        group = qp.get("group")
        sess = qp.get("session")
        if _bool(qp.get("disable_only")):
            return JSONResponse({"disabled": engine.disable_all(group=group, session=sess), "group": group, "session": sess})
        ids = engine.delete_all(group=group, session=sess)
        return JSONResponse({"deleted": len(ids), "ids": ids, "group": group, "session": sess})

    async def rules_batch(request: Request):
        payload = await read_json(request)
        op = payload.get("op")
        group = payload.get("group")
        sess = payload.get("session")
        ids = payload.get("ids")
        if op == "create":
            items = payload.get("rules") or []
            src = payload.get("source") or request.headers.get("x-spider-client", "api")
            created = []
            for item in items:
                if group and not item.get("group"):
                    item = {**item, "group": group}
                if sess and not item.get("session"):
                    item = {**item, "session": sess}
                r = engine.create(item, source=src)
                created.append(engine.compact(engine.rules[r["id"]]))
            return JSONResponse({"created": len(created), "items": created}, status_code=201)
        if op == "enable":
            changed = engine.set_enabled_bulk(True, ids=ids, group=group, session=sess)
            return JSONResponse({"enabled": len(changed), "ids": changed})
        if op == "disable":
            changed = engine.set_enabled_bulk(False, ids=ids, group=group, session=sess)
            return JSONResponse({"disabled": len(changed), "ids": changed})
        if op == "delete":
            if ids is not None:
                deleted = [engine.delete(rid)["id"] for rid in ids]
            else:
                deleted = engine.delete_all(group=group, session=sess)
            return JSONResponse({"deleted": len(deleted), "ids": deleted})
        return err("BAD_REQUEST", "op must be one of: create, enable, disable, delete")

    async def rules_export_yaml(request: Request):
        qp = request.query_params
        items = engine.list(group=qp.get("group"), session=qp.get("session"))
        doc = {"rules": [rule_to_yaml_obj(r) for r in items]}
        text = yaml.safe_dump(doc, sort_keys=False, allow_unicode=True)
        headers = {}
        if _bool(qp.get("download")):
            headers["Content-Disposition"] = 'attachment; filename="spider-rules.yaml"'
        return Response(text, media_type="text/yaml; charset=utf-8", headers=headers)

    async def rules_import_yaml(request: Request):
        ct = (request.headers.get("content-type") or "").lower()
        group = request.query_params.get("group")
        sess = request.query_params.get("session")
        disabled = _bool(request.query_params.get("disabled"))
        if "json" in ct:
            payload = await read_json(request)
            text = str(payload.get("yaml") or "")
            group = payload.get("group") or group
            sess = payload.get("session") or sess
            disabled = bool(payload.get("disabled", disabled))
        else:
            text = (await request.body()).decode("utf-8", errors="replace")
        try:
            items = rules_from_yaml(text, base=None)
        except Exception as e:
            return err("INVALID_RULE", str(e))
        src = request.headers.get("x-spider-client", "web")
        created = []
        for item in items:
            if group and not item.get("group"):
                item = {**item, "group": group}
            if sess and not item.get("session"):
                item = {**item, "session": sess}
            if disabled:
                item = {**item, "enabled": False}
            r = engine.create(item, source=src)
            created.append(engine.compact(engine.rules[r["id"]]))
        return JSONResponse({"loaded": len(created), "items": created}, status_code=201)

    async def rule_solo(request: Request):
        payload = await read_json(request)
        return JSONResponse(engine.solo(request.path_params["id"], all_rules=bool(payload.get("all"))))

    async def rule_get(request: Request):
        rid = request.path_params["id"]
        r = engine.get(rid)
        if not r:
            return err("RULE_NOT_FOUND", f"rule {rid} not found", 404, "run `spider mock list`")
        return JSONResponse(r)

    async def rule_update(request: Request):
        payload = await read_json(request)
        return JSONResponse(engine.update(request.path_params["id"], payload))

    async def rule_delete(request: Request):
        return JSONResponse(engine.delete(request.path_params["id"]))

    async def rule_hits(request: Request):
        rid = request.path_params["id"]
        r = engine.get(rid)
        if not r:
            return err("RULE_NOT_FOUND", f"rule {rid} not found", 404)
        return JSONResponse(
            {"id": rid, "hits": r["hits"], "times": r["times"], "status": r["status"], "flows": store.flows_for_rule(rid)}
        )

    async def rule_from_flow(request: Request):
        fid = request.path_params["id"]
        row = store.get_flow(fid)
        if not row:
            return err("FLOW_NOT_FOUND", f"flow {fid} not found", 404)
        if row["status"] is None:
            return err("BAD_REQUEST", f"flow {fid} has no response to mock from")
        payload = await read_json(request)
        d = dict(row)
        default_port = {"http": 80, "https": 443}.get(d["scheme"])
        hostport = d["host"] + (f":{d['port']}" if d["port"] and d["port"] != default_port else "")
        url = f"{d['scheme']}://{hostport}{d['path']}"
        if payload.get("with_query") and d.get("query"):
            url += "?" + d["query"]
        match = {"method": d["method"], "url": url}
        ops = payload.get("patch") or payload.get("ops") or []
        if isinstance(ops, str):
            ops = [ops]
        if ops or payload.get("merge") is not None:
            action: dict[str, Any] = {"type": "patch", "ops": ops}
            if payload.get("merge") is not None:
                action["merge"] = payload["merge"]
        else:
            body = store.read_body(row, "resp")
            action = {"type": "replace", "status": d["status"], "headers": {}}
            if d.get("content_type"):
                action["headers"]["Content-Type"] = d["content_type"]
            try:
                action["body"] = body.decode("utf-8")
            except UnicodeDecodeError:
                action["body_b64"] = base64.b64encode(body).decode()
        if payload.get("status"):
            action["status"] = int(payload["status"])
        if payload.get("delay_ms"):
            action["delay_ms"] = int(payload["delay_ms"])
        rule_payload = {
            "name": payload.get("name") or f"from {fid}",
            "group": payload.get("group") or None,
            "session": payload.get("session") or None,
            "match": match,
            "action": action,
            "times": payload.get("times"),
            "ttl": payload.get("ttl"),
            "priority": payload.get("priority") or 0,
            "enabled": bool(payload.get("enabled", True)),
        }
        src = payload.get("source") or request.headers.get("x-spider-client", "api")
        return JSONResponse(engine.create(rule_payload, source=src), status_code=201)

    async def rule_vcr_from_flow(request: Request):
        fid = request.path_params["id"]
        row = store.get_flow(fid)
        if not row:
            return err("FLOW_NOT_FOUND", f"flow {fid} not found", 404)
        if row["status"] is None:
            return err("BAD_REQUEST", f"flow {fid} has no response to record as VCR mock")
        payload = await read_json(request)
        rule_payload = build_vcr_rule_from_flow(
            store,
            row,
            name=payload.get("name"),
            group=payload.get("group"),
            ttl=str(payload.get("ttl") if payload.get("ttl") is not None else "0"),
        )
        if payload.get("session"):
            rule_payload["session"] = payload["session"]
        if payload.get("times"):
            rule_payload["times"] = payload["times"]
        src = payload.get("source") or request.headers.get("x-spider-client", "api")
        return JSONResponse(engine.create(rule_payload, source=src), status_code=201)

    # ------------------------------------------------------------ breakpoints
    async def bp_list(request: Request):
        items = breakpoints.list_rules()
        return JSONResponse({"total": len(items), "items": items})

    async def bp_create(request: Request):
        payload = await read_json(request)
        src = payload.pop("source", None) or request.headers.get("x-spider-client", "api")
        return JSONResponse(breakpoints.create_rule(payload, source=src), status_code=201)

    async def bp_clear(request: Request):
        return JSONResponse({"deleted": breakpoints.clear_rules()})

    async def bp_get(request: Request):
        r = breakpoints.get_rule(request.path_params["id"])
        if not r:
            return err("BREAKPOINT_NOT_FOUND", f"breakpoint {request.path_params['id']} not found", 404)
        return JSONResponse(r)

    async def bp_update(request: Request):
        payload = await read_json(request)
        return JSONResponse(breakpoints.update_rule(request.path_params["id"], payload))

    async def bp_delete(request: Request):
        return JSONResponse(breakpoints.delete_rule(request.path_params["id"]))

    async def bp_pending_list(request: Request):
        items = breakpoints.list_pending()
        return JSONResponse({"total": len(items), "items": items})

    async def bp_pending_resolve(request: Request):
        payload = await read_json(request)
        return JSONResponse(breakpoints.resolve(request.path_params["id"], payload))

    async def bp_pending_resolve_all(request: Request):
        payload = await read_json(request)
        action = str(payload.get("action") or "original")
        return JSONResponse({"resolved": breakpoints.resolve_all(action)})

    # ------------------------------------------------------------ scripts
    async def scripts_list(request: Request):
        items = scripts.list()
        return JSONResponse({"total": len(items), "items": items})

    async def scripts_create(request: Request):
        payload = await read_json(request)
        src = payload.pop("source", None) or request.headers.get("x-spider-client", "api")
        return JSONResponse(scripts.create(payload, source=src), status_code=201)

    async def scripts_templates(request: Request):
        return JSONResponse({"templates": SCRIPT_TEMPLATES})

    async def scripts_logs_get(request: Request):
        sid = request.query_params.get("script_id")
        limit = max(1, min(_int(request.query_params.get("limit"), 200), 1000))
        items = scripts.get_logs(script_id=sid, limit=limit)
        return JSONResponse({"total": len(items), "items": items})

    async def scripts_logs_clear(request: Request):
        sid = request.query_params.get("script_id")
        return JSONResponse({"deleted": scripts.clear_logs(script_id=sid)})

    async def script_get(request: Request):
        s = scripts.get(request.path_params["id"])
        if not s:
            return err("SCRIPT_NOT_FOUND", f"script {request.path_params['id']} not found", 404)
        return JSONResponse(s)

    async def script_update(request: Request):
        payload = await read_json(request)
        return JSONResponse(scripts.update(request.path_params["id"], payload))

    async def script_delete(request: Request):
        return JSONResponse(scripts.delete(request.path_params["id"]))

    async def cert(request: Request):
        p = config.ca_cert_path()
        if not p.exists():
            return err("NOT_FOUND", "CA certificate not generated yet", 404)
        return FileResponse(p, media_type="application/x-x509-ca-cert", filename="spider-ca-cert.crt")

    # ------------------------------------------------------------ setup & phone wizard
    async def setup_info(request: Request):
        lan_ip = setup_mod.detect_lan_ip()
        sp = setup_mod.sysproxy_status(state.proxy_port)
        cert_url = f"http://{lan_ip}:{state.cert_port}/" if state.cert_port else None
        return JSONResponse(
            {
                "platform": sys.platform,
                "lan_ip": lan_ip,
                "proxy_host": state.proxy_host,
                "proxy_port": state.proxy_port,
                "lan_enabled": state.proxy_host in ("0.0.0.0", "::"),
                "sysproxy": sp,
                "cert_port": state.cert_port,
                "cert_url": cert_url,
                "cert_path": str(config.ca_cert_path()),
                "adb_devices": setup_mod.adb_devices(),
                "ios_simulators": setup_mod.ios_simulators(),
                "exec_env": setup_mod.build_exec_env(state.proxy_port, state.proxy_host),
            }
        )

    async def setup_ios_sim_install(request: Request):
        payload = await read_json(request)
        udid = str(payload.get("udid") or "booted")
        try:
            res = await asyncio.to_thread(setup_mod.ios_sim_install_cert, udid)
        except RuntimeError as e:
            return err("IOS_SIM_FAILED", str(e))
        return JSONResponse(res)

    async def setup_qr(request: Request):
        lan_ip = setup_mod.detect_lan_ip()
        target = f"http://{lan_ip}:{state.cert_port}/" if state.cert_port else f"http://{lan_ip}:{state.proxy_port}"
        svg = setup_mod.make_qr_svg(target)
        return Response(svg, media_type="image/svg+xml", headers={"Cache-Control": "no-cache"})

    async def setup_sysproxy(request: Request):
        payload = await read_json(request)
        enabled = bool(payload.get("enabled"))
        try:
            res = setup_mod.toggle_sysproxy(enabled, host="127.0.0.1", port=state.proxy_port)
        except RuntimeError as e:
            return err("UNSUPPORTED", str(e))
        return JSONResponse(res)

    async def setup_lan(request: Request):
        payload = await read_json(request)
        enabled = bool(payload.get("enabled"))
        if not state.set_lan_enabled:
            return err("UNSUPPORTED", "dynamic listen host switch not available")
        res = state.set_lan_enabled(enabled)
        host = await res if asyncio.iscoroutine(res) else res
        return JSONResponse({"lan_enabled": enabled, "proxy_host": host, "proxy_port": state.proxy_port})

    async def setup_cert_install(request: Request):
        try:
            res = setup_mod.install_cert()
        except RuntimeError as e:
            return err("CERT_INSTALL_FAILED", str(e))
        return JSONResponse(res)

    async def setup_adb_push(request: Request):
        payload = await read_json(request)
        serial = payload.get("serial")
        if not serial:
            return err("BAD_REQUEST", "serial is required")
        try:
            res = setup_mod.adb_push_cert(serial)
        except RuntimeError as e:
            return err("ADB_FAILED", str(e))
        return JSONResponse(res)

    async def setup_adb_reverse(request: Request):
        payload = await read_json(request)
        serial = payload.get("serial")
        if not serial:
            return err("BAD_REQUEST", "serial is required")
        enabled = bool(payload.get("enabled", True))
        try:
            res = setup_mod.adb_reverse_proxy(serial, state.proxy_port, enabled)
        except RuntimeError as e:
            return err("ADB_FAILED", str(e))
        return JSONResponse(res)

    async def setup_detect_upstream(request: Request):
        res = await asyncio.to_thread(setup_mod.detect_existing_upstream, state.proxy_port)
        return JSONResponse(res)

    async def fs_pick(request: Request):
        try:
            body = await request.json()
        except Exception:
            body = {}
        kind = str(body.get("kind") or "file").lower()
        if kind not in ("file", "dir"):
            return err("INVALID_ARGS", "kind must be 'file' or 'dir'")
        initial_path = body.get("initial_path")
        prompt = body.get("prompt")
        try:
            res = await asyncio.to_thread(
                setup_mod.pick_local_path,
                kind,
                initial_path=str(initial_path) if initial_path else None,
                prompt=str(prompt) if prompt else None,
            )
        except Exception as e:
            return err("PICK_FAILED", str(e))
        return JSONResponse(res)

    async def fs_stat(request: Request):
        try:
            body = await request.json()
        except Exception:
            body = {}
        return JSONResponse(setup_mod.stat_local_path(str(body.get("path") or "")))

    # ------------------------------------------------------------ ui
    async def index(request: Request):
        p = STATIC_DIR / "index.html"
        if not p.exists():
            return Response("Spider web UI not found", status_code=404)
        resp = FileResponse(p, headers={"Cache-Control": "no-cache"})
        resp.set_cookie("spider_token", state.token, httponly=True, samesite="strict", path="/")
        return resp

    routes = [
        Route("/", index),
        Route("/api/v1/status", status),
        Route("/api/v1/shutdown", shutdown, methods=["POST"]),
        Route("/api/v1/settings", settings_get, methods=["GET"]),
        Route("/api/v1/settings", settings_update, methods=["PATCH"]),
        Route("/api/v1/sessions", sessions_list, methods=["GET"]),
        Route("/api/v1/marks", marks_list, methods=["GET"]),
        Route("/api/v1/marks", marks_create, methods=["POST"]),
        Route("/api/v1/marks", marks_clear, methods=["DELETE"]),
        Route("/api/v1/marks/{ref}", mark_delete, methods=["DELETE"]),
        Route("/api/v1/baseline", baseline_list, methods=["GET"]),
        Route("/api/v1/baseline", baseline_record, methods=["POST"]),
        Route("/api/v1/baseline", baseline_clear, methods=["DELETE"]),
        Route("/api/v1/assert", flows_assert, methods=["POST"]),
        Route("/api/v1/cert", cert),
        Route("/api/v1/setup", setup_info),
        Route("/api/v1/setup/qr", setup_qr),
        Route("/api/v1/setup/sysproxy", setup_sysproxy, methods=["POST"]),
        Route("/api/v1/setup/lan", setup_lan, methods=["POST"]),
        Route("/api/v1/setup/cert-install", setup_cert_install, methods=["POST"]),
        Route("/api/v1/setup/adb/push-cert", setup_adb_push, methods=["POST"]),
        Route("/api/v1/setup/adb/reverse", setup_adb_reverse, methods=["POST"]),
        Route("/api/v1/setup/ios-sim/install-cert", setup_ios_sim_install, methods=["POST"]),
        Route("/api/v1/setup/detect-upstream", setup_detect_upstream, methods=["GET"]),
        Route("/api/v1/fs/pick", fs_pick, methods=["POST"]),
        Route("/api/v1/fs/stat", fs_stat, methods=["POST"]),
        Route("/api/v1/flows", flows_list, methods=["GET"]),
        Route("/api/v1/flows", flows_clear, methods=["DELETE"]),
        Route("/api/v1/flows/stream", flows_stream),
        Route("/api/v1/flows/wait", flows_wait, methods=["POST"]),
        Route("/api/v1/flows/diff", flows_diff_ep, methods=["GET"]),
        Route("/api/v1/flows/compose", flows_compose, methods=["POST"]),
        Route("/api/v1/flows/parse-curl", flows_parse_curl, methods=["POST"]),
        Route("/api/v1/flows/codegen-languages", codegen_languages, methods=["GET"]),
        Route("/api/v1/flows/export.har", flows_export_har, methods=["GET"]),
        Route("/api/v1/flows/import.har", flows_import_har, methods=["POST"]),
        Route("/api/v1/flows/export.openapi", flows_export_openapi, methods=["GET"]),
        Route("/api/v1/flows/{id}", flow_show),
        Route("/api/v1/flows/{id}/body", flow_body),
        Route("/api/v1/flows/{id}/curl", flow_curl),
        Route("/api/v1/flows/{id}/codegen", flow_codegen),
        Route("/api/v1/flows/{id}/ws", flow_ws_messages),
        Route("/api/v1/flows/{id}/replay", flow_replay, methods=["POST"]),
        Route("/api/v1/breakpoints", bp_list, methods=["GET"]),
        Route("/api/v1/breakpoints", bp_create, methods=["POST"]),
        Route("/api/v1/breakpoints", bp_clear, methods=["DELETE"]),
        Route("/api/v1/breakpoints/pending", bp_pending_list, methods=["GET"]),
        Route("/api/v1/breakpoints/pending/resolve-all", bp_pending_resolve_all, methods=["POST"]),
        Route("/api/v1/breakpoints/pending/{id}/resolve", bp_pending_resolve, methods=["POST"]),
        Route("/api/v1/breakpoints/{id}", bp_get, methods=["GET"]),
        Route("/api/v1/breakpoints/{id}", bp_update, methods=["PATCH"]),
        Route("/api/v1/breakpoints/{id}", bp_delete, methods=["DELETE"]),
        Route("/api/v1/scripts", scripts_list, methods=["GET"]),
        Route("/api/v1/scripts", scripts_create, methods=["POST"]),
        Route("/api/v1/scripts/templates", scripts_templates, methods=["GET"]),
        Route("/api/v1/scripts/logs", scripts_logs_get, methods=["GET"]),
        Route("/api/v1/scripts/logs", scripts_logs_clear, methods=["DELETE"]),
        Route("/api/v1/scripts/{id}", script_get, methods=["GET"]),
        Route("/api/v1/scripts/{id}", script_update, methods=["PATCH"]),
        Route("/api/v1/scripts/{id}", script_delete, methods=["DELETE"]),
        Route("/api/v1/rules", rules_list, methods=["GET"]),
        Route("/api/v1/rules", rules_create, methods=["POST"]),
        Route("/api/v1/rules", rules_clear, methods=["DELETE"]),
        Route("/api/v1/rules/batch", rules_batch, methods=["POST"]),
        Route("/api/v1/rules/export.yaml", rules_export_yaml, methods=["GET"]),
        Route("/api/v1/rules/import.yaml", rules_import_yaml, methods=["POST"]),
        Route("/api/v1/rules/from-flow/{id}", rule_from_flow, methods=["POST"]),
        Route("/api/v1/rules/vcr-from-flow/{id}", rule_vcr_from_flow, methods=["POST"]),
        Route("/api/v1/rules/{id}", rule_get, methods=["GET"]),
        Route("/api/v1/rules/{id}", rule_update, methods=["PATCH"]),
        Route("/api/v1/rules/{id}", rule_delete, methods=["DELETE"]),
        Route("/api/v1/rules/{id}/solo", rule_solo, methods=["POST"]),
        Route("/api/v1/rules/{id}/hits", rule_hits),
    ]
    if STATIC_DIR.exists():
        routes.append(Mount("/static", _NoCacheStaticFiles(directory=STATIC_DIR), name="static"))

    async def rule_error(request: Request, exc: RuleError):
        status_code = 404 if exc.code.endswith("NOT_FOUND") else 400
        return err(exc.code, str(exc), status_code)

    app = Starlette(routes=routes, exception_handlers={RuleError: rule_error})
    return GuardMiddleware(app, state.token)


def _host_only(host_header: str) -> str:
    if host_header.startswith("["):
        return host_header.split("]")[0] + "]"
    return host_header.rsplit(":", 1)[0] if ":" in host_header else host_header


class GuardMiddleware:
    """Pure ASGI middleware: localhost Host check (anti DNS-rebinding) + token auth for /api/."""

    def __init__(self, app, token: str):
        self.app = app
        self.token = token

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        request = Request(scope)
        if _host_only(request.headers.get("host") or "") not in ALLOWED_HOSTS:
            return await err("FORBIDDEN_HOST", "requests must target localhost", 403)(scope, receive, send)
        if scope["path"].startswith("/api/"):
            auth = request.headers.get("authorization", "")
            tok = auth[7:] if auth.lower().startswith("bearer ") else request.cookies.get("spider_token")
            if tok != self.token:
                resp = err("UNAUTHORIZED", "missing or invalid token", 401, f"token is stored in {config.token_path()}")
                return await resp(scope, receive, send)
        return await self.app(scope, receive, send)
