"""Programmable Scripting Engine (multi-language interface; native Python runtime implemented)."""

from __future__ import annotations

import asyncio
import base64
import inspect
import json
import logging
import os
import threading
import time
import traceback
from collections import deque
from collections.abc import Callable
from typing import Any

import httpx
from mitmproxy import http

from .rules import RuleError, match_request, match_spec_str, normalize_match

log = logging.getLogger("spider.scripts")

SUPPORTED_LANGS = {"python", "js"}
IMPLEMENTED_LANGS = {"python"}
MAX_CONSOLE_LOGS = 500

SCRIPT_TEMPLATES: dict[str, dict[str, str]] = {
    "modify_json": {
        "name": "Patch JSON Response",
        "description": "Modify a JSON field on the real upstream response",
        "lang": "python",
        "code": (
            "def on_response(flow, ctx):\n"
            "    data = flow.response.json()\n"
            "    if isinstance(data, dict):\n"
            "        data['patched_by_script'] = True\n"
            "        flow.response.set_json(data)\n"
            "        ctx.log('Patched JSON for', flow.path)\n"
        ),
    },
    "inject_header": {
        "name": "Dynamic Request Header / HMAC",
        "description": "Add dynamic headers, timestamps or signatures to outgoing requests",
        "lang": "python",
        "code": (
            "import hashlib, time\n\n"
            "def on_request(flow, ctx):\n"
            "    ts = str(int(time.time()))\n"
            "    sig = hashlib.sha256((flow.path + ts).encode()).hexdigest()[:16]\n"
            "    flow.headers['X-Spider-Ts'] = ts\n"
            "    flow.headers['X-Spider-Sig'] = sig\n"
            "    ctx.log('Signed request:', flow.method, flow.path, sig)\n"
        ),
    },
    "mock_response": {
        "name": "Short-Circuit Mock Response",
        "description": "Return a dynamic response without hitting the upstream server",
        "lang": "python",
        "code": (
            "def on_request(flow, ctx):\n"
            "    count = ctx.shared.get('hits', 0) + 1\n"
            "    ctx.shared['hits'] = count\n"
            "    flow.respond(200, {'ok': True, 'hit': count, 'path': flow.path})\n"
            "    ctx.log('Mocked response #', count)\n"
        ),
    },
    "async_http": {
        "name": "Async External API Call",
        "description": "Call an external service asynchronously inside on_request / on_response",
        "lang": "python",
        "code": (
            "async def on_request(flow, ctx):\n"
            "    # Example: enrich header from another local service\n"
            "    # resp = await ctx.http.get('http://127.0.0.1:4000/token')\n"
            "    # flow.headers['Authorization'] = f'Bearer {resp.text}'\n"
            "    ctx.log('Async hook ran for', flow.url)\n"
        ),
    },
    "ws_filter": {
        "name": "WebSocket Frame Inspector / Modifier",
        "description": "Inspect, edit, or drop WebSocket frames in real time",
        "lang": "python",
        "code": (
            "def on_ws(message, flow, ctx):\n"
            "    ctx.log(f'[{message.direction}] {message.text}')\n"
            "    if message.is_text and 'secret' in (message.text or ''):\n"
            "        message.text = message.text.replace('secret', '***')\n"
        ),
    },
}


class _ResponseWrapper:
    def __init__(self, flow: http.HTTPFlow):
        self._flow = flow

    @property
    def exists(self) -> bool:
        return self._flow.response is not None

    @property
    def status(self) -> int | None:
        return self._flow.response.status_code if self._flow.response is not None else None

    @status.setter
    def status(self, code: int) -> None:
        if self._flow.response is not None:
            self._flow.response.status_code = int(code)

    @property
    def headers(self):
        return self._flow.response.headers if self._flow.response is not None else {}

    @property
    def content(self) -> bytes:
        if self._flow.response is None:
            return b""
        return self._flow.response.get_content(strict=False) or b""

    @content.setter
    def content(self, data: bytes) -> None:
        if self._flow.response is not None:
            self._flow.response.content = data

    @property
    def text(self) -> str:
        return self.content.decode("utf-8", errors="replace")

    @text.setter
    def text(self, val: str) -> None:
        if self._flow.response is not None:
            self._flow.response.content = str(val).encode("utf-8")

    def json(self) -> Any:
        raw = self.text
        return json.loads(raw) if raw.strip() else None

    def set_json(self, obj: Any) -> None:
        if self._flow.response is not None:
            self._flow.response.content = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self._flow.response.headers["Content-Type"] = "application/json; charset=utf-8"


