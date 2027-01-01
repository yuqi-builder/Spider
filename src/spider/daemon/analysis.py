"""Analysis helpers: JSON shape inference, Flow Diff, assertions, redaction, SSE parsing, cURL & HAR."""

from __future__ import annotations

import base64
import difflib
import json
import shlex
import time
from datetime import UTC, datetime
from email.parser import BytesParser
from email.policy import default as email_default_policy
from typing import Any
from urllib.parse import parse_qsl, urlparse

from .. import __version__, config
from .patch import PatchError, get_path
from .rules import _json_value_matches

REDACTED = "***REDACTED***"


# ---------------------------------------------------------------- Redaction
def redact_headers(headers: list[list[str]], sensitive_headers: list[str] | set[str]) -> list[list[str]]:
    sens = {h.lower() for h in sensitive_headers}
    out: list[list[str]] = []
    for pair in headers or []:
        if len(pair) != 2:
            continue
        k, v = pair[0], pair[1]
        if k.lower() in sens:
            if k.lower() in ("authorization", "proxy-authorization") and " " in v:
                scheme = v.split(" ", 1)[0]
                out.append([k, f"{scheme} {REDACTED}"])
            else:
                out.append([k, REDACTED])
        else:
            out.append([k, v])
    return out


def redact_json_obj(obj: Any, sensitive_fields: set[str]) -> Any:
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            kl = str(k).lower()
            if kl in sensitive_fields or any(sf in kl for sf in sensitive_fields if len(sf) >= 5):
                out[k] = REDACTED
            else:
                out[k] = redact_json_obj(v, sensitive_fields)
        return out
    if isinstance(obj, list):
        return [redact_json_obj(x, sensitive_fields) for x in obj]
    return obj


def redact_body_bytes(raw: bytes, content_type: str | None, sensitive_fields: list[str] | set[str]) -> bytes:
    if not raw or not sensitive_fields:
        return raw
    ct = (content_type or "").lower()
    if "json" not in ct and not raw.lstrip().startswith((b"{", b"[")):
        return raw
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return raw
    redacted = redact_json_obj(doc, {f.lower() for f in sensitive_fields})
    return json.dumps(redacted, ensure_ascii=False).encode("utf-8")


# ---------------------------------------------------------------- SSE parser
def parse_sse_events(raw: bytes, max_events: int = 200) -> list[dict[str, Any]]:
    text = raw.decode("utf-8", errors="replace")
    events: list[dict[str, Any]] = []
    cur_event: str | None = None
    cur_id: str | None = None
    data_lines: list[str] = []

    def flush() -> None:
        nonlocal cur_event, cur_id, data_lines
        if data_lines or cur_event is not None or cur_id is not None:
            data = "\n".join(data_lines)
            item: dict[str, Any] = {"event": cur_event or "message", "data": data}
            if cur_id is not None:
                item["id"] = cur_id
            try:
                item["json"] = json.loads(data)
            except ValueError:
                pass
            events.append(item)
        cur_event = None
        cur_id = None
        data_lines = []

    for line in text.splitlines():
        if not line:
            flush()
            if len(events) >= max_events:
                break
            continue
        if line.startswith(":"):
            continue
        field, _, val = line.partition(":")
        if val.startswith(" "):
            val = val[1:]
        if field == "event":
            cur_event = val
        elif field == "id":
            cur_id = val
        elif field == "data":
            data_lines.append(val)
    if len(events) < max_events:
        flush()
    return events


# ---------------------------------------------------------------- Multipart / Cookies / Query / GraphQL parsers
def parse_query_params(query: str | None) -> list[dict[str, str]]:
    if not query:
        return []
    return [{"name": k, "value": v} for k, v in parse_qsl(query, keep_blank_values=True)]


def parse_request_cookies(headers: list[list[str]]) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for k, v in headers or []:
        if k.lower() != "cookie":
            continue
        for part in v.split(";"):
            part = part.strip()
            if not part:
                continue
            name, _, val = part.partition("=")
            out.append({"name": name.strip(), "value": val.strip()})
    return out


