"""Mock rule model, validation and matching."""

from __future__ import annotations

import base64
import json
import re
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from ..config import parse_duration
from .patch import PatchError, get_path, validate_op

METHODS = {"GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS", "CONNECT", "TRACE", "*"}
ACTION_TYPES = {"replace", "patch", "error", "fault", "rewrite", "map_remote", "map_local", "ws_mock"}
FAULT_KINDS = {"delay", "timeout", "reset"}
WS_DIRECTIONS = {"*", "client", "server"}
WS_MODES = {"replace", "patch", "drop"}


class RuleError(ValueError):
    def __init__(self, message: str, code: str = "INVALID_RULE"):
        super().__init__(message)
        self.code = code


# ---------------------------------------------------------------- matching helpers
_glob_cache: dict[str, re.Pattern] = {}
_regex_cache: dict[str, re.Pattern] = {}


def glob_to_regex(pattern: str) -> re.Pattern:
    rx = _glob_cache.get(pattern)
    if rx is None:
        parts = [re.escape(p) for p in pattern.split("*")]
        rx = re.compile("^" + ".*".join(parts) + "$", re.IGNORECASE | re.DOTALL)
        _glob_cache[pattern] = rx
    return rx


def compile_regex(pattern: str) -> re.Pattern:
    rx = _regex_cache.get(pattern)
    if rx is None:
        try:
            rx = re.compile(pattern)
        except re.error as e:
            raise RuleError(f"invalid regex {pattern!r}: {e}") from e
        _regex_cache[pattern] = rx
    return rx


def glob_match(pattern: str, value: str) -> bool:
    if pattern in ("*", ""):
        return True
    return bool(glob_to_regex(pattern).match(value or ""))


def _contains_or_glob(pattern: str, value: str) -> bool:
    if pattern.startswith("re:"):
        return bool(compile_regex(pattern[3:]).search(value or ""))
    if "*" in pattern:
        return glob_match(pattern, value or "")
    return pattern in (value or "")


def parse_match_spec(spec: str) -> dict:
    """'GET */v1/user/*' -> {'method': 'GET', 'url': '*/v1/user/*'}"""
    spec = (spec or "").strip()
    if not spec:
        raise RuleError("empty match spec")
    parts = spec.split(None, 1)
    if len(parts) == 2 and parts[0].upper() in METHODS:
        return {"method": parts[0].upper(), "url": parts[1].strip()}
    if len(parts) == 1 and parts[0].upper() in METHODS:
        return {"method": parts[0].upper(), "url": "*"}
    return {"method": "*", "url": spec}


def url_matches(pattern: str, scheme: str, host: str, port: int | None, path: str, query: str) -> bool:
    pattern = (pattern or "*").strip()
    if pattern == "*":
        return True
    default_port = {"http": 80, "https": 443, "ws": 80, "wss": 443}.get(scheme)
    full_suffix = path + (("?" + query) if query else "")
    full_candidates = [f"{scheme}://{host}{full_suffix}"]
    if port and port != default_port:
        full_candidates.append(f"{scheme}://{host}:{port}{full_suffix}")

    if pattern.startswith("re:"):
        rx = compile_regex(pattern[3:])
        return any(rx.search(c) for c in full_candidates)

    with_query = "?" in pattern
    suffix = path + (("?" + query) if (with_query and query) else "")
    if pattern.startswith("/"):
        return glob_match(pattern, suffix)
    if "://" not in pattern and not pattern.startswith("*"):
        pattern = "*://" + pattern
    candidates = [f"{scheme}://{host}{suffix}"]
    if port and port != default_port:
        candidates.append(f"{scheme}://{host}:{port}{suffix}")
    return any(glob_match(pattern, c) for c in candidates)


def _json_value_matches(expected: Any, actual: Any) -> bool:
    if isinstance(expected, str):
        if expected.startswith("re:"):
            return bool(compile_regex(expected[3:]).search(str(actual)))
        if "*" in expected:
            return glob_match(expected, str(actual))
        if isinstance(actual, str):
            return actual == expected
        return str(actual) == expected
    return actual == expected


