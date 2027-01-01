"""Event bus, flow filters and flow views shared by API and addon."""

from __future__ import annotations

import asyncio
import base64
import json
import time
from typing import Any

from .analysis import (
    infer_shape,
    parse_graphql_request,
    parse_multipart_body,
    parse_query_params,
    parse_request_cookies,
    parse_response_cookies,
    parse_sse_events,
    redact_body_bytes,
    redact_headers,
)
from .llm import parse_llm_flow
from .patch import PatchError, get_path
from .rules import compile_regex, glob_match, parse_match_spec, url_matches

TEXT_TYPES = ("json", "xml", "text/", "javascript", "html", "x-www-form-urlencoded", "graphql", "csv", "yaml")


# ---------------------------------------------------------------- event bus
class EventBus:
    def __init__(self) -> None:
        self.loop: asyncio.AbstractEventLoop | None = None
        self.subscribers: set[asyncio.Queue] = set()

    def bind(self, loop: asyncio.AbstractEventLoop) -> None:
        self.loop = loop

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=2000)
        self.subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self.subscribers.discard(q)

    def _dispatch(self, event: str, data: Any) -> None:
        for q in list(self.subscribers):
            try:
                q.put_nowait((event, data))
            except asyncio.QueueFull:
                pass

    def publish(self, event: str, data: Any) -> None:
        if self.loop is None:
            return
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is self.loop:
            self._dispatch(event, data)
        else:
            self.loop.call_soon_threadsafe(self._dispatch, event, data)


# ---------------------------------------------------------------- views
def build_url(d: dict) -> str:
    default_port = {"http": 80, "https": 443, "ws": 80, "wss": 443}.get(d.get("scheme"))
    port = d.get("port")
    hostport = d.get("host") or ""
    if port and port != default_port:
        hostport += f":{port}"
    q = d.get("query")
    return f"{d.get('scheme')}://{hostport}{d.get('path') or ''}" + (f"?{q}" if q else "")


def summary(d: dict) -> dict:
    out: dict[str, Any] = {
        "id": d["id"],
        "time": round(d["ts_start"], 3),
        "method": d["method"],
        "url": build_url(d),
        "host": d["host"],
        "path": d["path"],
        "status": d["status"],
        "ms": round(d["duration_ms"]) if d.get("duration_ms") is not None else None,
        "size": d.get("resp_size") or 0,
        "type": (d.get("content_type") or "").split(";")[0] or None,
        "session": d.get("session") or "default",
    }
    if d.get("mocked_by"):
        out["mocked_by"] = d["mocked_by"]
    if d.get("mapped_to"):
        out["mapped_to"] = d["mapped_to"]
    if d.get("is_websocket"):
        out["is_websocket"] = True
        out["ws_count"] = d.get("ws_count") or 0
    if d.get("error"):
        out["error"] = d["error"]
    lm = d.get("llm_meta")
    if lm:
        if isinstance(lm, str):
            try:
                lm = json.loads(lm)
            except ValueError:
                lm = None
        if isinstance(lm, dict):
            out["llm"] = lm
    return out


def is_text(content_type: str | None, body: bytes) -> bool:
    ct = (content_type or "").lower()
    if any(t in ct for t in TEXT_TYPES):
        return True
    if not body:
        return True
    try:
        body[:4096].decode("utf-8")
        return b"\x00" not in body[:4096]
    except UnicodeDecodeError:
        return False


def header_value(headers: list, name: str) -> str | None:
    for k, v in headers or []:
        if k.lower() == name.lower():
            return v
    return None


def body_view(body: bytes, content_type: str | None, max_bytes: int) -> dict:
    size = len(body)
    out: dict[str, Any] = {"size": size}
    if not is_text(content_type, body):
        out["binary"] = True
        if max_bytes == 0:
            out["base64"] = base64.b64encode(body).decode()
        else:
            out["note"] = "binary body omitted; use the raw body endpoint to download"
        return out
    text = body.decode("utf-8", errors="replace")
    if max_bytes and size > max_bytes:
        out["text"] = body[:max_bytes].decode("utf-8", errors="ignore")
        out["truncated"] = True
        out["full_size"] = size
    else:
        out["text"] = text
    if "text/event-stream" in (content_type or "").lower():
        out["sse_events"] = parse_sse_events(body)
    return out


def parse_json_body(body: bytes) -> Any:
    return json.loads(body.decode("utf-8", errors="strict"))