class ScriptFlow:
    """Ergonomic wrapper around mitmproxy HTTPFlow for user scripts."""

    def __init__(self, flow: http.HTTPFlow):
        self._flow = flow
        self.response = _ResponseWrapper(flow)

    @property
    def raw(self) -> http.HTTPFlow:
        return self._flow

    @property
    def method(self) -> str:
        return self._flow.request.method

    @method.setter
    def method(self, value: str) -> None:
        self._flow.request.method = str(value).upper()

    @property
    def url(self) -> str:
        return self._flow.request.pretty_url

    @url.setter
    def url(self, value: str) -> None:
        self._flow.request.url = str(value)

    @property
    def scheme(self) -> str:
        return self._flow.request.scheme

    @scheme.setter
    def scheme(self, value: str) -> None:
        self._flow.request.scheme = str(value)

    @property
    def host(self) -> str:
        return self._flow.request.pretty_host

    @host.setter
    def host(self, value: str) -> None:
        self._flow.request.host = str(value)

    @property
    def port(self) -> int:
        return self._flow.request.port

    @port.setter
    def port(self, value: int) -> None:
        self._flow.request.port = int(value)

    @property
    def path(self) -> str:
        return self._flow.request.path

    @path.setter
    def path(self, value: str) -> None:
        self._flow.request.path = str(value)

    @property
    def query(self):
        return self._flow.request.query

    @property
    def headers(self):
        return self._flow.request.headers

    @property
    def content(self) -> bytes:
        return self._flow.request.get_content(strict=False) or b""

    @content.setter
    def content(self, data: bytes) -> None:
        self._flow.request.content = data

    @property
    def text(self) -> str:
        return self.content.decode("utf-8", errors="replace")

    @text.setter
    def text(self, val: str) -> None:
        self._flow.request.content = str(val).encode("utf-8")

    def json(self) -> Any:
        raw = self.text
        return json.loads(raw) if raw.strip() else None

    def set_json(self, obj: Any) -> None:
        self._flow.request.content = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self._flow.request.headers["Content-Type"] = "application/json; charset=utf-8"

    def respond(
        self,
        status: int = 200,
        body: Any = "",
        headers: dict[str, str] | None = None,
    ) -> None:
        hdrs = dict(headers or {})
        if isinstance(body, (dict, list)):
            content = json.dumps(body, ensure_ascii=False).encode("utf-8")
            if not any(k.lower() == "content-type" for k in hdrs):
                hdrs["Content-Type"] = "application/json; charset=utf-8"
        elif isinstance(body, bytes):
            content = body
        else:
            content = str(body).encode("utf-8")
        self._flow.response = http.Response.make(int(status), content, hdrs)

    def kill(self) -> None:
        self._flow.kill()


class ScriptWSMessage:
    """Ergonomic wrapper around a mitmproxy WebSocket message."""

    def __init__(self, msg):
        self._msg = msg

    @property
    def direction(self) -> str:
        return "client" if self._msg.from_client else "server"

    @property
    def is_text(self) -> bool:
        return bool(self._msg.is_text)

    @property
    def content(self) -> bytes:
        return bytes(self._msg.content)

    @content.setter
    def content(self, data: bytes) -> None:
        self._msg.content = data

    @property
    def text(self) -> str | None:
        return self._msg.text if self._msg.is_text else None

    @text.setter
    def text(self, val: str) -> None:
        self._msg.content = str(val).encode("utf-8")

    def json(self) -> Any:
        if not self._msg.is_text:
            return None
        return json.loads(self._msg.text)

    def set_json(self, obj: Any) -> None:
        self._msg.content = json.dumps(obj, ensure_ascii=False).encode("utf-8")

    def drop(self) -> None:
        self._msg.drop()