def _match_json_fields(body_json_spec: dict[str, Any], body_text: str) -> bool:
    if not body_text.strip():
        return False
    try:
        doc = json.loads(body_text)
    except ValueError:
        return False
    for jp, expected in body_json_spec.items():
        try:
            found, actual = get_path(doc, jp)
        except PatchError:
            return False
        if not found:
            return False
        if isinstance(actual, list) and "[*]" in jp:
            if not any(_json_value_matches(expected, item) for item in actual):
                return False
        elif not _json_value_matches(expected, actual):
            return False
    return True


def match_request(
    match: dict,
    method: str,
    scheme: str,
    host: str,
    port: int | None,
    path: str,
    query: str,
    query_items: dict[str, str],
    headers: dict[str, str],
    body_text: str | None = None,
) -> bool:
    m = (match.get("method") or "*").upper()
    if m != "*" and m != method.upper():
        return False
    if not url_matches(match.get("url") or "*", scheme, host, port, path, query):
        return False
    if match.get("url_regex"):
        if not url_matches("re:" + match["url_regex"], scheme, host, port, path, query):
            return False
    for k, v in (match.get("query") or {}).items():
        if k not in query_items or not glob_match(str(v), query_items[k]):
            return False
    lower = {k.lower(): v for k, v in headers.items()}
    for k, v in (match.get("header") or {}).items():
        actual = lower.get(k.lower())
        if actual is None or not glob_match(str(v), actual):
            return False
    if match.get("body_contains"):
        if body_text is None or not _contains_or_glob(str(match["body_contains"]), body_text):
            return False
    if match.get("body_json"):
        if body_text is None or not _match_json_fields(match["body_json"], body_text):
            return False
    return True


def match_ws_message(
    match: dict,
    *,
    scheme: str,
    host: str,
    port: int | None,
    path: str,
    query: str,
    direction: str,
    text: str | None,
) -> bool:
    if not url_matches(match.get("url") or "*", scheme, host, port, path, query):
        return False
    if match.get("url_regex"):
        if not url_matches("re:" + match["url_regex"], scheme, host, port, path, query):
            return False
    want_dir = (match.get("ws_direction") or "*").lower()
    if want_dir != "*" and want_dir != direction:
        return False
    if match.get("ws_contains"):
        if text is None or not _contains_or_glob(str(match["ws_contains"]), text):
            return False
    if match.get("ws_json"):
        if text is None or not _match_json_fields(match["ws_json"], text):
            return False
    return True


# ---------------------------------------------------------------- validation
def _norm_headers(h: Any) -> dict[str, str]:
    if h is None:
        return {}
    if isinstance(h, list):
        out = {}
        for item in h:
            if isinstance(item, str) and ":" in item:
                k, v = item.split(":", 1)
                out[k.strip()] = v.strip()
            elif isinstance(item, (list, tuple)) and len(item) == 2:
                out[str(item[0])] = str(item[1])
            else:
                raise RuleError(f"invalid header: {item!r}")
        return out
    if isinstance(h, dict):
        return {str(k): str(v) for k, v in h.items()}
    raise RuleError("headers must be an object")


def _norm_str_list(v: Any, field_name: str) -> list[str]:
    if v is None:
        return []
    if isinstance(v, str):
        return [v]
    if isinstance(v, list):
        return [str(x) for x in v if str(x)]
    raise RuleError(f"{field_name} must be a list of strings")


