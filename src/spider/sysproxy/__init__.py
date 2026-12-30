"""Cross-platform system proxy helpers (macOS + Windows)."""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from typing import Any

from . import macos, windows


def get_proxy_status(expected_port: int | None = None) -> dict[str, Any]:
    if sys.platform == "darwin":
        if not shutil.which("networksetup"):
            return {"supported": False, "enabled": False, "services": []}
        enabled_services: list[str] = []
        for svc in macos._services():
            try:
                out = subprocess.run(
                    ["networksetup", "-getwebproxy", svc], capture_output=True, text=True, check=False
                ).stdout
            except OSError:
                continue
            if "Enabled: Yes" not in out:
                continue
            if expected_port is not None:
                m = re.search(r"Port:\s*(\d+)", out)
                if m and int(m.group(1)) == expected_port:
                    enabled_services.append(svc)
            else:
                enabled_services.append(svc)
        return {"supported": True, "enabled": bool(enabled_services), "services": enabled_services}
    if sys.platform == "win32":
        return windows.get_proxy_status(expected_port=expected_port)
    return {"supported": False, "enabled": False, "services": []}


def set_proxy(enable: bool, host: str = "127.0.0.1", port: int = 8888) -> dict[str, Any]:
    if sys.platform == "darwin":
        return macos.set_proxy(enable, host=host, port=port)
    if sys.platform == "win32":
        return windows.set_proxy(enable, host=host, port=port)
    raise RuntimeError(f"system proxy control is not supported on platform {sys.platform!r}")
