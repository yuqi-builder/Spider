"""Runtime settings persistence: SSL pass-through, recording filters, capacity, redaction, sessions."""

from __future__ import annotations

import json
import re
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from .. import config
from .rules import glob_match

DEFAULT_UPSTREAM_BYPASS = ["localhost", "127.0.0.1", "::1", "*.local"]

THROTTLE_PRESETS: dict[str, dict[str, Any]] = {
    "none": {"latency_ms": 0, "download_kbps": 0, "upload_kbps": 0, "packet_loss_pct": 0.0},
    "4g": {"latency_ms": 50, "download_kbps": 4000, "upload_kbps": 1500, "packet_loss_pct": 0.0},
    "3g": {"latency_ms": 150, "download_kbps": 750, "upload_kbps": 250, "packet_loss_pct": 0.0},
    "slow_3g": {"latency_ms": 400, "download_kbps": 400, "upload_kbps": 150, "packet_loss_pct": 1.0},
    "poor_wifi": {"latency_ms": 250, "download_kbps": 1000, "upload_kbps": 500, "packet_loss_pct": 5.0},
    "edge": {"latency_ms": 600, "download_kbps": 240, "upload_kbps": 120, "packet_loss_pct": 2.0},
}

DEFAULT_THROTTLE: dict[str, Any] = {
    "enabled": False,
    "profile": "3g",
    "latency_ms": 150,
    "download_kbps": 750,
    "upload_kbps": 250,
    "packet_loss_pct": 0.0,
    "hosts": [],
}

DEFAULT_ACCESS_CONTROL: dict[str, Any] = {
    "mode": "allow_all",  # allow_all | allow_list | block_list
    "ips": [],
}

STATIC_EXTENSIONS = (
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".svg",
    ".ico",
    ".bmp",
    ".woff",
    ".woff2",
    ".ttf",
    ".eot",
    ".otf",
    ".css",
    ".map",
    ".mp4",
    ".webm",
    ".mp3",
    ".wav",
)


def default_settings() -> dict[str, Any]:
    return {
        "recording": True,
        "no_caching": False,
        "lan_enabled": None,
        "upstream_proxy": "",
        "upstream_auth": "",
        "upstream_bypass": list(DEFAULT_UPSTREAM_BYPASS),
        "ssl_passthrough": [],
        "include_hosts": [],
        "exclude_hosts": [],
        "exclude_paths": [],
        "exclude_static": False,
        "max_flows": config.DEFAULT_MAX_FLOWS,
        "redact": False,
        "redact_headers": list(config.DEFAULT_REDACT_HEADERS),
        "redact_fields": list(config.DEFAULT_REDACT_FIELDS),
        "active_session": config.DEFAULT_SESSION,
        # P1 multi-mode & network governance
        "local_capture": False,
        "local_capture_apps": [],
        "socks_port": 0,
        "reverse_proxies": [],
        "dns_spoofing": [],
        "access_control": dict(DEFAULT_ACCESS_CONTROL),
        "throttle": dict(DEFAULT_THROTTLE),
        "client_certs": "",
        "tls_keylog_path": "",
    }


def parse_upstream_proxy(raw_url: str | None, raw_auth: str | None = None) -> tuple[str, str]:
    """Validate and normalize an upstream proxy URL and optional 'user:pass' auth.

    Returns ``(clean_url, auth)`` where ``clean_url`` has credentials stripped and
    is ``""`` when upstream proxying is disabled.
    """
    s = str(raw_url or "").strip()
    auth = str(raw_auth or "").strip()
    if not s:
        if auth and ":" not in auth:
            raise ValueError("upstream_auth must be in 'username:password' format")
        return "", auth

    if "://" not in s:
        s = "http://" + s
    parsed = urlparse(s)
    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https"):
        raise ValueError(
            f"upstream_proxy only supports http:// or https:// (got {scheme!r}; "
            "use your proxy tool's HTTP/mixed port, e.g. http://127.0.0.1:7890)"
        )
    host = parsed.hostname
    if not host:
        raise ValueError(f"invalid upstream_proxy URL: {raw_url!r}")
    port = parsed.port or (443 if scheme == "https" else 80)
    if not 1 <= port <= 65535:
        raise ValueError(f"invalid upstream_proxy port: {port}")

    if not auth and parsed.username is not None:
        u = unquote(parsed.username)
        p = unquote(parsed.password or "")
        auth = f"{u}:{p}"
    if auth and ":" not in auth:
        raise ValueError("upstream_auth must be in 'username:password' format")

    host_fmt = f"[{host}]" if ":" in host else host
    return f"{scheme}://{host_fmt}:{port}", auth


