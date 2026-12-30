"""Runtime settings persistence: SSL pass-through, recording filters, capacity, redaction, sessions."""

from __future__ import annotations

import json
import re
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .. import config
from .rules import glob_match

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
        "lan_enabled": None,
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
    }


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
            return {
                k: (list(v) if isinstance(v, list) else v)
                for k, v in self._data.items()
            }

    def update(self, patch: dict[str, Any]) -> dict[str, Any]:
        return self._apply_patch(patch, save=True, notify=True)

    def _apply_patch(self, patch: dict[str, Any], *, save: bool, notify: bool) -> dict[str, Any]:
        with self.lock:
            nxt = self.get()
            if "recording" in patch:
                nxt["recording"] = bool(patch["recording"])
            if "lan_enabled" in patch:
                nxt["lan_enabled"] = None if patch["lan_enabled"] is None else bool(patch["lan_enabled"])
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
            self._data = nxt
            if save:
                self._save()
            snap = self.get()
        if notify and self.on_change:
            self.on_change(snap)
        return snap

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
