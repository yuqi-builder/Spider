"""Windows system proxy control via HKCU Internet Settings registry + WinINet refresh."""

from __future__ import annotations

import sys
from typing import Any

REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"
DEFAULT_OVERRIDE = "localhost;127.*;10.*;172.16.*;192.168.*;<local>"
INTERNET_OPTION_SETTINGS_CHANGED = 39
INTERNET_OPTION_REFRESH = 37


def _load_winreg():
    import winreg  # type: ignore[import-not-found]

    return winreg


def _notify_wininet() -> None:
    try:
        import ctypes

        wininet = ctypes.windll.wininet  # type: ignore[attr-defined]
        wininet.InternetSetOptionW(0, INTERNET_OPTION_SETTINGS_CHANGED, 0, 0)
        wininet.InternetSetOptionW(0, INTERNET_OPTION_REFRESH, 0, 0)
    except Exception:
        pass


def get_proxy_status(expected_port: int | None = None, *, _winreg=None) -> dict[str, Any]:
    if _winreg is None and sys.platform != "win32":
        return {"supported": False, "enabled": False, "services": []}
    wr = _winreg or _load_winreg()
    try:
        with wr.OpenKey(wr.HKEY_CURRENT_USER, REG_PATH, 0, wr.KEY_READ) as key:
            try:
                enabled_val, _ = wr.QueryValueEx(key, "ProxyEnable")
            except OSError:
                enabled_val = 0
            try:
                server_val, _ = wr.QueryValueEx(key, "ProxyServer")
            except OSError:
                server_val = ""
    except OSError:
        return {"supported": True, "enabled": False, "services": []}

    is_on = bool(enabled_val)
    if is_on and expected_port is not None:
        is_on = f":{expected_port}" in str(server_val)
    return {
        "supported": True,
        "enabled": is_on,
        "proxy": str(server_val) if is_on else None,
        "services": ["Windows Internet Settings"] if is_on else [],
    }


def set_proxy(
    enable: bool,
    host: str = "127.0.0.1",
    port: int = 8888,
    *,
    _winreg=None,
    _notify=None,
) -> dict[str, Any]:
    if _winreg is None and sys.platform != "win32":
        raise RuntimeError("Windows system proxy control is only supported on Windows")
    wr = _winreg or _load_winreg()
    proxy_str = f"{host}:{port}"
    with wr.OpenKey(wr.HKEY_CURRENT_USER, REG_PATH, 0, wr.KEY_SET_VALUE) as key:
        if enable:
            wr.SetValueEx(key, "ProxyEnable", 0, wr.REG_DWORD, 1)
            wr.SetValueEx(key, "ProxyServer", 0, wr.REG_SZ, proxy_str)
            wr.SetValueEx(key, "ProxyOverride", 0, wr.REG_SZ, DEFAULT_OVERRIDE)
        else:
            wr.SetValueEx(key, "ProxyEnable", 0, wr.REG_DWORD, 0)
    (_notify or _notify_wininet)()
    return {
        "enabled": enable,
        "proxy": proxy_str if enable else None,
        "services": ["Windows Internet Settings"],
    }