class _AsyncHttpHelper:
    """Lightweight async HTTP client exposed as ctx.http inside scripts."""

    async def request(self, method: str, url: str, **kwargs) -> httpx.Response:
        timeout = kwargs.pop("timeout", 15.0)
        async with httpx.AsyncClient(timeout=timeout, verify=False) as client:
            return await client.request(method, url, **kwargs)

    async def get(self, url: str, **kwargs) -> httpx.Response:
        return await self.request("GET", url, **kwargs)

    async def post(self, url: str, **kwargs) -> httpx.Response:
        return await self.request("POST", url, **kwargs)

    async def put(self, url: str, **kwargs) -> httpx.Response:
        return await self.request("PUT", url, **kwargs)

    async def delete(self, url: str, **kwargs) -> httpx.Response:
        return await self.request("DELETE", url, **kwargs)


class ScriptContext:
    def __init__(self, script_id: str, shared: dict[str, Any], log_fn: Callable[[str, str, str], None]):
        self.script_id = script_id
        self.shared = shared
        self.env = os.environ
        self.http = _AsyncHttpHelper()
        self.base64 = base64
        self._log_fn = log_fn

    def log(self, *args: Any, level: str = "info") -> None:
        msg = " ".join(
            json.dumps(a, ensure_ascii=False) if isinstance(a, (dict, list)) else str(a) for a in args
        )
        self._log_fn(self.script_id, level, msg)