def flow_detail(
    store,
    row,
    headers: bool = True,
    body: bool = True,
    side: str = "both",
    max_bytes: int = 4096,
    path: str | None = None,
    shape: bool = False,
    redact: bool = False,
    redact_headers_list: list[str] | None = None,
    redact_fields_list: list[str] | None = None,
) -> dict:
    d = dict(row)
    base = summary(d)
    req_h = json.loads(d["req_headers"]) if d.get("req_headers") else []
    resp_h = json.loads(d["resp_headers"]) if d.get("resp_headers") else []
    if redact and redact_headers_list:
        req_h = redact_headers(req_h, redact_headers_list)
        resp_h = redact_headers(resp_h, redact_headers_list)

    def _read(s: str, ct: str | None) -> bytes:
        raw = store.read_body(row, s)
        if redact and redact_fields_list:
            return redact_body_bytes(raw, ct, redact_fields_list)
        return raw

    if path:
        s = "resp" if side in ("both", "resp") else "req"
        ct = d.get("content_type") if s == "resp" else header_value(req_h, "content-type")
        raw = _read(s, ct)
        try:
            doc = parse_json_body(raw)
        except (ValueError, UnicodeDecodeError):
            return {"id": d["id"], "side": s, "path": path, "error": "body is not JSON"}
        try:
            found, value = get_path(doc, path)
        except PatchError as e:
            return {"id": d["id"], "side": s, "path": path, "error": str(e)}
        out: dict[str, Any] = {"id": d["id"], "side": s, "path": path, "found": found, "value": value}
        enc = json.dumps(value, ensure_ascii=False) if found else ""
        if max_bytes and len(enc) > max_bytes:
            out["value"] = enc[:max_bytes]
            out["truncated"] = True
            out["full_size"] = len(enc)
        return out

    if shape:
        s = "resp" if side in ("both", "resp") else "req"
        ct = d.get("content_type") if s == "resp" else header_value(req_h, "content-type")
        raw = _read(s, ct)
        try:
            doc = parse_json_body(raw)
        except (ValueError, UnicodeDecodeError):
            return {"id": d["id"], "side": s, "size": len(raw), "type": ct, "error": "body is not JSON"}
        return {
            "id": d["id"],
            "side": s,
            "size": len(raw),
            "shape": infer_shape(doc),
        }

    base["ts_end"] = d.get("ts_end")
    base["http_version"] = d.get("http_version")
    base["req_size"] = d.get("req_size") or 0
    if redact:
        base["redacted"] = True
    if side in ("both", "req"):
        req: dict[str, Any] = {}
        if headers:
            req["headers"] = req_h
            req["cookies"] = parse_request_cookies(req_h)
            req["query_params"] = parse_query_params(d.get("query"))
        if body:
            req_ct = header_value(req_h, "content-type")
            req_raw = _read("req", req_ct)
            req["body"] = body_view(req_raw, req_ct, max_bytes)
            mp = parse_multipart_body(req_raw, req_ct)
            if mp is not None:
                req["multipart"] = mp
            gql = parse_graphql_request(req_raw, req_ct, d.get("path") or "")
            if gql is not None:
                req["graphql"] = gql
        if req:
            base["request"] = req
    if side in ("both", "resp"):
        resp: dict[str, Any] = {}
        if headers:
            resp["headers"] = resp_h
            resp["cookies"] = parse_response_cookies(resp_h)
        if body:
            resp["body"] = body_view(_read("resp", d.get("content_type")), d.get("content_type"), max_bytes)
        if resp:
            base["response"] = resp
    if body:
        req_ct = header_value(req_h, "content-type")
        llm = parse_llm_flow(
            host=d.get("host") or "",
            path=d.get("path") or "",
            req_body=_read("req", req_ct),
            resp_body=_read("resp", d.get("content_type")),
            resp_content_type=d.get("content_type"),
        )
        if llm:
            base["llm"] = llm
    return base


# ---------------------------------------------------------------- filters
def _status_clauses(spec: str) -> tuple[list[str], list[Any]]:
    clauses, params = [], []
    for part in str(spec).split(","):
        part = part.strip().lower()
        if not part:
            continue
        if part == "error":
            clauses.append("error IS NOT NULL")
        elif len(part) == 3 and part.endswith("xx") and part[0].isdigit():
            lo = int(part[0]) * 100
            clauses.append("(status BETWEEN ? AND ?)")
            params += [lo, lo + 99]
        else:
            clauses.append("status = ?")
            params.append(int(part))
    return clauses, params


def _status_pred(spec: str, status: int | None, error: str | None) -> bool:
    for part in str(spec).split(","):
        part = part.strip().lower()
        if not part:
            continue
        if part == "error":
            if error:
                return True
        elif part.endswith("xx"):
            if status is not None and status // 100 == int(part[0]):
                return True
        elif status is not None and status == int(part):
            return True
    return False


def _like_or_glob(value: str) -> tuple[str, str]:
    """Return (sql operator, sql pattern). '*' -> glob semantics via LIKE."""
    v = value.replace("%", r"\%").replace("_", r"\_")
    if "*" in value:
        return "LIKE", v.replace("*", "%")
    return "LIKE", f"%{v}%"