def validate_upstream_not_self(upstream_url: str, proxy_port: int, extra_hosts: tuple[str, ...] = ()) -> None:
    """Reject an upstream proxy pointing back at Spider's own listen port to prevent infinite loops."""
    if not upstream_url:
        return
    parsed = urlparse(upstream_url)
    host = (parsed.hostname or "").lower()
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    self_hosts = {"127.0.0.1", "localhost", "::1", "0.0.0.0", *(h.lower() for h in extra_hosts if h)}
    if port == proxy_port and host in self_hosts:
        raise ValueError(
            f"upstream_proxy cannot point to Spider's own proxy port ({host}:{port}) — that would create a proxy loop"
        )


def _norm_str_list(val: Any) -> list[str]:
    if val is None:
        return []
    if isinstance(val, str):
        parts = [p.strip() for p in re.split(r"[,\n]+", val) if p.strip()]
        return parts
    if isinstance(val, list):
        return [str(x).strip() for x in val if str(x).strip()]
    raise ValueError("expected list of strings")


def host_pattern_to_mitm_regex(pattern: str) -> str:
    """Convert a user-friendly host glob or 're:<regex>' into mitmproxy ignore_hosts regex."""
    p = pattern.strip()
    if p.startswith("re:"):
        rx = p[3:].strip()
        re.compile(rx)  # validate
        return rx
    # Strip scheme if user wrote https://foo.com
    if "://" in p:
        p = p.split("://", 1)[1].split("/", 1)[0]
    escaped = ".*".join(re.escape(part) for part in p.split("*"))
    if ":" in p:
        return f"^{escaped}$"
    # Match either bare host or host:port (mitmproxy passes host:port for CONNECT)
    return f"^{escaped}(:\\d+)?$"