class ScriptEngine:
    """Manages persisted scripts, compiles Python hooks, runs them on flows, and streams console logs."""

    def __init__(self, store, on_event: Callable[[str, dict[str, Any]], None] | None = None):
        self.store = store
        self.on_event = on_event or (lambda ev, data: None)
        self.lock = threading.RLock()
        self.scripts: dict[str, dict[str, Any]] = {}
        self._compiled: dict[str, dict[str, Any]] = {}
        self.shared_state: dict[str, Any] = {}
        self._logs: deque[dict[str, Any]] = deque(maxlen=MAX_CONSOLE_LOGS)
        self._log_seq = 0

        for s in store.load_scripts():
            self.scripts[s["id"]] = s
            if s["enabled"] and s["lang"] == "python":
                try:
                    self._compile_locked(s)
                except Exception as exc:
                    self._record_log(s["id"], "error", f"compile error on startup: {exc}")

    # ------------------------------------------------------------ logging
    def _record_log(self, script_id: str, level: str, message: str) -> dict[str, Any]:
        with self.lock:
            self._log_seq += 1
            entry = {
                "seq": self._log_seq,
                "script_id": script_id,
                "level": level,
                "message": message,
                "ts": round(time.time(), 3),
            }
            self._logs.append(entry)
        self.on_event("script_log", entry)
        return entry

    def get_logs(self, script_id: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
        with self.lock:
            items = list(self._logs)
        if script_id:
            items = [x for x in items if x["script_id"] == script_id]
        return items[-limit:]

    def clear_logs(self, script_id: str | None = None) -> int:
        with self.lock:
            if not script_id:
                n = len(self._logs)
                self._logs.clear()
                return n
            before = len(self._logs)
            self._logs = deque((x for x in self._logs if x["script_id"] != script_id), maxlen=MAX_CONSOLE_LOGS)
            return before - len(self._logs)

    # ------------------------------------------------------------ compilation
    def _compile_locked(self, script: dict[str, Any]) -> dict[str, Any]:
        lang = script.get("lang") or "python"
        if lang not in IMPLEMENTED_LANGS:
            raise RuleError(
                f"script language {lang!r} is reserved for future runtime support; currently supported: {sorted(IMPLEMENTED_LANGS)}",
                "UNSUPPORTED_LANG",
            )
        code = script.get("code") or ""
        try:
            compiled = compile(code, f"<spider-script:{script['id']}>", "exec")
        except SyntaxError as e:
            raise RuleError(f"Python syntax error at line {e.lineno}: {e.msg}", "SCRIPT_SYNTAX_ERROR") from e

        sid = script["id"]

        def _script_print(*args, **kwargs):
            sep = kwargs.get("sep", " ")
            self._record_log(sid, "info", sep.join(str(a) for a in args))

        ns: dict[str, Any] = {"__builtins__": __builtins__, "print": _script_print}
        try:
            exec(compiled, ns, ns)  # noqa: S102
        except Exception as e:
            raise RuleError(f"Script initialization failed: {e}", "SCRIPT_INIT_ERROR") from e

        hooks = {
            "on_request": ns.get("on_request") if callable(ns.get("on_request")) else None,
            "on_response": ns.get("on_response") if callable(ns.get("on_response")) else None,
            "on_ws": ns.get("on_ws") if callable(ns.get("on_ws")) else None,
        }
        self._compiled[sid] = hooks
        return hooks

    def _public(self, s: dict[str, Any]) -> dict[str, Any]:
        out = {k: v for k, v in s.items() if k != "seq"}
        out["match_spec"] = match_spec_str(s["match"])
        hooks = self._compiled.get(s["id"]) or {}
        out["detected_hooks"] = [k for k, fn in hooks.items() if fn is not None]
        return out

    # ------------------------------------------------------------ CRUD
    def list(self) -> list[dict[str, Any]]:
        with self.lock:
            ordered = sorted(self.scripts.values(), key=lambda r: -r["seq"])
            return [self._public(r) for r in ordered]

    def get(self, script_id: str) -> dict[str, Any] | None:
        with self.lock:
            s = self.scripts.get(script_id)
            return self._public(s) if s else None

    def create(self, payload: dict[str, Any], source: str = "api") -> dict[str, Any]:
        lang = str(payload.get("lang") or "python").lower()
        if lang not in SUPPORTED_LANGS:
            raise RuleError(f"lang must be one of {sorted(SUPPORTED_LANGS)}")
        match = normalize_match(payload.get("match") or "*")
        code = str(payload.get("code") or "")
        if not code.strip():
            raise RuleError("script code cannot be empty")
        now = time.time()
        seq, sid = self.store.next_script_id()
        script = {
            "seq": seq,
            "id": sid,
            "name": (payload.get("name") or "").strip() or f"Script {sid}",
            "lang": lang,
            "match": match,
            "code": code,
            "enabled": bool(payload.get("enabled", True)),
            "hits": 0,
            "last_error": None,
            "source": payload.get("source") or source,
            "created_at": now,
            "updated_at": now,
        }
        with self.lock:
            if script["enabled"] or lang in IMPLEMENTED_LANGS:
                self._compile_locked(script)
            self.scripts[sid] = script
            self.store.save_script(script)
        pub = self._public(script)
        self.on_event("script", {"kind": "created", "script": pub})
        return pub

    def update(self, script_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            cur = self.scripts.get(script_id)
            if not cur:
                raise RuleError(f"script {script_id} not found", "SCRIPT_NOT_FOUND")
            nxt = dict(cur)
            if "name" in payload:
                nxt["name"] = (payload["name"] or "").strip() or cur["name"]
            if "lang" in payload:
                lang = str(payload["lang"]).lower()
                if lang not in SUPPORTED_LANGS:
                    raise RuleError(f"lang must be one of {sorted(SUPPORTED_LANGS)}")
                nxt["lang"] = lang
            if "match" in payload:
                nxt["match"] = normalize_match(payload["match"])
            if "code" in payload:
                code = str(payload["code"] or "")
                if not code.strip():
                    raise RuleError("script code cannot be empty")
                nxt["code"] = code
                nxt["last_error"] = None
            if "enabled" in payload:
                nxt["enabled"] = bool(payload["enabled"])
            nxt["updated_at"] = time.time()
            if nxt["enabled"] or ("code" in payload and nxt["lang"] in IMPLEMENTED_LANGS):
                self._compile_locked(nxt)
            self.scripts[script_id] = nxt
            self.store.save_script(nxt)
        pub = self._public(nxt)
        self.on_event("script", {"kind": "updated", "script": pub})
        return pub

    def delete(self, script_id: str) -> dict[str, Any]:
        with self.lock:
            cur = self.scripts.pop(script_id, None)
            if not cur:
                raise RuleError(f"script {script_id} not found", "SCRIPT_NOT_FOUND")
            self._compiled.pop(script_id, None)
            self.store.delete_script(script_id)
        pub = self._public(cur)
        self.on_event("script", {"kind": "deleted", "script": pub})
        return pub

    # ------------------------------------------------------------ execution
    def _matching_scripts(self, hook_name: str, req_info: dict[str, Any]) -> list[tuple[dict[str, Any], Callable]]:
        out: list[tuple[dict[str, Any], Callable]] = []
        with self.lock:
            ordered = sorted(self.scripts.values(), key=lambda r: -r["seq"])
            for s in ordered:
                if not s["enabled"] or s["lang"] != "python":
                    continue
                hooks = self._compiled.get(s["id"])
                if not hooks or not hooks.get(hook_name):
                    continue
                if match_request(s["match"], **req_info):
                    out.append((s, hooks[hook_name]))
        return out

    async def run_http_hook(self, hook_name: str, flow: http.HTTPFlow, req_info: dict[str, Any]) -> list[str]:
        matched = self._matching_scripts(hook_name, req_info)
        if not matched:
            return []
        ran: list[str] = []
        wrapper = ScriptFlow(flow)
        for script, fn in matched:
            sid = script["id"]
            ctx = ScriptContext(sid, self.shared_state, self._record_log)
            try:
                res = fn(wrapper, ctx)
                if inspect.isawaitable(res):
                    await asyncio.wait_for(res, timeout=20.0)
                with self.lock:
                    script["hits"] = int(script.get("hits") or 0) + 1
                    script["last_error"] = None
                    self.store.save_script(script)
                ran.append(sid)
            except Exception as exc:
                tb = traceback.format_exc(limit=4)
                err_msg = f"{hook_name} error: {exc}"
                with self.lock:
                    script["last_error"] = err_msg
                    self.store.save_script(script)
                self._record_log(sid, "error", f"{err_msg}\n{tb}")
                log.warning("script %s failed in %s: %s", sid, hook_name, exc)
        return ran

    async def run_ws_hook(self, msg, flow: http.HTTPFlow, req_info: dict[str, Any]) -> list[str]:
        matched = self._matching_scripts("on_ws", req_info)
        if not matched:
            return []
        ran: list[str] = []
        flow_wrap = ScriptFlow(flow)
        msg_wrap = ScriptWSMessage(msg)
        for script, fn in matched:
            sid = script["id"]
            ctx = ScriptContext(sid, self.shared_state, self._record_log)
            try:
                res = fn(msg_wrap, flow_wrap, ctx)
                if inspect.isawaitable(res):
                    await asyncio.wait_for(res, timeout=10.0)
                with self.lock:
                    script["hits"] = int(script.get("hits") or 0) + 1
                    script["last_error"] = None
                    self.store.save_script(script)
                ran.append(sid)
            except Exception as exc:
                err_msg = f"on_ws error: {exc}"
                with self.lock:
                    script["last_error"] = err_msg
                    self.store.save_script(script)
                self._record_log(sid, "error", err_msg)
        return ran