def normalize_match(match: Any) -> dict:
    if isinstance(match, str):
        match = parse_match_spec(match)
    if not isinstance(match, dict):
        raise RuleError("match must be an object or 'METHOD url' string")
    out: dict[str, Any] = {
        "method": str(match.get("method") or "*").upper(),
        "url": str(match.get("url") or "*").strip(),
    }
    if out["method"] not in METHODS:
        raise RuleError(f"unsupported method: {out['method']}")
    if out["url"].startswith("re:"):
        compile_regex(out["url"][3:])
    if match.get("url_regex"):
        compile_regex(str(match["url_regex"]))
        out["url_regex"] = str(match["url_regex"])
    if match.get("query"):
        if not isinstance(match["query"], dict):
            raise RuleError("match.query must be an object")
        out["query"] = {str(k): str(v) for k, v in match["query"].items()}
    if match.get("header"):
        out["header"] = _norm_headers(match["header"])
    if match.get("body_contains"):
        pat = str(match["body_contains"])
        if pat.startswith("re:"):
            compile_regex(pat[3:])
        out["body_contains"] = pat
    if match.get("body_json"):
        if not isinstance(match["body_json"], dict):
            raise RuleError("match.body_json must be an object mapping JSON paths to expected values")
        from .patch import parse_path

        for k in match["body_json"]:
            try:
                parse_path(str(k))
            except PatchError as e:
                raise RuleError(f"invalid body_json path {k!r}: {e}", "INVALID_PATCH") from e
        out["body_json"] = dict(match["body_json"])
    if match.get("ws_direction"):
        d = str(match["ws_direction"]).lower()
        if d not in WS_DIRECTIONS:
            raise RuleError(f"ws_direction must be one of {sorted(WS_DIRECTIONS)}")
        out["ws_direction"] = d
    if match.get("ws_contains"):
        out["ws_contains"] = str(match["ws_contains"])
    if match.get("ws_json"):
        if not isinstance(match["ws_json"], dict):
            raise RuleError("match.ws_json must be an object")
        out["ws_json"] = dict(match["ws_json"])
    return out


def _validate_ops(ops: Any) -> list[str]:
    if not ops:
        return []
    if isinstance(ops, str):
        ops = [ops]
    for op in ops:
        try:
            validate_op(op)
        except PatchError as e:
            raise RuleError(str(e), "INVALID_PATCH") from e
    return list(ops)