def parse_response_cookies(headers: list[list[str]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for k, v in headers or []:
        if k.lower() != "set-cookie":
            continue
        parts = [p.strip() for p in v.split(";") if p.strip()]
        if not parts:
            continue
        name, _, val = parts[0].partition("=")
        item: dict[str, Any] = {
            "name": name.strip(),
            "value": val.strip(),
            "domain": "",
            "path": "",
            "expires": "",
            "httpOnly": False,
            "secure": False,
            "sameSite": "",
        }
        for attr in parts[1:]:
            ak, sep, av = attr.partition("=")
            akl = ak.strip().lower()
            if akl == "httponly":
                item["httpOnly"] = True
            elif akl == "secure":
                item["secure"] = True
            elif akl == "domain" and sep:
                item["domain"] = av.strip()
            elif akl == "path" and sep:
                item["path"] = av.strip()
            elif akl in ("expires", "max-age") and sep:
                item["expires"] = av.strip()
            elif akl == "samesite" and sep:
                item["sameSite"] = av.strip()
        out.append(item)
    return out


def parse_multipart_body(raw: bytes, content_type: str | None) -> list[dict[str, Any]] | None:
    ct = content_type or ""
    if "multipart/" not in ct.lower() or not raw:
        return None
    try:
        header_block = f"Content-Type: {ct}\r\nMIME-Version: 1.0\r\n\r\n".encode()
        msg = BytesParser(policy=email_default_policy).parsebytes(header_block + raw)
        if not msg.is_multipart():
            return None
        parts: list[dict[str, Any]] = []
        for idx, part in enumerate(msg.iter_parts()):
            payload = part.get_payload(decode=True) or b""
            cd = part.get("Content-Disposition") or ""
            name = part.get_param("name", header="content-disposition") or f"part_{idx + 1}"
            filename = part.get_filename()
            part_ct = part.get_content_type() or "text/plain"
            entry: dict[str, Any] = {
                "index": idx,
                "name": str(name),
                "filename": str(filename) if filename else None,
                "content_type": part_ct,
                "content_disposition": cd,
                "size": len(payload),
            }
            if len(payload) <= 16384 and (
                part_ct.startswith("text/")
                or "json" in part_ct
                or "xml" in part_ct
                or not filename
            ):
                try:
                    entry["text"] = payload.decode("utf-8")
                except UnicodeDecodeError:
                    entry["binary"] = True
            else:
                entry["binary"] = True
            parts.append(entry)
        return parts
    except Exception:
        return None


def parse_graphql_request(raw: bytes, content_type: str | None, path: str = "") -> dict[str, Any] | None:
    if not raw:
        return None
    ct = (content_type or "").lower()
    if "json" not in ct and "graphql" not in ct and "graphql" not in (path or "").lower():
        return None
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None
    if isinstance(doc, dict) and isinstance(doc.get("query"), str):
        q = doc["query"].strip()
        op_name = doc.get("operationName")
        op_type = "query"
        low = q.lstrip().lower()
        if low.startswith("mutation"):
            op_type = "mutation"
        elif low.startswith("subscription"):
            op_type = "subscription"
        if not op_name:
            import re

            m = re.match(r"^(?:query|mutation|subscription)\s+([A-Za-z_][A-Za-z0-9_]*)", q)
            if m:
                op_name = m.group(1)
        return {
            "operationName": op_name or "(anonymous)",
            "operationType": op_type,
            "query": q,
            "variables": doc.get("variables"),
        }
    return None


# ---------------------------------------------------------------- JSON Shape
def _merge_shapes(a: Any, b: Any) -> Any:
    if a == b:
        return a
    if isinstance(a, dict) and isinstance(b, dict):
        keys = list(dict.fromkeys([*a.keys(), *b.keys()]))
        out: dict[str, Any] = {}
        for k in keys[:50]:
            if k in a and k in b:
                out[k] = _merge_shapes(a[k], b[k])
            elif k in a:
                out[k] = a[k]
            else:
                out[k] = b[k]
        return out
    sa = a if isinstance(a, str) else "object" if isinstance(a, dict) else "array"
    sb = b if isinstance(b, str) else "object" if isinstance(b, dict) else "array"
    parts = sorted(set(sa.split("|")) | set(sb.split("|")))
    return "|".join(parts)


def infer_shape(value: Any, *, max_depth: int = 8, _depth: int = 0) -> Any:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int):
        return "int"
    if isinstance(value, float):
        return "float"
    if isinstance(value, str):
        return "str" if len(value) <= 64 else f"str(len={len(value)})"
    if _depth >= max_depth:
        return "object" if isinstance(value, dict) else "array"
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        items = list(value.items())
        for k, v in items[:40]:
            out[str(k)] = infer_shape(v, max_depth=max_depth, _depth=_depth + 1)
        if len(items) > 40:
            out["__more_keys__"] = len(items) - 40
        return out
    if isinstance(value, list):
        n = len(value)
        if n == 0:
            return []
        merged = infer_shape(value[0], max_depth=max_depth, _depth=_depth + 1)
        for item in value[1:20]:
            merged = _merge_shapes(merged, infer_shape(item, max_depth=max_depth, _depth=_depth + 1))
        return {"__array__": n, "item": merged}
    return type(value).__name__


# ---------------------------------------------------------------- Flow Diff
def _diff_headers(ha: list, hb: list) -> dict[str, Any]:
    da = {k.lower(): v for k, v in (ha or [])}
    db = {k.lower(): v for k, v in (hb or [])}
    added = {k: db[k] for k in db if k not in da}
    removed = {k: da[k] for k in da if k not in db}
    changed = {k: {"a": da[k], "b": db[k]} for k in da if k in db and da[k] != db[k]}
    return {"added": added, "removed": removed, "changed": changed}


def _diff_json(a: Any, b: Any, prefix: str = "", out: list[dict[str, Any]] | None = None, limit: int = 100) -> list[dict[str, Any]]:
    if out is None:
        out = []
    if len(out) >= limit:
        return out
    if type(a) is not type(b):
        out.append({"path": prefix or ".", "kind": "changed", "a": a, "b": b})
        return out
    if isinstance(a, dict):
        keys = list(dict.fromkeys([*a.keys(), *b.keys()]))
        for k in keys:
            if len(out) >= limit:
                break
            p = f"{prefix}.{k}" if prefix else f".{k}"
            if k not in a:
                out.append({"path": p, "kind": "added", "b": b[k]})
            elif k not in b:
                out.append({"path": p, "kind": "removed", "a": a[k]})
            elif a[k] != b[k]:
                _diff_json(a[k], b[k], p, out, limit)
        return out
    if isinstance(a, list):
        mx = max(len(a), len(b))
        for i in range(mx):
            if len(out) >= limit:
                break
            p = f"{prefix}[{i}]" if prefix else f".[{i}]"
            if i >= len(a):
                out.append({"path": p, "kind": "added", "b": b[i]})
            elif i >= len(b):
                out.append({"path": p, "kind": "removed", "a": a[i]})
            elif a[i] != b[i]:
                _diff_json(a[i], b[i], p, out, limit)
        return out
    if a != b:
        out.append({"path": prefix or ".", "kind": "changed", "a": a, "b": b})
    return out


def _diff_body(raw_a: bytes, raw_b: bytes) -> dict[str, Any]:
    if raw_a == raw_b:
        return {"equal": True}
    try:
        ta = raw_a.decode("utf-8")
        tb = raw_b.decode("utf-8")
    except UnicodeDecodeError:
        return {"equal": False, "binary": True, "size_a": len(raw_a), "size_b": len(raw_b)}
    try:
        ja = json.loads(ta) if ta.strip() else None
        jb = json.loads(tb) if tb.strip() else None
        diffs = _diff_json(ja, jb)
        return {"equal": len(diffs) == 0, "format": "json", "changes": diffs, "truncated": len(diffs) >= 100}
    except ValueError:
        udiff = list(difflib.unified_diff(ta.splitlines(), tb.splitlines(), fromfile="a", tofile="b", lineterm=""))
        joined = "\n".join(udiff[:200])
        return {"equal": False, "format": "text", "unified_diff": joined, "truncated": len(udiff) > 200}


def diff_flows(
    store,
    row_a,
    row_b,
    *,
    redact: bool = False,
    redact_headers_list: list[str] | None = None,
    redact_fields_list: list[str] | None = None,
) -> dict[str, Any]:
    da, db = dict(row_a), dict(row_b)
    req_ha = json.loads(da["req_headers"] or "[]")
    req_hb = json.loads(db["req_headers"] or "[]")
    resp_ha = json.loads(da["resp_headers"] or "[]") if da.get("resp_headers") else []
    resp_hb = json.loads(db["resp_headers"] or "[]") if db.get("resp_headers") else []
    if redact and redact_headers_list:
        req_ha = redact_headers(req_ha, redact_headers_list)
        req_hb = redact_headers(req_hb, redact_headers_list)
        resp_ha = redact_headers(resp_ha, redact_headers_list)
        resp_hb = redact_headers(resp_hb, redact_headers_list)

    req_ba = store.read_body(row_a, "req")
    req_bb = store.read_body(row_b, "req")
    resp_ba = store.read_body(row_a, "resp")
    resp_bb = store.read_body(row_b, "resp")
    if redact and redact_fields_list:
        req_ba = redact_body_bytes(req_ba, None, redact_fields_list)
        req_bb = redact_body_bytes(req_bb, None, redact_fields_list)
        resp_ba = redact_body_bytes(resp_ba, da.get("content_type"), redact_fields_list)
        resp_bb = redact_body_bytes(resp_bb, db.get("content_type"), redact_fields_list)

    meta_fields = ("method", "host", "path", "query", "status", "mocked_by", "error", "req_size", "resp_size")
    meta_diff = {}
    for k in meta_fields:
        if da.get(k) != db.get(k):
            meta_diff[k] = {"a": da.get(k), "b": db.get(k)}

    return {
        "a": da["id"],
        "b": db["id"],
        "meta_diff": meta_diff,
        "duration_ms": {
            "a": round(da["duration_ms"]) if da.get("duration_ms") is not None else None,
            "b": round(db["duration_ms"]) if db.get("duration_ms") is not None else None,
        },
        "request": {
            "headers": _diff_headers(req_ha, req_hb),
            "body": _diff_body(req_ba, req_bb),
        },
        "response": {
            "headers": _diff_headers(resp_ha, resp_hb),
            "body": _diff_body(resp_ba, resp_bb),
        },
    }


# ---------------------------------------------------------------- Declarative Assertions
def evaluate_assertions(store, rows: list, checks: dict[str, Any]) -> dict[str, Any]:
    failures: list[dict[str, Any]] = []
    flow_ids = [dict(r)["id"] for r in rows]
    n = len(rows)

    if checks.get("count") is not None and n != int(checks["count"]):
        failures.append({"check": "count", "expected": int(checks["count"]), "actual": n})
    if checks.get("min_count") is not None and n < int(checks["min_count"]):
        failures.append({"check": "min_count", "expected": f">= {int(checks['min_count'])}", "actual": n})
    if checks.get("max_count") is not None and n > int(checks["max_count"]):
        failures.append({"check": "max_count", "expected": f"<= {int(checks['max_count'])}", "actual": n})

    # If no explicit count check is provided and content assertions exist, require at least 1 matched flow
    has_flow_checks = any(
        checks.get(k) is not None
        for k in ("status", "mocked", "mocked_by", "no_errors", "max_ms", "req_json", "resp_json")
    )
    if has_flow_checks and n == 0 and checks.get("count") is None and checks.get("min_count") is None:
        failures.append({"check": "matched_flows", "expected": ">= 1", "actual": 0})

    for row in rows:
        d = dict(row)
        fid = d["id"]
        if checks.get("no_errors") and d.get("error"):
            failures.append({"flow": fid, "check": "no_errors", "actual": d["error"]})
        if checks.get("status") is not None:
            want = str(checks["status"]).strip().lower()
            st = d.get("status")
            ok_st = False
            if want.endswith("xx") and len(want) == 3 and want[0].isdigit():
                ok_st = st is not None and st // 100 == int(want[0])
            else:
                try:
                    ok_st = st == int(want)
                except ValueError:
                    ok_st = False
            if not ok_st:
                failures.append({"flow": fid, "check": "status", "expected": checks["status"], "actual": st})
        if checks.get("mocked") is not None:
            actual_m = bool(d.get("mocked_by"))
            if actual_m != bool(checks["mocked"]):
                failures.append({"flow": fid, "check": "mocked", "expected": bool(checks["mocked"]), "actual": actual_m})
        if checks.get("mocked_by") is not None and d.get("mocked_by") != checks["mocked_by"]:
            failures.append(
                {"flow": fid, "check": "mocked_by", "expected": checks["mocked_by"], "actual": d.get("mocked_by")}
            )
        if checks.get("max_ms") is not None:
            dur = d.get("duration_ms") or 0.0
            if dur > float(checks["max_ms"]):
                failures.append({"flow": fid, "check": "max_ms", "expected": f"<= {checks['max_ms']}", "actual": round(dur, 1)})

        for side_key, side_name in (("req_json", "req"), ("resp_json", "resp")):
            spec = checks.get(side_key)
            if not spec:
                continue
            raw = store.read_body(row, side_name)
            try:
                doc = json.loads(raw.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                failures.append({"flow": fid, "check": side_key, "message": f"{side_name} body is not JSON"})
                continue
            for jp, expected in spec.items():
                try:
                    found, actual = get_path(doc, jp)
                except PatchError as e:
                    failures.append({"flow": fid, "check": f"{side_key}:{jp}", "message": str(e)})
                    continue
                if not found:
                    failures.append({"flow": fid, "check": f"{side_key}:{jp}", "expected": expected, "actual": "<missing>"})
                elif not _json_value_matches(expected, actual):
                    failures.append({"flow": fid, "check": f"{side_key}:{jp}", "expected": expected, "actual": actual})

    return {
        "passed": len(failures) == 0,
        "matched_count": n,
        "flow_ids": flow_ids,
        "failures": failures,
    }


# ---------------------------------------------------------------- cURL export
_SKIP_CURL_HEADERS = {"host", "content-length", "accept-encoding", "connection", "proxy-connection"}


def flow_to_curl(store, row, *, url_builder) -> str:
    d = dict(row)
    url = url_builder(d)
    parts = ["curl", "-X", shlex.quote(d["method"] or "GET"), shlex.quote(url)]
    req_headers = json.loads(d["req_headers"] or "[]")
    for k, v in req_headers:
        if k.lower() in _SKIP_CURL_HEADERS:
            continue
        parts.extend(["-H", shlex.quote(f"{k}: {v}")])
    body = store.read_body(row, "req")
    if body:
        try:
            text = body.decode("utf-8")
            parts.extend(["--data-raw", shlex.quote(text)])
        except UnicodeDecodeError:
            b64 = base64.b64encode(body).decode()
            parts.extend(["--data-binary", shlex.quote(f"<base64:{b64[:64]}...>")])
    return " ".join(parts)


# ---------------------------------------------------------------- HAR 1.2 export & import
def _iso_time(ts: float | None) -> str:
    return datetime.fromtimestamp(ts or time.time(), tz=UTC).isoformat().replace("+00:00", "Z")


def flows_to_har(store, rows: list, *, url_builder) -> dict[str, Any]:
    entries = []
    for row in rows:
        d = dict(row)
        url = url_builder(d)
        req_headers = json.loads(d["req_headers"] or "[]")
        resp_headers = json.loads(d["resp_headers"] or "[]") if d.get("resp_headers") else []
        req_body = store.read_body(row, "req")
        resp_body = store.read_body(row, "resp")
        q_items = [{"name": k, "value": v} for k, v in parse_qsl(d.get("query") or "", keep_blank_values=True)]

        req_ct = ""
        for k, v in req_headers:
            if k.lower() == "content-type":
                req_ct = v
                break

        req_entry: dict[str, Any] = {
            "method": d["method"] or "GET",
            "url": url,
            "httpVersion": d.get("http_version") or "HTTP/1.1",
            "cookies": [],
            "headers": [{"name": k, "value": v} for k, v in req_headers],
            "queryString": q_items,
            "headersSize": -1,
            "bodySize": len(req_body),
        }
        if req_body:
            try:
                req_entry["postData"] = {"mimeType": req_ct or "text/plain", "text": req_body.decode("utf-8")}
            except UnicodeDecodeError:
                req_entry["postData"] = {
                    "mimeType": req_ct or "application/octet-stream",
                    "text": base64.b64encode(req_body).decode(),
                }

        resp_content: dict[str, Any] = {
            "size": len(resp_body),
            "mimeType": d.get("content_type") or "application/octet-stream",
        }
        if resp_body:
            try:
                resp_content["text"] = resp_body.decode("utf-8")
            except UnicodeDecodeError:
                resp_content["text"] = base64.b64encode(resp_body).decode()
                resp_content["encoding"] = "base64"

        entry: dict[str, Any] = {
            "startedDateTime": _iso_time(d.get("ts_start")),
            "time": round(d.get("duration_ms") or 0.0, 2),
            "request": req_entry,
            "response": {
                "status": d.get("status") or 0,
                "statusText": "",
                "httpVersion": d.get("http_version") or "HTTP/1.1",
                "cookies": [],
                "headers": [{"name": k, "value": v} for k, v in resp_headers],
                "content": resp_content,
                "redirectURL": "",
                "headersSize": -1,
                "bodySize": len(resp_body),
            },
            "cache": {},
            "timings": {"send": 0, "wait": round(d.get("duration_ms") or 0.0, 2), "receive": 0},
            "_spider": {
                "id": d["id"],
                "session": d.get("session") or config.DEFAULT_SESSION,
                "mocked_by": d.get("mocked_by"),
                "mapped_to": d.get("mapped_to"),
            },
        }
        entries.append(entry)

    return {
        "log": {
            "version": "1.2",
            "creator": {"name": "Spider", "version": __version__},
            "entries": entries,
        }
    }


def import_har_entries(store, har_data: dict[str, Any], session: str = config.DEFAULT_SESSION, max_flows: int = 0) -> list[str]:
    entries = (har_data.get("log") or {}).get("entries")
    if not isinstance(entries, list):
        raise ValueError("invalid HAR: missing log.entries list")
    created_ids: list[str] = []
    for entry in entries:
        req = entry.get("request") or {}
        resp = entry.get("response") or {}
        url = req.get("url") or "http://unknown/"
        parsed = urlparse(url)
        scheme = parsed.scheme or "http"
        host = parsed.hostname or "unknown"
        port = parsed.port or (443 if scheme == "https" else 80)
        path = parsed.path or "/"
        query = parsed.query or None

        started = entry.get("startedDateTime")
        try:
            ts_start = datetime.fromisoformat(started.replace("Z", "+00:00")).timestamp() if started else time.time()
        except ValueError:
            ts_start = time.time()
        dur_ms = float(entry.get("time") or 0.0)
        ts_end = ts_start + dur_ms / 1000.0

        req_headers = [[h.get("name", ""), h.get("value", "")] for h in (req.get("headers") or []) if h.get("name")]
        resp_headers = [[h.get("name", ""), h.get("value", "")] for h in (resp.get("headers") or []) if h.get("name")]

        post_data = req.get("postData") or {}
        req_text = post_data.get("text") or ""
        req_bytes = req_text.encode("utf-8") if isinstance(req_text, str) else b""

        content = resp.get("content") or {}
        resp_text = content.get("text") or ""
        if content.get("encoding") == "base64" and isinstance(resp_text, str):
            try:
                resp_bytes = base64.b64decode(resp_text)
            except Exception:
                resp_bytes = resp_text.encode("utf-8")
        else:
            resp_bytes = resp_text.encode("utf-8") if isinstance(resp_text, str) else b""

        ct = content.get("mimeType")
        if not ct:
            for k, v in resp_headers:
                if k.lower() == "content-type":
                    ct = v
                    break

        seq, fid = store.next_flow_id()
        sp = entry.get("_spider") or {}
        from .llm import parse_llm_flow, summarize_llm_meta

        llm_meta = summarize_llm_meta(
            parse_llm_flow(
                host=host,
                path=path,
                req_body=req_bytes,
                resp_body=resp_bytes,
                resp_content_type=ct,
            )
        )
        rec = {
            "seq": seq,
            "id": fid,
            "ts_start": ts_start,
            "ts_end": ts_end,
            "method": (req.get("method") or "GET").upper(),
            "scheme": scheme,
            "host": host,
            "port": port,
            "path": path,
            "query": query,
            "http_version": req.get("httpVersion") or "HTTP/1.1",
            "req_headers": req_headers,
            "req_body_bytes": req_bytes,
            "req_size": len(req_bytes),
            "status": int(resp["status"]) if resp.get("status") else None,
            "resp_headers": resp_headers,
            "resp_body_bytes": resp_bytes,
            "resp_size": len(resp_bytes),
            "content_type": ct,
            "duration_ms": dur_ms,
            "error": None,
            "mocked_by": sp.get("mocked_by"),
            "session": session or sp.get("session") or config.DEFAULT_SESSION,
            "is_websocket": 0,
            "ws_count": 0,
            "mapped_to": sp.get("mapped_to"),
            "llm_meta": llm_meta,
        }
        store.insert_flow(rec, max_flows=max_flows)
        created_ids.append(fid)
    return created_ids
