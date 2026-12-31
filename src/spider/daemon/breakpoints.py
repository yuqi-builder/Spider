"""Interactive Breakpoint engine: pause in-flight HTTP requests/responses for live UI or MCP editing."""

from __future__ import annotations

import asyncio
import base64
import json
import threading
import time
from collections.abc import Callable
from typing import Any

from mitmproxy import http

from .rules import RuleError, match_request, match_spec_str, normalize_match

DEFAULT_BREAKPOINT_TIMEOUT_S = 180.0


class BreakpointManager:
    """Manages persisted breakpoint rules and currently paused in-flight HTTP flows."""

    def __init__(self, store, on_change: Callable[[str, dict[str, Any]], None] | None = None):
        self.store = store
        self.on_change = on_change or (lambda kind, payload: None)
        self.lock = threading.RLock()
        self.rules: dict[str, dict[str, Any]] = {r["id"]: r for r in store.load_breakpoints()}
        self._pending: dict[str, dict[str, Any]] = {}
        self._pending_seq = 0

    # ------------------------------------------------------------ rule CRUD
    def list_rules(self) -> list[dict[str, Any]]:
        with self.lock:
            ordered = sorted(self.rules.values(), key=lambda r: -r["seq"])
            return [self._public_rule(r) for r in ordered]

    def get_rule(self, bp_id: str) -> dict[str, Any] | None:
        with self.lock:
            r = self.rules.get(bp_id)
            return self._public_rule(r) if r else None

    def _public_rule(self, r: dict[str, Any]) -> dict[str, Any]:
        out = {k: v for k, v in r.items() if k != "seq"}
        out["match_spec"] = match_spec_str(r["match"])
        return out

    def create_rule(self, payload: dict[str, Any], source: str = "api") -> dict[str, Any]:
        match = normalize_match(payload.get("match"))
        on_req = bool(payload.get("on_request", True))
        on_resp = bool(payload.get("on_response", False))
        if not on_req and not on_resp:
            raise RuleError("breakpoint must enable at least one of on_request or on_response")
        seq, bp_id = self.store.next_breakpoint_id()
        rule = {
            "seq": seq,
            "id": bp_id,
            "name": (payload.get("name") or "").strip() or None,
            "match": match,
            "on_request": on_req,
            "on_response": on_resp,
            "enabled": bool(payload.get("enabled", True)),
            "hits": 0,
            "source": payload.get("source") or source,
            "created_at": time.time(),
        }
        with self.lock:
            self.rules[bp_id] = rule
            self.store.save_breakpoint(rule)
        pub = self._public_rule(rule)
        self.on_change("breakpoint_rule", {"kind": "created", "rule": pub})
        return pub

    def update_rule(self, bp_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            rule = self.rules.get(bp_id)
            if not rule:
                raise RuleError(f"breakpoint {bp_id} not found", "BREAKPOINT_NOT_FOUND")
            nxt = dict(rule)
            if "name" in payload:
                nxt["name"] = (payload["name"] or "").strip() or None
            if "match" in payload:
                nxt["match"] = normalize_match(payload["match"])
            if "on_request" in payload:
                nxt["on_request"] = bool(payload["on_request"])
            if "on_response" in payload:
                nxt["on_response"] = bool(payload["on_response"])
            if not nxt["on_request"] and not nxt["on_response"]:
                raise RuleError("breakpoint must enable at least one of on_request or on_response")
            if "enabled" in payload:
                nxt["enabled"] = bool(payload["enabled"])
            self.rules[bp_id] = nxt
            self.store.save_breakpoint(nxt)
        pub = self._public_rule(nxt)
        self.on_change("breakpoint_rule", {"kind": "updated", "rule": pub})
        return pub

    def delete_rule(self, bp_id: str) -> dict[str, Any]:
        with self.lock:
            rule = self.rules.pop(bp_id, None)
            if not rule:
                raise RuleError(f"breakpoint {bp_id} not found", "BREAKPOINT_NOT_FOUND")
            self.store.delete_breakpoint(bp_id)
        pub = self._public_rule(rule)
        self.on_change("breakpoint_rule", {"kind": "deleted", "rule": pub})
        return pub

    def clear_rules(self) -> int:
        with self.lock:
            n = len(self.rules)
            self.rules.clear()
            self.store.delete_all_breakpoints()
        self.on_change("breakpoint_rule", {"kind": "cleared", "deleted": n})
        return n

    def find_match(self, phase: str, **req) -> dict[str, Any] | None:
        key = "on_request" if phase == "request" else "on_response"
        with self.lock:
            ordered = sorted(self.rules.values(), key=lambda r: -r["seq"])
            for r in ordered:
                if not r["enabled"] or not r.get(key):
                    continue
                if match_request(r["match"], **req):
                    r["hits"] = int(r.get("hits") or 0) + 1
                    self.store.save_breakpoint(r)
                    return dict(r)
        return None

    # ------------------------------------------------------------ runtime pause / resolve
    def list_pending(self) -> list[dict[str, Any]]:
        with self.lock:
            items = [entry["snapshot"] for entry in self._pending.values()]
        items.sort(key=lambda x: x["paused_at"])
        return items

    def get_pending(self, pending_id: str) -> dict[str, Any] | None:
        with self.lock:
            entry = self._pending.get(pending_id)
            return dict(entry["snapshot"]) if entry else None

    def _snapshot_flow(self, pending_id: str, bp_id: str, phase: str, flow: http.HTTPFlow) -> dict[str, Any]:
        req = flow.request
        req_raw = req.get_content(strict=False) or b""
        try:
            req_text: str | None = req_raw.decode("utf-8")
            req_b64 = None
        except UnicodeDecodeError:
            req_text = None
            req_b64 = base64.b64encode(req_raw).decode()

        snap: dict[str, Any] = {
            "id": pending_id,
            "breakpoint_id": bp_id,
            "phase": phase,
            "paused_at": round(time.time(), 3),
            "request": {
                "method": req.method,
                "url": req.pretty_url,
                "scheme": req.scheme,
                "host": req.pretty_host,
                "port": req.port,
                "path": req.path,
                "headers": [[k, v] for k, v in req.headers.items(multi=True)],
                "body": req_text,
                "body_b64": req_b64,
                "size": len(req_raw),
            },
        }
        if phase == "response" and flow.response is not None:
            resp = flow.response
            resp_raw = resp.get_content(strict=False) or b""
            try:
                resp_text: str | None = resp_raw.decode("utf-8")
                resp_b64 = None
            except UnicodeDecodeError:
                resp_text = None
                resp_b64 = base64.b64encode(resp_raw).decode()
            snap["response"] = {
                "status": resp.status_code,
                "headers": [[k, v] for k, v in resp.headers.items(multi=True)],
                "body": resp_text,
                "body_b64": resp_b64,
                "size": len(resp_raw),
            }
        return snap

    async def pause_and_wait(
        self,
        flow: http.HTTPFlow,
        bp_rule: dict[str, Any],
        phase: str,
        timeout: float = DEFAULT_BREAKPOINT_TIMEOUT_S,
    ) -> dict[str, Any]:
        loop = asyncio.get_running_loop()
        ev = asyncio.Event()
        with self.lock:
            self._pending_seq += 1
            pid = f"p{self._pending_seq}"
            snap = self._snapshot_flow(pid, bp_rule["id"], phase, flow)
            self._pending[pid] = {
                "id": pid,
                "event": ev,
                "loop": loop,
                "decision": None,
                "snapshot": snap,
            }

        self.on_change("breakpoint_hit", snap)

        try:
            await asyncio.wait_for(ev.wait(), timeout=timeout)
        except TimeoutError:
            decision = {"action": "original", "timeout": True}
        else:
            with self.lock:
                entry = self._pending.get(pid)
                decision = (entry or {}).get("decision") or {"action": "original"}
        finally:
            with self.lock:
                self._pending.pop(pid, None)
            self.on_change("breakpoint_resolved", {"id": pid, "phase": phase, "action": decision.get("action")})

        self._apply_decision(flow, phase, decision)
        return decision

    def resolve(self, pending_id: str, decision: dict[str, Any]) -> dict[str, Any]:
        action = str(decision.get("action") or "continue").lower()
        if action not in ("continue", "original", "drop", "abort"):
            raise RuleError("action must be one of: continue, original, drop, abort")
        with self.lock:
            entry = self._pending.get(pending_id)
            if not entry:
                raise RuleError(f"pending breakpoint {pending_id} not found", "BREAKPOINT_NOT_FOUND")
            entry["decision"] = {**decision, "action": action}
            loop: asyncio.AbstractEventLoop = entry["loop"]
            ev: asyncio.Event = entry["event"]
        loop.call_soon_threadsafe(ev.set)
        return {"id": pending_id, "resolved": True, "action": action}

    def resolve_all(self, action: str = "original") -> int:
        with self.lock:
            ids = list(self._pending.keys())
        count = 0
        for pid in ids:
            try:
                self.resolve(pid, {"action": action})
                count += 1
            except RuleError:
                pass
        return count

    @staticmethod
    def _set_headers(target_headers, raw_headers: Any) -> None:
        if raw_headers is None:
            return
        target_headers.clear()
        if isinstance(raw_headers, dict):
            for k, v in raw_headers.items():
                target_headers[str(k)] = str(v)
        elif isinstance(raw_headers, list):
            for pair in raw_headers:
                if isinstance(pair, (list, tuple)) and len(pair) == 2:
                    target_headers.add(str(pair[0]), str(pair[1]))

    @staticmethod
    def _decode_edit_body(payload: dict[str, Any]) -> bytes | None:
        if "body_json" in payload and payload["body_json"] is not None:
            return json.dumps(payload["body_json"], ensure_ascii=False).encode("utf-8")
        if "body_b64" in payload and payload["body_b64"] is not None:
            return base64.b64decode(payload["body_b64"])
        if "body" in payload and payload["body"] is not None:
            return str(payload["body"]).encode("utf-8")
        return None

    def _apply_decision(self, flow: http.HTTPFlow, phase: str, decision: dict[str, Any]) -> None:
        action = decision.get("action") or "original"
        if action == "original":
            return
        if action == "drop":
            flow.metadata["spider_note"] = f"breakpoint ({phase}): connection dropped"
            flow.kill()
            return
        if action == "abort":
            status = int(decision.get("status") or 503)
            body = self._decode_edit_body(decision) or f"Aborted at Spider breakpoint ({status})".encode()
            flow.response = http.Response.make(status, body, {"Content-Type": "text/plain; charset=utf-8"})
            flow.metadata["spider_note"] = f"breakpoint ({phase}): aborted with {status}"
            return

        # action == "continue" with edits
        if phase == "request":
            req = flow.request
            if decision.get("method"):
                req.method = str(decision["method"]).upper()
            if decision.get("url"):
                req.url = str(decision["url"])
            if "headers" in decision:
                self._set_headers(req.headers, decision["headers"])
            body = self._decode_edit_body(decision)
            if body is not None:
                req.content = body
            flow.metadata["spider_note"] = "breakpoint: request edited"
        elif phase == "response" and flow.response is not None:
            resp = flow.response
            if decision.get("status") is not None:
                resp.status_code = int(decision["status"])
            if "headers" in decision:
                self._set_headers(resp.headers, decision["headers"])
            body = self._decode_edit_body(decision)
            if body is not None:
                resp.content = body
            flow.metadata["spider_note"] = "breakpoint: response edited"