def normalize_action(action: Any) -> dict:
    if not isinstance(action, dict):
        raise RuleError("action must be an object")
    t = action.get("type")
    if t not in ACTION_TYPES:
        raise RuleError(f"action.type must be one of {sorted(ACTION_TYPES)}")
    out: dict[str, Any] = {"type": t}
    delay = action.get("delay_ms")
    if delay not in (None, ""):
        try:
            out["delay_ms"] = max(0, int(delay))
        except (TypeError, ValueError) as e:
            raise RuleError("delay_ms must be an integer") from e

    def body_fields(prefix: str = "") -> None:
        keys = (f"{prefix}body", f"{prefix}body_json", f"{prefix}body_b64")
        given = [k for k in keys if k in action and action[k] is not None]
        if len(given) > 1:
            raise RuleError(f"only one of {' / '.join(keys)} allowed, got {given}")
        if given:
            k = given[0]
            if k.endswith("body"):
                out[k] = str(action[k])
            elif k.endswith("body_b64"):
                try:
                    base64.b64decode(action[k], validate=True)
                except Exception as e:
                    raise RuleError(f"{k} is not valid base64") from e
                out[k] = action[k]
            else:
                out[k] = action[k]

    if t in ("replace", "error"):
        try:
            out["status"] = int(action.get("status") or (200 if t == "replace" else 500))
        except (TypeError, ValueError) as e:
            raise RuleError("status must be an integer") from e
        if not 100 <= out["status"] <= 599:
            raise RuleError("status must be between 100 and 599")
        out["headers"] = _norm_headers(action.get("headers"))
        body_fields()
    elif t == "patch":
        out["ops"] = _validate_ops(action.get("ops"))
        if action.get("merge") is not None:
            out["merge"] = action["merge"]
        if not out["ops"] and "merge" not in out and not action.get("status") and not action.get("headers"):
            raise RuleError("patch action requires ops, merge, status or headers")
        if action.get("status"):
            out["status"] = int(action["status"])
        if action.get("headers"):
            out["headers"] = _norm_headers(action["headers"])
    elif t == "fault":
        kind = action.get("kind") or "delay"
        if kind not in FAULT_KINDS:
            raise RuleError(f"fault.kind must be one of {sorted(FAULT_KINDS)}")
        out["kind"] = kind
        if kind == "delay" and not out.get("delay_ms"):
            raise RuleError("fault delay requires delay_ms > 0")
    elif t == "rewrite":
        if action.get("req_headers"):
            out["req_headers"] = _norm_headers(action["req_headers"])
        if action.get("del_req_headers"):
            out["del_req_headers"] = _norm_str_list(action["del_req_headers"], "del_req_headers")
        if action.get("req_query"):
            if not isinstance(action["req_query"], dict):
                raise RuleError("req_query must be an object")
            out["req_query"] = {str(k): str(v) for k, v in action["req_query"].items()}
        if action.get("del_req_query"):
            out["del_req_query"] = _norm_str_list(action["del_req_query"], "del_req_query")
        if action.get("req_ops"):
            out["req_ops"] = _validate_ops(action["req_ops"])
        if action.get("req_merge") is not None:
            out["req_merge"] = action["req_merge"]
        body_fields("req_")
        if action.get("resp_headers"):
            out["resp_headers"] = _norm_headers(action["resp_headers"])
        if action.get("resp_ops"):
            out["resp_ops"] = _validate_ops(action["resp_ops"])
        if action.get("resp_merge") is not None:
            out["resp_merge"] = action["resp_merge"]
        if action.get("status"):
            out["status"] = int(action["status"])
        has_any = any(
            k in out
            for k in (
                "req_headers",
                "del_req_headers",
                "req_query",
                "del_req_query",
                "req_ops",
                "req_merge",
                "req_body",
                "req_body_json",
                "req_body_b64",
                "resp_headers",
                "resp_ops",
                "resp_merge",
                "status",
            )
        )
        if not has_any:
            raise RuleError("rewrite action requires at least one request/response modification field")
    elif t == "map_remote":
        target = str(action.get("target") or "").strip()
        if not target:
            raise RuleError("map_remote requires 'target' URL (e.g. http://127.0.0.1:3000)")
        parsed = urlparse(target)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise RuleError(f"invalid map_remote target URL: {target!r}")
        out["target"] = target
        if action.get("strip_prefix"):
            out["strip_prefix"] = str(action["strip_prefix"])
        if action.get("preserve_host"):
            out["preserve_host"] = bool(action["preserve_host"])
        if action.get("req_headers"):
            out["req_headers"] = _norm_headers(action["req_headers"])
    elif t == "map_local":
        raw_path = str(action.get("path") or "").strip()
        if not raw_path:
            raise RuleError("map_local requires 'path' (local file or directory path)")
        expanded = Path(raw_path).expanduser()
        if not expanded.is_absolute():
            raise RuleError(f"map_local 'path' must be an absolute path (or start with ~): {raw_path!r}")
        out["path"] = str(expanded)
        if action.get("strip_prefix"):
            out["strip_prefix"] = str(action["strip_prefix"])
        if action.get("fallback_to_remote"):
            out["fallback_to_remote"] = True
        if action.get("status") is not None:
            status = int(action["status"])
            if not 100 <= status <= 599:
                raise RuleError(f"invalid HTTP status: {status}")
            out["status"] = status
        if action.get("headers"):
            out["headers"] = _norm_headers(action["headers"])
    elif t == "ws_mock":
        mode = str(action.get("mode") or "replace").lower()
        if mode not in WS_MODES:
            raise RuleError(f"ws_mock.mode must be one of {sorted(WS_MODES)}")
        out["mode"] = mode
        if mode == "replace":
            body_fields()
            if not any(k in out for k in ("body", "body_json", "body_b64")):
                raise RuleError("ws_mock replace requires body or body_json")
        elif mode == "patch":
            out["ops"] = _validate_ops(action.get("ops"))
            if action.get("merge") is not None:
                out["merge"] = action["merge"]
            if not out["ops"] and "merge" not in out:
                raise RuleError("ws_mock patch requires ops or merge")
    return out


def match_spec_str(match: dict) -> str:
    s = f"{match.get('method', '*')} {match.get('url', '*')}"
    if match.get("url_regex"):
        s += f" /{match['url_regex']}/"
    if match.get("query"):
        s += " ?" + "&".join(f"{k}={v}" for k, v in match["query"].items())
    if match.get("header"):
        s += " " + " ".join(f"[{k}: {v}]" for k, v in match["header"].items())
    if match.get("body_contains"):
        s += f" body~{match['body_contains']}"
    if match.get("body_json"):
        s += " " + " ".join(f"{k}={v}" for k, v in match["body_json"].items())
    if match.get("ws_direction"):
        s += f" ws:{match['ws_direction']}"
    if match.get("ws_contains"):
        s += f" ws~{match['ws_contains']}"
    return s


