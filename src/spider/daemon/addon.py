"""mitmproxy addon: rule execution, request rewrite, map_remote, map_local, WebSocket, and flow recording."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import mimetypes
import random
import time
from pathlib import Path
from urllib.parse import unquote, urlparse

from mitmproxy import http

from .. import config
from .breakpoints import BreakpointManager
from .common import EventBus
from .llm import parse_llm_flow, summarize_llm_meta
from .patch import PatchError, apply_patch
from .rules import RuleEngine
from .scripts import ScriptEngine
from .settings import SettingsManager
from .store import Store

log = logging.getLogger("spider.addon")

DEFAULT_TIMEOUT_MS = 30_000


def _body_bytes(action: dict, prefix: str = "") -> tuple[bytes, str | None]:
    bj = f"{prefix}body_json"
    b64 = f"{prefix}body_b64"
    b = f"{prefix}body"
    if bj in action:
        return json.dumps(action[bj], ensure_ascii=False).encode(), "application/json; charset=utf-8"
    if b64 in action:
        return base64.b64decode(action[b64]), None
    if b in action:
        return action[b].encode(), None
    return b"", None


_EXTRA_MIME: dict[str, str] = {
    ".js": "application/javascript",
    ".mjs": "application/javascript",
    ".cjs": "application/javascript",
    ".json": "application/json",
    ".map": "application/json",
    ".css": "text/css",
    ".html": "text/html",
    ".htm": "text/html",
    ".svg": "image/svg+xml",
    ".webp": "image/webp",
    ".wasm": "application/wasm",
    ".xml": "application/xml",
    ".txt": "text/plain",
    ".md": "text/markdown",
}


def _guess_content_type(path: Path) -> str:
    ext = path.suffix.lower()
    mime = _EXTRA_MIME.get(ext) or mimetypes.guess_type(str(path))[0] or "application/octet-stream"
    if mime.startswith("text/") or mime in (
        "application/json",
        "application/javascript",
        "application/xml",
        "image/svg+xml",
    ):
        return f"{mime}; charset=utf-8"
    return mime


def _extract_match_path_prefix(match_url: str) -> str:
    if not match_url:
        return ""
    if "://" in match_url:
        rest = match_url.split("://", 1)[1]
        slash = rest.find("/")
        if slash < 0:
            return ""
        path_pat = rest[slash:]
    else:
        slash = match_url.find("/")
        if slash < 0:
            return ""
        path_pat = match_url[slash:]
    star = path_pat.find("*")
    prefix = path_pat[:star] if star >= 0 else path_pat
    if "/" in prefix and not prefix.endswith("/"):
        prefix = prefix.rsplit("/", 1)[0] + "/"
    return prefix.rstrip("/")


def resolve_map_local_file(action: dict, match_url: str, req_path: str) -> tuple[Path | None, str | None]:
    """Resolve a map_local rule to a concrete file on disk.

    Returns ``(resolved_file, error)`` where ``error`` is ``None``, ``"not_found"``, or ``"forbidden"``.
    """
    base = Path(action["path"]).expanduser()
    if base.is_file():
        return base.resolve(), None
    if not base.is_dir():
        return None, "not_found"

    root_dir = base.resolve()
    src_path = unquote(req_path.split("?", 1)[0]).replace("\\", "/")

    candidates: list[str] = []
    strip = (action.get("strip_prefix") or "").rstrip("/")
    if strip:
        if src_path == strip:
            candidates.append("")
        elif src_path.startswith(strip + "/"):
            candidates.append(src_path[len(strip) + 1 :])
        else:
            candidates.append(src_path.lstrip("/"))
    else:
        candidates.append(src_path.lstrip("/"))
        auto_prefix = _extract_match_path_prefix(match_url)
        if auto_prefix:
            if src_path == auto_prefix:
                candidates.append("")
            elif src_path.startswith(auto_prefix + "/"):
                stripped = src_path[len(auto_prefix) + 1 :]
                if stripped not in candidates:
                    candidates.append(stripped)

    for rel in candidates:
        cand = (root_dir / rel).resolve() if rel else root_dir
        if not cand.is_relative_to(root_dir):
            return None, "forbidden"
        if cand.is_dir():
            idx = (cand / "index.html").resolve()
            if idx.is_file() and idx.is_relative_to(root_dir):
                return idx, None
        elif cand.is_file():
            return cand, None
    return None, "not_found"


def build_mock_response(rule: dict) -> http.Response:
    action = rule["action"]
    content, default_ct = _body_bytes(action)
    headers = dict(action.get("headers") or {})
    if default_ct and not any(k.lower() == "content-type" for k in headers):
        headers["Content-Type"] = default_ct
    headers["x-spider-mock"] = rule["id"]
    return http.Response.make(action["status"], content, headers)


def _proxy_auth_user(flow: http.HTTPFlow) -> str | None:
    """Extract username from Proxy-Authorization: Basic ... (or mitmproxy proxyauth metadata)."""
    pa = flow.metadata.get("proxyauth")
    if isinstance(pa, (list, tuple)) and pa and pa[0]:
        return str(pa[0]).strip()
    hdr = flow.request.headers.get("proxy-authorization")
    if hdr and hdr.lower().startswith("basic "):
        try:
            decoded = base64.b64decode(hdr[6:].strip()).decode("utf-8", errors="ignore")
            user = decoded.split(":", 1)[0].strip()
            if user:
                return user
        except Exception:
            pass
    return None


class SpiderAddon:
    def __init__(
        self,
        store: Store,
        engine: RuleEngine,
        bus: EventBus,
        settings: SettingsManager | None = None,
        breakpoints: BreakpointManager | None = None,
        scripts: ScriptEngine | None = None,
    ):
        self.store = store
        self.engine = engine
        self.bus = bus
        self.settings = settings or SettingsManager()
        self.breakpoints = breakpoints
        self.scripts = scripts

    def _resolve_session(self, flow: http.HTTPFlow) -> str:
        if "spider_session" in flow.metadata:
            return flow.metadata["spider_session"]
        sess = flow.request.headers.pop("x-spider-session", None)
        if sess:
            sess = sess.strip()
        if not sess:
            sess = _proxy_auth_user(flow)
        if not sess:
            sess = self.settings.get().get("active_session") or config.DEFAULT_SESSION
        flow.metadata["spider_session"] = sess
        return sess

    def _decode_req_body_for_match(self, req: http.Request) -> str | None:
        raw = req.get_content(strict=False) or b""
        if not raw:
            return ""
        if len(raw) > config.DEFAULT_BODY_MATCH_LIMIT:
            raw = raw[: config.DEFAULT_BODY_MATCH_LIMIT]
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            return None

    # ------------------------------------------------------------ hooks
    def _client_ip(self, flow: http.HTTPFlow) -> str:
        addr = getattr(flow.client_conn, "peername", None) or getattr(flow.client_conn, "address", None)
        if isinstance(addr, (tuple, list)) and addr:
            return str(addr[0])
        return ""

    async def _apply_throttle(self, flow: http.HTTPFlow, side: str) -> bool:
        """Apply simulated network conditions (latency, bandwidth cap, packet loss). Returns False if dropped."""
        th = self.settings.throttle_for_host(flow.request.pretty_host)
        if not th:
            return True
        if side == "req":
            loss = float(th.get("packet_loss_pct") or 0.0)
            if loss > 0 and random.random() * 100.0 < loss:
                flow.metadata["spider_note"] = f"network throttle: simulated packet loss ({loss:g}%)"
                flow.kill()
                return False
            latency_ms = int(th.get("latency_ms") or 0)
            up_kbps = int(th.get("upload_kbps") or 0)
            req_bytes = len(flow.request.raw_content or b"")
            extra_s = latency_ms / 1000.0
            if up_kbps > 0 and req_bytes > 0:
                extra_s += min(30.0, (req_bytes * 8.0) / (up_kbps * 1000.0))
            if extra_s > 0:
                await asyncio.sleep(extra_s)
        elif side == "resp" and flow.response is not None:
            down_kbps = int(th.get("download_kbps") or 0)
            resp_bytes = len(flow.response.raw_content or b"")
            if down_kbps > 0 and resp_bytes > 0:
                extra_s = min(30.0, (resp_bytes * 8.0) / (down_kbps * 1000.0))
                if extra_s > 0:
                    await asyncio.sleep(extra_s)
        return True

    def _apply_no_caching_req(self, req: http.Request) -> None:
        for hdr in ("if-modified-since", "if-none-match", "if-match", "if-unmodified-since"):
            req.headers.pop(hdr, None)
        req.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        req.headers["Pragma"] = "no-cache"

    def _apply_no_caching_resp(self, resp: http.Response) -> None:
        for hdr in ("etag", "last-modified", "expires"):
            resp.headers.pop(hdr, None)
        resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        resp.headers["Pragma"] = "no-cache"
        resp.headers["Expires"] = "0"

    def _req_match_info(self, req: http.Request) -> dict:
        path, _, query = req.path.partition("?")
        return {
            "method": req.method,
            "scheme": req.scheme,
            "host": req.pretty_host,
            "port": req.port,
            "path": path,
            "query": query,
            "query_items": {k: v for k, v in req.query.items()},
            "headers": {k: v for k, v in req.headers.items()},
            "body_text": self._decode_req_body_for_match(req),
        }

    async def request(self, flow: http.HTTPFlow) -> None:
        req = flow.request
        # Access Control enforcement
        client_ip = self._client_ip(flow)
        if not self.settings.is_client_allowed(client_ip):
            flow.response = http.Response.make(
                403,
                f"Spider Access Control: client IP {client_ip} is not allowed".encode(),
                {"Content-Type": "text/plain; charset=utf-8"},
            )
            return

        if req.pretty_host == "spider.cert":
            p = config.ca_cert_path()
            if p.exists():
                flow.response = http.Response.make(
                    200,
                    p.read_bytes(),
                    {
                        "content-type": "application/x-x509-ca-cert",
                        "content-disposition": 'attachment; filename="spider-ca-cert.crt"',
                    },
                )
                return

        if self.settings.get().get("no_caching"):
            self._apply_no_caching_req(req)

        if not await self._apply_throttle(flow, "req"):
            return

        # Interactive Breakpoint (request phase)
        if self.breakpoints is not None:
            bp = self.breakpoints.find_match("request", **self._req_match_info(req))
            if bp:
                await self.breakpoints.pause_and_wait(flow, bp, "request")
                if flow.response is not None or flow.killed:
                    return

        # Programmable Scripting (request phase)
        if self.scripts is not None:
            ran = await self.scripts.run_http_hook("on_request", flow, self._req_match_info(req))
            if ran:
                flow.metadata["spider_scripts"] = ran
                if flow.response is not None or flow.killed:
                    return

        session = self._resolve_session(flow)
        path, _, query = req.path.partition("?")
        body_text = self._decode_req_body_for_match(req)
        try:
            rule = self.engine.find_match(
                session=session,
                method=req.method,
                scheme=req.scheme,
                host=req.pretty_host,
                port=req.port,
                path=path,
                query=query,
                query_items={k: v for k, v in req.query.items()},
                headers={k: v for k, v in req.headers.items()},
                body_text=body_text,
            )
        except Exception:  # never break traffic because of a rule bug
            log.exception("rule matching failed")
            rule = None

        if rule:
            flow.metadata["spider_rule"] = rule["id"]
            action = rule["action"]
            t = action["type"]
            delay = (action.get("delay_ms") or 0) / 1000

            if t in ("replace", "error"):
                if delay:
                    await asyncio.sleep(delay)
                flow.response = build_mock_response(rule)
            elif t == "patch":
                flow.metadata["spider_patch"] = action
            elif t == "fault":
                kind = action["kind"]
                if kind == "delay":
                    await asyncio.sleep(delay)
                elif kind == "timeout":
                    await asyncio.sleep(delay or DEFAULT_TIMEOUT_MS / 1000)
                    flow.metadata["spider_note"] = "mock: simulated timeout"
                    flow.kill()
                elif kind == "reset":
                    if delay:
                        await asyncio.sleep(delay)
                    flow.metadata["spider_note"] = "mock: simulated connection reset"
                    flow.kill()
            elif t == "rewrite":
                if delay:
                    await asyncio.sleep(delay)
                self._apply_req_rewrite(flow, action)
                resp_patch: dict = {}
                if action.get("resp_ops"):
                    resp_patch["ops"] = action["resp_ops"]
                if "resp_merge" in action:
                    resp_patch["merge"] = action["resp_merge"]
                if action.get("resp_headers"):
                    resp_patch["headers"] = action["resp_headers"]
                if action.get("status"):
                    resp_patch["status"] = action["status"]
                if resp_patch:
                    flow.metadata["spider_patch"] = resp_patch
            elif t == "map_remote":
                if delay:
                    await asyncio.sleep(delay)
                self._apply_map_remote(flow, action)
            elif t == "map_local":
                if delay:
                    await asyncio.sleep(delay)
                await self._apply_map_local(flow, rule)

        # DNS Spoofing: route connection to spoofed IP while preserving original Host header & SNI
        if flow.response is None:
            spoof_ip = self.settings.resolve_dns_spoof(flow.request.pretty_host)
            if spoof_ip:
                orig_scheme = flow.request.scheme
                orig_host = flow.request.pretty_host
                orig_port = flow.request.port
                orig_path = flow.request.path
                default_port = 443 if orig_scheme == "https" else 80
                host_hdr = orig_host if orig_port == default_port else f"{orig_host}:{orig_port}"
                flow.metadata.setdefault("spider_orig_url", (orig_scheme, orig_host, orig_port, orig_path))
                flow.request.host = spoof_ip
                flow.request.headers["Host"] = host_hdr
                flow.server_conn.sni = orig_host
                flow.metadata["spider_mapped_to"] = f"dns://{spoof_ip}:{orig_port} (Host: {orig_host})"

        # Respect upstream_bypass (e.g. localhost / 127.0.0.1 / intranet / map_remote to local dev server)
        if flow.response is None and self.settings.should_bypass_upstream(flow.request.pretty_host):
            flow.server_conn.via = None

    def server_connect(self, data) -> None:
        addr = getattr(data.server, "address", None)
        if not addr:
            return
        host, port = addr[0], addr[1]
        spoof_ip = self.settings.resolve_dns_spoof(str(host))
        if spoof_ip and spoof_ip != host:
            if not data.server.sni:
                data.server.sni = str(host)
            data.server.address = (spoof_ip, port)

    async def response(self, flow: http.HTTPFlow) -> None:
        action = flow.metadata.get("spider_patch")
        if action and flow.response is not None:
            delay = (action.get("delay_ms") or 0) / 1000
            if delay:
                await asyncio.sleep(delay)
            self._apply_patch(flow, action)
        elif flow.metadata.get("spider_rule") and flow.response is not None:
            if "x-spider-mock" not in flow.response.headers:
                flow.response.headers["x-spider-mock"] = flow.metadata["spider_rule"]

        if flow.response is not None and self.settings.get().get("no_caching"):
            self._apply_no_caching_resp(flow.response)

        if flow.response is not None:
            await self._apply_throttle(flow, "resp")

        # Programmable Scripting (response phase)
        if self.scripts is not None and flow.response is not None:
            ran = await self.scripts.run_http_hook("on_response", flow, self._req_match_info(flow.request))
            if ran:
                prev = list(flow.metadata.get("spider_scripts") or [])
                flow.metadata["spider_scripts"] = sorted(set(prev + ran))

        # Interactive Breakpoint (response phase)
        if self.breakpoints is not None and flow.response is not None:
            bp = self.breakpoints.find_match("response", **self._req_match_info(flow.request))
            if bp:
                await self.breakpoints.pause_and_wait(flow, bp, "response")

        await self._record_async(flow)

    async def error(self, flow: http.HTTPFlow) -> None:
        await self._record_async(flow)

    async def websocket_message(self, flow: http.HTTPFlow) -> None:
        if not flow.websocket or not flow.websocket.messages:
            return
        msg = flow.websocket.messages[-1]
        session = self._resolve_session(flow)
        req = flow.request
        path, _, query = req.path.partition("?")
        direction = "client" if msg.from_client else "server"
        text = msg.text if msg.is_text else None
        mocked_by = None

        try:
            rule = self.engine.find_ws_match(
                session=session,
                scheme="wss" if req.scheme == "https" else "ws",
                host=req.pretty_host,
                port=req.port,
                path=path,
                query=query,
                direction=direction,
                text=text,
            )
        except Exception:
            log.exception("ws rule matching failed")
            rule = None

        if rule:
            mocked_by = rule["id"]
            act = rule["action"]
            mode = act["mode"]
            if mode == "drop":
                msg.drop()
            elif mode == "replace":
                content, _ = _body_bytes(act)
                msg.content = content
            elif mode == "patch" and msg.is_text:
                try:
                    doc = json.loads(msg.text)
                    doc = apply_patch(doc, act.get("ops"), act.get("merge"))
                    msg.content = json.dumps(doc, ensure_ascii=False).encode("utf-8")
                except (ValueError, PatchError):
                    log.warning("ws patch skipped: message is not valid JSON")

        if self.scripts is not None:
            ran = await self.scripts.run_ws_hook(msg, flow, self._req_match_info(req))
            if ran and not mocked_by:
                mocked_by = ran[0]

        # Ensure parent handshake flow is recorded
        if not flow.metadata.get("spider_recorded"):
            await self._record_async(flow, is_websocket=True)
        fid = flow.metadata.get("spider_flow_id")
        if not fid:
            return
        seq = len(flow.websocket.messages)
        try:
            saved = await asyncio.to_thread(
                self.store.insert_ws_message,
                fid,
                seq,
                msg.timestamp or time.time(),
                bool(msg.from_client),
                bool(msg.is_text),
                bytes(msg.content),
                bool(msg.dropped),
                mocked_by,
            )
            self.bus.publish("ws_message", saved)
        except Exception:
            log.exception("failed to record websocket message")

    # ------------------------------------------------------------ helpers
    def _apply_req_rewrite(self, flow: http.HTTPFlow, action: dict) -> None:
        req = flow.request
        for k in action.get("del_req_headers") or []:
            req.headers.pop(k, None)
        for k, v in (action.get("req_headers") or {}).items():
            req.headers[k] = v
        for k in action.get("del_req_query") or []:
            req.query.pop(k, None)
        for k, v in (action.get("req_query") or {}).items():
            req.query[k] = v

        if any(k in action for k in ("req_body", "req_body_json", "req_body_b64")):
            content, default_ct = _body_bytes(action, prefix="req_")
            req.content = content
            if default_ct and "content-type" not in req.headers:
                req.headers["Content-Type"] = default_ct
        elif action.get("req_ops") or "req_merge" in action:
            raw = req.get_content(strict=False) or b""
            try:
                doc = json.loads(raw.decode("utf-8")) if raw.strip() else {}
                doc = apply_patch(doc, action.get("req_ops"), action.get("req_merge"))
                req.content = json.dumps(doc, ensure_ascii=False).encode("utf-8")
            except (ValueError, UnicodeDecodeError, PatchError) as e:
                flow.metadata["spider_note"] = f"mock: req rewrite patch failed: {e}"

    def _apply_map_remote(self, flow: http.HTTPFlow, action: dict) -> None:
        req = flow.request
        # Snapshot original URL before rewriting so Flow record keeps original requested URL + mapped_to
        orig_scheme = req.scheme
        orig_host = req.pretty_host
        orig_port = req.port
        orig_path = req.path
        flow.metadata["spider_orig_url"] = (orig_scheme, orig_host, orig_port, orig_path)

        parsed = urlparse(action["target"])
        new_scheme = parsed.scheme
        new_host = parsed.hostname or req.host
        new_port = parsed.port or (443 if new_scheme == "https" else 80)

        src_path, sep, query = req.path.partition("?")
        strip = action.get("strip_prefix") or ""
        if strip and src_path.startswith(strip):
            src_path = src_path[len(strip) :]
            if not src_path.startswith("/"):
                src_path = "/" + src_path
        base_path = (parsed.path or "").rstrip("/")
        new_path = (base_path + src_path) if base_path else src_path
        if not new_path.startswith("/"):
            new_path = "/" + new_path

        req.scheme = new_scheme
        req.host = new_host
        req.port = new_port
        req.path = new_path + (f"?{query}" if sep else "")
        if not action.get("preserve_host"):
            default_port = 443 if new_scheme == "https" else 80
            req.headers["Host"] = new_host if new_port == default_port else f"{new_host}:{new_port}"
        for k, v in (action.get("req_headers") or {}).items():
            req.headers[k] = v

        default_port = 443 if new_scheme == "https" else 80
        hp = new_host if new_port == default_port else f"{new_host}:{new_port}"
        flow.metadata["spider_mapped_to"] = f"{new_scheme}://{hp}{req.path}"

    async def _apply_map_local(self, flow: http.HTTPFlow, rule: dict) -> None:
        action = rule["action"]
        match_url = (rule.get("match") or {}).get("url") or ""
        target_file, err = await asyncio.to_thread(
            resolve_map_local_file,
            action,
            match_url,
            flow.request.path,
        )
        if err == "forbidden":
            flow.metadata["spider_note"] = "map_local: path traversal blocked"
            flow.response = http.Response.make(
                403,
                b"Spider Map Local: path traversal blocked",
                {"Content-Type": "text/plain; charset=utf-8", "x-spider-mock": rule["id"]},
            )
            return
        if target_file is None:
            if action.get("fallback_to_remote"):
                flow.metadata.pop("spider_rule", None)
                flow.metadata["spider_note"] = f"map_local miss -> fallback to remote ({action['path']})"
                return
            flow.metadata["spider_mapped_to"] = f"file://{action['path']} (404)"
            flow.response = http.Response.make(
                404,
                f"Spider Map Local: file not found ({action['path']})".encode(),
                {"Content-Type": "text/plain; charset=utf-8", "x-spider-mock": rule["id"]},
            )
            return

        try:
            content = await asyncio.to_thread(target_file.read_bytes)
        except OSError as exc:
            flow.response = http.Response.make(
                500,
                f"Spider Map Local: failed to read {target_file}: {exc}".encode(),
                {"Content-Type": "text/plain; charset=utf-8", "x-spider-mock": rule["id"]},
            )
            return

        headers = dict(action.get("headers") or {})
        if not any(k.lower() == "content-type" for k in headers):
            headers["Content-Type"] = _guess_content_type(target_file)
        headers["x-spider-mock"] = rule["id"]
        status = int(action.get("status") or 200)
        flow.response = http.Response.make(status, content, headers)
        flow.metadata["spider_mapped_to"] = f"file://{target_file}"

    def _apply_patch(self, flow: http.HTTPFlow, action: dict) -> None:
        resp = flow.response
        rule_id = flow.metadata.get("spider_rule")
        if action.get("ops") or "merge" in action:
            raw = resp.get_content(strict=False) or b""
            try:
                doc = json.loads(raw.decode("utf-8")) if raw.strip() else None
            except (ValueError, UnicodeDecodeError):
                flow.metadata["spider_note"] = "mock: patch skipped, response body is not JSON (use replace)"
                doc = PatchError
            if doc is not PatchError:
                try:
                    doc = apply_patch(doc, action.get("ops"), action.get("merge"))
                    resp.content = json.dumps(doc, ensure_ascii=False).encode()
                except PatchError as e:
                    flow.metadata["spider_note"] = f"mock: patch failed: {e}"
        if action.get("status"):
            resp.status_code = int(action["status"])
        for k, v in (action.get("headers") or {}).items():
            resp.headers[k] = v
        resp.headers["x-spider-mock"] = rule_id or ""

    async def _record_async(self, flow: http.HTTPFlow, is_websocket: bool = False) -> None:
        if flow.metadata.get("spider_recorded"):
            return
        flow.metadata["spider_recorded"] = True

        req = flow.request
        resp = flow.response
        orig = flow.metadata.get("spider_orig_url")
        host = orig[1] if orig else req.pretty_host
        full_path = orig[3] if orig else req.path
        path = full_path.partition("?")[0]
        ct = resp.headers.get("content-type") if resp is not None else None
        if not self.settings.should_record(host, path, ct):
            return

        try:
            rec = self._build_record(flow, is_websocket=is_websocket)
            flow.metadata["spider_flow_id"] = rec["id"]
            raw = {
                k: v
                for k, v in rec.items()
                if not k.endswith("_bytes") and k not in ("req_headers", "resp_headers")
            }
            max_flows = int(self.settings.get().get("max_flows") or 0)
            await asyncio.to_thread(self.store.insert_flow, rec, max_flows)
            self.bus.publish("flow", raw)
        except Exception:
            log.exception("failed to record flow")

    def _build_record(self, flow: http.HTTPFlow, is_websocket: bool = False) -> dict:
        req = flow.request
        resp = flow.response
        seq, fid = self.store.next_flow_id()
        orig = flow.metadata.get("spider_orig_url")
        if orig:
            scheme, host, port, raw_path = orig
        else:
            scheme, host, port, raw_path = req.scheme, req.pretty_host, req.port, req.path
        path, _, query = raw_path.partition("?")
        req_body = req.get_content(strict=False) or b""
        resp_body = (resp.get_content(strict=False) or b"") if resp is not None else b""
        ts_start = req.timestamp_start or time.time()
        ts_end = (resp.timestamp_end if resp is not None else None) or time.time()
        err = None
        if flow.error is not None:
            err = flow.error.msg
        note = flow.metadata.get("spider_note")
        if note:
            err = note if not err or "killed" in err.lower() else f"{note}; {err}"
        is_ws = is_websocket or bool(flow.websocket) or (resp is not None and resp.status_code == 101)
        ct = resp.headers.get("content-type") if resp is not None else None
        llm_meta = summarize_llm_meta(
            parse_llm_flow(
                host=host,
                path=path,
                req_body=req_body,
                resp_body=resp_body,
                resp_content_type=ct,
            )
        )
        return {
            "seq": seq,
            "id": fid,
            "ts_start": ts_start,
            "ts_end": ts_end,
            "method": req.method,
            "scheme": scheme,
            "host": host,
            "port": port,
            "path": path,
            "query": query or None,
            "http_version": req.http_version,
            "req_headers": [[k, v] for k, v in req.headers.items(multi=True)],
            "req_body_bytes": req_body,
            "req_size": len(req_body),
            "status": resp.status_code if resp is not None else None,
            "resp_headers": [[k, v] for k, v in resp.headers.items(multi=True)] if resp is not None else None,
            "resp_body_bytes": resp_body,
            "resp_size": len(resp_body),
            "content_type": ct,
            "duration_ms": max(0.0, (ts_end - ts_start) * 1000),
            "error": err,
            "mocked_by": flow.metadata.get("spider_rule"),
            "session": self._resolve_session(flow),
            "is_websocket": int(is_ws),
            "ws_count": 0,
            "mapped_to": flow.metadata.get("spider_mapped_to"),
            "llm_meta": llm_meta,
        }