class SettingsManager:
    def __init__(
        self,
        path: Path | None = None,
        on_change: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self.path = path or config.settings_path()
        self.on_change = on_change
        self.lock = threading.RLock()
        self._data: dict[str, Any] = default_settings()
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            loaded = json.loads(self.path.read_text())
            if isinstance(loaded, dict):
                self._apply_patch(loaded, save=False, notify=False)
        except (OSError, ValueError):
            pass

    def _save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self._data, ensure_ascii=False, indent=2))
        except OSError:
            pass

    def get(self) -> dict[str, Any]:
        with self.lock:
            out: dict[str, Any] = {}
            for k, v in self._data.items():
                if isinstance(v, list):
                    out[k] = [dict(x) if isinstance(x, dict) else x for x in v]
                elif isinstance(v, dict):
                    out[k] = {dk: (list(dv) if isinstance(dv, list) else dv) for dk, dv in v.items()}
                else:
                    out[k] = v
            return out

    def update(self, patch: dict[str, Any]) -> dict[str, Any]:
        return self._apply_patch(patch, save=True, notify=True)

    def _apply_patch(self, patch: dict[str, Any], *, save: bool, notify: bool) -> dict[str, Any]:
        with self.lock:
            nxt = self.get()
            if "recording" in patch:
                nxt["recording"] = bool(patch["recording"])
            if "no_caching" in patch:
                nxt["no_caching"] = bool(patch["no_caching"])
            if "lan_enabled" in patch:
                nxt["lan_enabled"] = None if patch["lan_enabled"] is None else bool(patch["lan_enabled"])
            if "upstream_proxy" in patch or "upstream_auth" in patch:
                raw_u = patch["upstream_proxy"] if "upstream_proxy" in patch else nxt.get("upstream_proxy", "")
                raw_a = patch["upstream_auth"] if "upstream_auth" in patch else nxt.get("upstream_auth", "")
                clean_u, clean_a = parse_upstream_proxy(raw_u, raw_a)
                nxt["upstream_proxy"] = clean_u
                nxt["upstream_auth"] = clean_a if clean_u else (clean_a if "upstream_auth" in patch else "")
            if "upstream_bypass" in patch:
                nxt["upstream_bypass"] = _norm_str_list(patch["upstream_bypass"])
            if "ssl_passthrough" in patch:
                items = _norm_str_list(patch["ssl_passthrough"])
                # Validate regexes eagerly
                for it in items:
                    host_pattern_to_mitm_regex(it)
                nxt["ssl_passthrough"] = items
            if "include_hosts" in patch:
                nxt["include_hosts"] = _norm_str_list(patch["include_hosts"])
            if "exclude_hosts" in patch:
                nxt["exclude_hosts"] = _norm_str_list(patch["exclude_hosts"])
            if "exclude_paths" in patch:
                nxt["exclude_paths"] = _norm_str_list(patch["exclude_paths"])
            if "exclude_static" in patch:
                nxt["exclude_static"] = bool(patch["exclude_static"])
            if "max_flows" in patch:
                val = int(patch["max_flows"])
                if val < 0:
                    raise ValueError("max_flows must be >= 0")
                nxt["max_flows"] = val
            if "redact" in patch:
                nxt["redact"] = bool(patch["redact"])
            if "redact_headers" in patch:
                nxt["redact_headers"] = [h.lower() for h in _norm_str_list(patch["redact_headers"])]
            if "redact_fields" in patch:
                nxt["redact_fields"] = [f.lower() for f in _norm_str_list(patch["redact_fields"])]
            if "active_session" in patch:
                sess = str(patch["active_session"] or "").strip() or config.DEFAULT_SESSION
                nxt["active_session"] = sess
            if "local_capture" in patch:
                nxt["local_capture"] = bool(patch["local_capture"])
            if "local_capture_apps" in patch:
                nxt["local_capture_apps"] = _norm_str_list(patch["local_capture_apps"])
            if "socks_port" in patch:
                sp = int(patch["socks_port"] or 0)
                if sp != 0 and not 1 <= sp <= 65535:
                    raise ValueError("socks_port must be 0 (disabled) or 1..65535")
                nxt["socks_port"] = sp
            if "reverse_proxies" in patch:
                rps = patch["reverse_proxies"]
                if not isinstance(rps, list):
                    raise ValueError("reverse_proxies must be a list")
                cleaned_rp: list[dict[str, Any]] = []
                for item in rps:
                    if not isinstance(item, dict):
                        continue
                    lp = int(item.get("listen_port") or 0)
                    target = str(item.get("target") or "").strip()
                    lh = str(item.get("listen_host") or "127.0.0.1").strip() or "127.0.0.1"
                    if not 1 <= lp <= 65535:
                        raise ValueError(f"invalid reverse proxy listen_port: {lp}")
                    parsed_t = urlparse(target)
                    if parsed_t.scheme not in ("http", "https") or not parsed_t.hostname:
                        raise ValueError(f"invalid reverse proxy target: {target!r}")
                    cleaned_rp.append(
                        {
                            "listen_host": lh,
                            "listen_port": lp,
                            "target": target,
                            "enabled": bool(item.get("enabled", True)),
                        }
                    )
                nxt["reverse_proxies"] = cleaned_rp
            if "dns_spoofing" in patch:
                dns_list = patch["dns_spoofing"]
                if not isinstance(dns_list, list):
                    raise ValueError("dns_spoofing must be a list")
                cleaned_dns: list[dict[str, Any]] = []
                for item in dns_list:
                    if not isinstance(item, dict):
                        continue
                    dom = str(item.get("domain") or "").strip().lower()
                    ip = str(item.get("ip") or "").strip()
                    if not dom or not ip:
                        raise ValueError("dns_spoofing entries require both 'domain' and 'ip'")
                    cleaned_dns.append({"domain": dom, "ip": ip, "enabled": bool(item.get("enabled", True))})
                nxt["dns_spoofing"] = cleaned_dns
            if "access_control" in patch:
                ac = patch["access_control"]
                if not isinstance(ac, dict):
                    raise ValueError("access_control must be an object")
                cur_ac = dict(nxt.get("access_control") or DEFAULT_ACCESS_CONTROL)
                mode = str(ac.get("mode", cur_ac.get("mode", "allow_all"))).lower()
                if mode not in ("allow_all", "allow_list", "block_list"):
                    raise ValueError("access_control.mode must be allow_all, allow_list, or block_list")
                ips = _norm_str_list(ac["ips"]) if "ips" in ac else list(cur_ac.get("ips") or [])
                nxt["access_control"] = {"mode": mode, "ips": ips}
            if "throttle" in patch:
                th = patch["throttle"]
                if not isinstance(th, dict):
                    raise ValueError("throttle must be an object")
                cur_th = dict(nxt.get("throttle") or DEFAULT_THROTTLE)
                if "profile" in th and th["profile"] in THROTTLE_PRESETS:
                    cur_th["profile"] = th["profile"]
                    cur_th.update(THROTTLE_PRESETS[th["profile"]])
                elif "profile" in th:
                    cur_th["profile"] = str(th["profile"])
                if "enabled" in th:
                    cur_th["enabled"] = bool(th["enabled"])
                if "latency_ms" in th:
                    cur_th["latency_ms"] = max(0, int(th["latency_ms"] or 0))
                if "download_kbps" in th:
                    cur_th["download_kbps"] = max(0, int(th["download_kbps"] or 0))
                if "upload_kbps" in th:
                    cur_th["upload_kbps"] = max(0, int(th["upload_kbps"] or 0))
                if "packet_loss_pct" in th:
                    cur_th["packet_loss_pct"] = max(0.0, min(100.0, float(th["packet_loss_pct"] or 0.0)))
                if "hosts" in th:
                    cur_th["hosts"] = _norm_str_list(th["hosts"])
                nxt["throttle"] = cur_th
            if "client_certs" in patch:
                nxt["client_certs"] = str(patch["client_certs"] or "").strip()
            if "tls_keylog_path" in patch:
                nxt["tls_keylog_path"] = str(patch["tls_keylog_path"] or "").strip()
            self._data = nxt
            if save:
                self._save()
            snap = self.get()
        if notify and self.on_change:
            self.on_change(snap)
        return snap

    def effective_upstream(self) -> tuple[str, str | None]:
        with self.lock:
            u = str(self._data.get("upstream_proxy") or "").strip()
            a = str(self._data.get("upstream_auth") or "").strip()
        return u, (a or None)

    def should_bypass_upstream(self, host: str) -> bool:
        with self.lock:
            if not self._data.get("upstream_proxy"):
                return False
            patterns = list(self._data.get("upstream_bypass") or [])
        h = (host or "").strip().lower().strip("[]")
        if not h:
            return False
        return any(glob_match(pat.lower(), h) for pat in patterns)

    def mitm_ignore_hosts(self) -> list[str]:
        with self.lock:
            patterns = list(self._data.get("ssl_passthrough") or [])
        out: list[str] = []
        for p in patterns:
            try:
                out.append(host_pattern_to_mitm_regex(p))
            except re.error:
                continue
        return out

    def resolve_dns_spoof(self, host: str) -> str | None:
        with self.lock:
            entries = list(self._data.get("dns_spoofing") or [])
        h = (host or "").strip().lower()
        if not h:
            return None
        for entry in entries:
            if not entry.get("enabled", True):
                continue
            dom = str(entry.get("domain") or "").lower()
            if dom and glob_match(dom, h):
                return str(entry["ip"])
        return None

    def is_client_allowed(self, ip: str | None) -> bool:
        with self.lock:
            ac = dict(self._data.get("access_control") or DEFAULT_ACCESS_CONTROL)
        mode = ac.get("mode") or "allow_all"
        if mode == "allow_all":
            return True
        addr = (ip or "").strip()
        if addr.startswith("::ffff:"):
            addr = addr[7:]
        # Always permit localhost control traffic
        if addr in ("127.0.0.1", "::1", "localhost", ""):
            return True
        ips = [str(x).strip() for x in (ac.get("ips") or []) if str(x).strip()]
        matched = any(glob_match(pat, addr) for pat in ips)
        return matched if mode == "allow_list" else not matched

    def throttle_for_host(self, host: str) -> dict[str, Any] | None:
        with self.lock:
            th = dict(self._data.get("throttle") or DEFAULT_THROTTLE)
        if not th.get("enabled"):
            return None
        hosts = list(th.get("hosts") or [])
        h = (host or "").strip().lower()
        if hosts and not any(glob_match(pat.lower(), h) for pat in hosts):
            return None
        return th

    def should_record(self, host: str, path: str, content_type: str | None = None) -> bool:
        with self.lock:
            s = self._data
            if not s["recording"]:
                return False
            inc = s["include_hosts"]
            exc_h = s["exclude_hosts"]
            exc_p = s["exclude_paths"]
            exc_static = s["exclude_static"]

        h = (host or "").lower()
        p = path or "/"

        if inc and not any(glob_match(pat, h) or pat.lower() in h for pat in inc):
            return False
        if exc_h and any(glob_match(pat, h) or pat.lower() in h for pat in exc_h):
            return False
        if exc_p and any(glob_match(pat, p) or pat.lower() in p.lower() for pat in exc_p):
            return False
        if exc_static:
            lp = p.lower()
            if lp.endswith(STATIC_EXTENSIONS):
                return False
            ct = (content_type or "").lower()
            if ct.startswith(("image/", "font/", "audio/", "video/")) or "text/css" in ct:
                return False
        return True