def action_summary(action: dict) -> str:
    t = action["type"]
    delay = f" +{action['delay_ms']}ms" if action.get("delay_ms") and t != "fault" else ""
    if t == "replace":
        return f"replace {action['status']}{delay}"
    if t == "error":
        return f"error {action['status']}{delay}"
    if t == "patch":
        bits = list(action.get("ops") or [])
        if "merge" in action:
            bits.append("merge")
        if action.get("status"):
            bits.append(f"status={action['status']}")
        return "patch " + "; ".join(bits) + delay
    if t == "rewrite":
        bits = []
        if action.get("req_headers"):
            bits.append(f"+hdr({','.join(action['req_headers'])})")
        if action.get("del_req_headers"):
            bits.append(f"-hdr({','.join(action['del_req_headers'])})")
        if action.get("req_query"):
            bits.append(f"+q({','.join(action['req_query'])})")
        if action.get("req_ops") or "req_merge" in action or "req_body" in action or "req_body_json" in action:
            bits.append("req-body")
        if action.get("resp_ops") or "resp_merge" in action or action.get("resp_headers"):
            bits.append("resp")
        return "rewrite " + " ".join(bits) + delay
    if t == "map_remote":
        return f"map_remote -> {action['target']}{delay}"
    if t == "map_local":
        fb = " [fallback]" if action.get("fallback_to_remote") else ""
        return f"map_local -> {action['path']}{fb}{delay}"
    if t == "ws_mock":
        return f"ws_mock {action['mode']}"
    if action["kind"] == "delay":
        return f"delay {action.get('delay_ms', 0)}ms"
    return f"fault {action['kind']}" + (f" after {action['delay_ms']}ms" if action.get("delay_ms") else "")