def sql_filters(f: dict) -> tuple[list[str], list[Any]]:
    where: list[str] = []
    params: list[Any] = []
    if f.get("host"):
        op, pat = _like_or_glob(f["host"])
        where.append(f"host {op} ? ESCAPE '\\'")
        params.append(pat)
    if f.get("method"):
        where.append("UPPER(method) = ?")
        params.append(f["method"].upper())
    if f.get("path"):
        op, pat = _like_or_glob(f["path"])
        where.append(f"path {op} ? ESCAPE '\\'")
        params.append(pat)
    if f.get("q"):
        op, pat = _like_or_glob(f["q"])
        where.append(f"(host || path || COALESCE('?' || query, '')) {op} ? ESCAPE '\\'")
        params.append(pat)
    if f.get("status"):
        c, p = _status_clauses(f["status"])
        if c:
            where.append("(" + " OR ".join(c) + ")")
            params += p
    if f.get("since"):
        where.append("ts_start >= ?")
        params.append(time.time() - float(f["since"]))
    if f.get("mocked"):
        where.append("mocked_by IS NOT NULL")
    if f.get("rule"):
        where.append("mocked_by = ?")
        params.append(f["rule"])
    if f.get("session"):
        where.append("session = ?")
        params.append(f["session"])
    if f.get("ws_only"):
        where.append("is_websocket = 1")
    if f.get("llm_only"):
        where.append("llm_meta IS NOT NULL")
    if f.get("after"):
        where.append("seq > ?")
        params.append(int(str(f["after"]).lstrip("f")))
    if f.get("seq_gt") is not None:
        where.append("seq > ?")
        params.append(int(f["seq_gt"]))
    if f.get("seq_le") is not None:
        where.append("seq <= ?")
        params.append(int(f["seq_le"]))
    if f.get("exclude_signatures"):
        sigs = list(f["exclude_signatures"])
        if sigs:
            qs = ",".join("?" for _ in sigs)
            where.append(f"(UPPER(method) || ' ' || LOWER(host) || ' ' || COALESCE(path, '/')) NOT IN ({qs})")
            params.extend(sigs)
    return where, params


def _contains_or_glob(pattern: str, value: str) -> bool:
    if "*" in pattern:
        return glob_match(pattern, value or "")
    return pattern.lower() in (value or "").lower()


def flow_pred(f: dict, s: dict) -> bool:
    """Python-side equivalent of sql_filters for a summary-like dict (raw columns)."""
    if f.get("host") and not _contains_or_glob(f["host"], s.get("host")):
        return False
    if f.get("method") and (s.get("method") or "").upper() != f["method"].upper():
        return False
    if f.get("path") and not _contains_or_glob(f["path"], s.get("path")):
        return False
    if f.get("q"):
        hay = (s.get("host") or "") + (s.get("path") or "") + (("?" + s["query"]) if s.get("query") else "")
        if not _contains_or_glob(f["q"], hay):
            return False
    if f.get("status") and not _status_pred(f["status"], s.get("status"), s.get("error")):
        return False
    if f.get("mocked") and not s.get("mocked_by"):
        return False
    if f.get("rule") and s.get("mocked_by") != f["rule"]:
        return False
    if f.get("session") and (s.get("session") or "default") != f["session"]:
        return False
    if f.get("ws_only") and not s.get("is_websocket"):
        return False
    if f.get("llm_only") and not s.get("llm_meta") and not s.get("llm"):
        return False
    return True


def _search_text_snippet(pattern: str, text: str, max_len: int = 120) -> str | None:
    if not text or not pattern:
        return None
    if pattern.startswith("re:"):
        m = compile_regex(pattern[3:]).search(text)
        if not m:
            return None
        start = max(0, m.start() - 35)
        end = min(len(text), m.end() + 65)
        return text[start:end].replace("\n", " ")[:max_len]
    low_t = text.lower()
    low_p = pattern.lower()
    idx = low_t.find(low_p)
    if idx < 0:
        return None
    start = max(0, idx - 35)
    end = min(len(text), idx + len(pattern) + 65)
    return text[start:end].replace("\n", " ")[:max_len]


def filter_flows_by_content(
    store,
    rows: list,
    *,
    body_q: str | None = None,
    header_q: str | None = None,
) -> list[dict[str, Any]]:
    """Filter full SQLite flow rows by body_q and/or header_q (supports substring or 're:' regex)."""
    out: list[dict[str, Any]] = []
    for row in rows:
        d = dict(row)
        contexts: list[str] = []
        if header_q:
            hdr_blob = "\n".join(
                f"{k}: {v}"
                for k, v in (json.loads(d.get("req_headers") or "[]") + json.loads(d.get("resp_headers") or "[]"))
            )
            snip = _search_text_snippet(header_q, hdr_blob)
            if snip is None:
                continue
            contexts.append(f"header: {snip}")
        if body_q:
            resp_txt = store.read_body(row, "resp").decode("utf-8", errors="ignore")
            snip = _search_text_snippet(body_q, resp_txt)
            if snip is not None:
                contexts.append(f"resp: {snip}")
            else:
                req_txt = store.read_body(row, "req").decode("utf-8", errors="ignore")
                snip = _search_text_snippet(body_q, req_txt)
                if snip is None:
                    continue
                contexts.append(f"req: {snip}")
        item = summary(d)
        if contexts:
            item["match_context"] = " | ".join(contexts)
        out.append(item)
    return out


def match_spec_pred(spec: str, s: dict) -> bool:
    m = parse_match_spec(spec)
    if m["method"] != "*" and (s.get("method") or "").upper() != m["method"]:
        return False
    return url_matches(
        m["url"],
        s.get("scheme") or "",
        s.get("host") or "",
        s.get("port"),
        s.get("path") or "",
        s.get("query") or "",
    )