# ---------------------------------------------------------------- engine
class RuleEngine:
    def __init__(self, store, on_change: Callable[[str, dict], None] | None = None):
        self.store = store
        self.on_change = on_change or (lambda kind, rule: None)
        self.lock = threading.RLock()
        self.rules: dict[str, dict] = {r["id"]: r for r in store.load_rules()}

    @staticmethod
    def status_of(rule: dict, now: float | None = None) -> str:
        now = now or time.time()
        if not rule["enabled"]:
            return "disabled"
        if rule.get("expires_at") and rule["expires_at"] <= now:
            return "expired"
        if rule.get("times") is not None and rule["hits"] >= rule["times"]:
            return "exhausted"
        return "active"

    def public(self, rule: dict) -> dict:
        now = time.time()
        out = {k: v for k, v in rule.items() if k != "seq"}
        out["status"] = self.status_of(rule, now)
        out["ttl_remaining"] = (
            max(0, round(rule["expires_at"] - now)) if rule.get("expires_at") else None
        )
        out["match_spec"] = match_spec_str(rule["match"])
        out["summary"] = action_summary(rule["action"])
        return out

    def compact(self, rule: dict) -> dict:
        pub = self.public(rule)
        return {
            "id": pub["id"],
            "name": pub["name"],
            "group": pub.get("group"),
            "session": pub.get("session"),
            "status": pub["status"],
            "enabled": pub["enabled"],
            "priority": pub["priority"],
            "hits": pub["hits"],
            "times": pub["times"],
            "ttl_remaining": pub["ttl_remaining"],
            "source": pub["source"],
            "match_spec": pub["match_spec"],
            "summary": pub["summary"],
        }

    def ordered(self) -> list[dict]:
        with self.lock:
            return sorted(self.rules.values(), key=lambda r: (-(r.get("priority") or 0), -r["seq"]))

    def list(
        self,
        group: str | None = None,
        status: str | None = None,
        session: str | None = None,
        compact: bool = False,
    ) -> list[dict]:
        out = []
        for r in self.ordered():
            if group and r.get("group") != group:
                continue
            if session and r.get("session") != session:
                continue
            pub = self.compact(r) if compact else self.public(r)
            if status and pub["status"] != status:
                continue
            out.append(pub)
        return out

    def get(self, rule_id: str) -> dict | None:
        with self.lock:
            r = self.rules.get(rule_id)
            return self.public(r) if r else None

    def active_count(self, session: str | None = None) -> int:
        now = time.time()
        with self.lock:
            return sum(
                1
                for r in self.rules.values()
                if (not session or r.get("session") in (None, session)) and self.status_of(r, now) == "active"
            )

    def create(self, payload: dict, source: str = "api") -> dict:
        match = normalize_match(payload.get("match"))
        action = normalize_action(payload.get("action"))
        times = payload.get("times")
        if times in ("", 0, "0"):
            times = None
        if times is not None:
            try:
                times = int(times)
            except (TypeError, ValueError) as e:
                raise RuleError("times must be an integer") from e
            if times < 1:
                raise RuleError("times must be >= 1")
        expires_at = payload.get("expires_at")
        if expires_at is None and payload.get("ttl") not in (None, ""):
            try:
                ttl = parse_duration(payload["ttl"])
            except ValueError as e:
                raise RuleError(str(e)) from e
            expires_at = time.time() + ttl if ttl else None
        seq, rid = self.store.next_rule_id()
        rule = {
            "seq": seq,
            "id": rid,
            "name": payload.get("name") or None,
            "group": payload.get("group") or None,
            "session": payload.get("session") or None,
            "priority": int(payload.get("priority") or 0),
            "match": match,
            "action": action,
            "times": times,
            "hits": 0,
            "expires_at": expires_at,
            "enabled": bool(payload.get("enabled", True)),
            "source": payload.get("source") or source,
            "created_at": time.time(),
        }
        with self.lock:
            self.rules[rid] = rule
            self.store.save_rule(rule)
        pub = self.public(rule)
        self.on_change("created", pub)
        return pub

    def update(self, rule_id: str, payload: dict) -> dict:
        with self.lock:
            rule = self.rules.get(rule_id)
            if not rule:
                raise RuleError(f"rule {rule_id} not found", "RULE_NOT_FOUND")
            new = dict(rule)
            if "match" in payload:
                new["match"] = normalize_match(payload["match"])
            if "action" in payload:
                new["action"] = normalize_action(payload["action"])
            if "name" in payload:
                new["name"] = payload["name"] or None
            if "group" in payload:
                new["group"] = payload["group"] or None
            if "session" in payload:
                new["session"] = payload["session"] or None
            if "priority" in payload:
                new["priority"] = int(payload["priority"] or 0)
            if "enabled" in payload:
                new["enabled"] = bool(payload["enabled"])
            if "times" in payload:
                t = payload["times"]
                new["times"] = int(t) if t not in (None, "", 0, "0") else None
            if payload.get("reset_hits"):
                new["hits"] = 0
            if "ttl" in payload:
                try:
                    ttl = parse_duration(payload["ttl"])
                except ValueError as e:
                    raise RuleError(str(e)) from e
                new["expires_at"] = time.time() + ttl if ttl else None
            self.rules[rule_id] = new
            self.store.save_rule(new)
        pub = self.public(new)
        self.on_change("updated", pub)
        return pub

    def delete(self, rule_id: str) -> dict:
        with self.lock:
            rule = self.rules.pop(rule_id, None)
            if not rule:
                raise RuleError(f"rule {rule_id} not found", "RULE_NOT_FOUND")
            self.store.delete_rule(rule_id)
        pub = self.public(rule)
        self.on_change("deleted", pub)
        return pub

    def delete_all(self, group: str | None = None, session: str | None = None) -> list[str]:
        with self.lock:
            if not group and not session:
                ids = list(self.rules.keys())
                self.rules.clear()
                self.store.delete_all_rules()
            else:
                ids = [
                    rid
                    for rid, r in list(self.rules.items())
                    if (not group or r.get("group") == group)
                    and (not session or r.get("session") == session)
                ]
                for rid in ids:
                    self.rules.pop(rid, None)
                    self.store.delete_rule(rid)
        self.on_change("cleared", {"group": group, "session": session, "ids": ids})
        return ids

    def set_enabled_bulk(
        self,
        enabled: bool,
        ids: list[str] | None = None,
        group: str | None = None,
        session: str | None = None,
    ) -> list[str]:
        changed: list[str] = []
        with self.lock:
            if ids is not None:
                for rid in ids:
                    r = self.rules.get(rid)
                    if not r:
                        raise RuleError(f"rule {rid} not found", "RULE_NOT_FOUND")
                targets = [self.rules[rid] for rid in ids]
            else:
                targets = [
                    r
                    for r in self.rules.values()
                    if (not group or r.get("group") == group)
                    and (not session or r.get("session") == session)
                ]
            for r in targets:
                if r["enabled"] != enabled:
                    r["enabled"] = enabled
                    self.store.save_rule(r)
                    changed.append(r["id"])
        self.on_change("cleared", {"enabled": enabled, "ids": changed})
        return changed

    def disable_all(self, group: str | None = None, session: str | None = None) -> int:
        return len(self.set_enabled_bulk(False, group=group, session=session))

    def enable_all(self, group: str | None = None, session: str | None = None) -> int:
        return len(self.set_enabled_bulk(True, group=group, session=session))

    def solo(self, rule_id: str, all_rules: bool = False) -> dict:
        """Enable rule_id and disable competing rules (same group, or same match URL, or all)."""
        disabled: list[str] = []
        with self.lock:
            target = self.rules.get(rule_id)
            if not target:
                raise RuleError(f"rule {rule_id} not found", "RULE_NOT_FOUND")
            t_group = target.get("group")
            t_sess = target.get("session")
            t_url = target["match"].get("url")
            t_method = target["match"].get("method")
            if not target["enabled"]:
                target["enabled"] = True
                self.store.save_rule(target)
            for rid, r in self.rules.items():
                if rid == rule_id or not r["enabled"]:
                    continue
                if t_sess and r.get("session") != t_sess:
                    continue
                same_group = bool(t_group and r.get("group") == t_group)
                same_target = (
                    r["match"].get("url") == t_url
                    and (t_method == "*" or r["match"].get("method") in (t_method, "*"))
                )
                if all_rules or same_group or same_target:
                    r["enabled"] = False
                    self.store.save_rule(r)
                    disabled.append(rid)
            pub = self.compact(target)
        self.on_change("cleared", {"solo": rule_id, "disabled": disabled})
        return {"rule": pub, "disabled": disabled}

    def _session_ordered(self, session: str | None) -> list[dict]:
        """Sort active candidates: higher priority first, session-specific before global, newest first."""
        rules = list(self.rules.values())
        return sorted(
            rules,
            key=lambda r: (
                -(r.get("priority") or 0),
                0 if (session and r.get("session") == session) else 1,
                -r["seq"],
            ),
        )

    def find_match(self, *, session: str | None = None, **req) -> dict | None:
        """Find the first active HTTP rule matching the request and count a hit."""
        now = time.time()
        with self.lock:
            for rule in self._session_ordered(session):
                if rule["action"]["type"] == "ws_mock":
                    continue
                r_sess = rule.get("session")
                if r_sess and r_sess != session:
                    continue
                if self.status_of(rule, now) != "active":
                    continue
                if match_request(rule["match"], **req):
                    rule["hits"] += 1
                    self.store.update_hits(rule["id"], rule["hits"])
                    hit = dict(rule)
                    break
            else:
                return None
        self.on_change("hit", self.public(hit))
        return hit

    def find_ws_match(self, *, session: str | None = None, **ws_info) -> dict | None:
        """Find the first active ws_mock rule matching a WebSocket frame."""
        now = time.time()
        with self.lock:
            for rule in self._session_ordered(session):
                if rule["action"]["type"] != "ws_mock":
                    continue
                r_sess = rule.get("session")
                if r_sess and r_sess != session:
                    continue
                if self.status_of(rule, now) != "active":
                    continue
                if match_ws_message(rule["match"], **ws_info):
                    rule["hits"] += 1
                    self.store.update_hits(rule["id"], rule["hits"])
                    hit = dict(rule)
                    break
            else:
                return None
        self.on_change("hit", self.public(hit))
        return hit
