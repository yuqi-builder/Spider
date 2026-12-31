"""Out-of-the-box setup helpers: LAN IP, QR code, macOS/Windows sysproxy & cert, ADB, and phone cert portal."""

from __future__ import annotations

import io
import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path
from typing import Any

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import FileResponse, HTMLResponse, Response
from starlette.routing import Route

from .. import config
from ..sysproxy import get_proxy_status, set_proxy


def detect_lan_ip() -> str:
    """Return the primary non-loopback LAN IPv4 address (no network packets sent)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        if ip and not ip.startswith("127."):
            return ip
    except OSError:
        pass
    finally:
        s.close()
    return "127.0.0.1"


def sysproxy_status(expected_port: int | None = None) -> dict[str, Any]:
    return get_proxy_status(expected_port=expected_port)


def toggle_sysproxy(enabled: bool, host: str = "127.0.0.1", port: int = config.DEFAULT_PROXY_PORT) -> dict[str, Any]:
    return set_proxy(enabled, host=host, port=port)


def install_cert(*, _platform: str | None = None, _run=subprocess.run) -> dict[str, Any]:
    """Install and trust Spider's root CA certificate on macOS (login keychain) or Windows (CurrentUser Root)."""
    src = config.ca_cert_path()
    if not src.exists():
        raise RuntimeError("CA certificate not generated yet")
    plat = _platform or sys.platform
    if plat == "darwin":
        keychain = str(Path.home() / "Library/Keychains/login.keychain-db")
        res = _run(
            ["security", "add-trusted-cert", "-r", "trustRoot", "-k", keychain, str(src)],
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode != 0:
            raise RuntimeError((res.stderr or "").strip() or "security add-trusted-cert failed")
        return {"installed": True, "platform": "darwin", "cert": str(src), "store": keychain}
    if plat == "win32":
        res = _run(
            ["certutil", "-user", "-addstore", "Root", str(src)],
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode != 0:
            raise RuntimeError((res.stderr or res.stdout or "").strip() or "certutil -addstore failed")
        return {"installed": True, "platform": "win32", "cert": str(src), "store": "CurrentUser\\Root"}
    raise RuntimeError(f"Automatic cert install is only supported on macOS and Windows (import {src} manually)")


def install_macos_cert() -> dict[str, Any]:
    return install_cert()


def adb_devices() -> list[dict[str, str]]:
    if not shutil.which("adb"):
        return []
    res = subprocess.run(["adb", "devices", "-l"], capture_output=True, text=True, check=False, timeout=5)
    if res.returncode != 0:
        return []
    devices: list[dict[str, str]] = []
    for line in res.stdout.splitlines()[1:]:
        line = line.strip()
        if not line or ("\t" not in line and " device " not in line):
            continue
        parts = line.split()
        if len(parts) < 2 or parts[1] != "device":
            continue
        serial = parts[0]
        kv = dict(p.split(":", 1) for p in parts[2:] if ":" in p)
        ver = ""
        try:
            v = subprocess.run(
                ["adb", "-s", serial, "shell", "getprop", "ro.build.version.release"],
                capture_output=True,
                text=True,
                check=False,
                timeout=3,
            )
            ver = v.stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            pass
        devices.append(
            {
                "serial": serial,
                "model": kv.get("model") or kv.get("product") or serial,
                "android_version": ver,
            }
        )
    return devices


def adb_push_cert(serial: str) -> dict[str, Any]:
    if not shutil.which("adb"):
        raise RuntimeError("adb not found in PATH")
    src = config.ca_cert_path()
    if not src.exists():
        raise RuntimeError("CA certificate not found")
    remote = "/sdcard/Download/spider-ca-cert.crt"
    res = subprocess.run(
        ["adb", "-s", serial, "push", str(src), remote], capture_output=True, text=True, check=False, timeout=10
    )
    if res.returncode != 0:
        raise RuntimeError(res.stderr.strip() or res.stdout.strip() or "adb push failed")
    return {"serial": serial, "remote_path": remote, "output": res.stdout.strip()}


def adb_reverse_proxy(serial: str, port: int, enabled: bool) -> dict[str, Any]:
    if not shutil.which("adb"):
        raise RuntimeError("adb not found in PATH")
    if enabled:
        r1 = subprocess.run(
            ["adb", "-s", serial, "reverse", f"tcp:{port}", f"tcp:{port}"],
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
        if r1.returncode != 0:
            raise RuntimeError(r1.stderr.strip() or "adb reverse failed")
        r2 = subprocess.run(
            ["adb", "-s", serial, "shell", "settings", "put", "global", "http_proxy", f"127.0.0.1:{port}"],
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
        if r2.returncode != 0:
            raise RuntimeError(r2.stderr.strip() or "setting Android http_proxy failed")
    else:
        subprocess.run(
            ["adb", "-s", serial, "reverse", "--remove", f"tcp:{port}"],
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
        subprocess.run(
            ["adb", "-s", serial, "shell", "settings", "put", "global", "http_proxy", ":0"],
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
    return {"serial": serial, "enabled": enabled, "proxy": f"127.0.0.1:{port}" if enabled else None}


def stat_local_path(raw_path: str) -> dict[str, Any]:
    """Inspect whether a local filesystem path exists as a file or directory."""
    s = (raw_path or "").strip()
    if not s:
        return {"exists": False, "is_file": False, "is_dir": False, "size": None, "path": ""}
    p = Path(s).expanduser()
    try:
        exists = p.exists()
        is_file = p.is_file() if exists else False
        is_dir = p.is_dir() if exists else False
        size = p.stat().st_size if is_file else None
        resolved = str(p.resolve()) if exists else str(p)
        return {"exists": exists, "is_file": is_file, "is_dir": is_dir, "size": size, "path": resolved}
    except OSError:
        return {"exists": False, "is_file": False, "is_dir": False, "size": None, "path": str(p)}


def _resolve_initial_dir(initial_path: str | None) -> str:
    if not initial_path:
        return ""
    try:
        p = Path(initial_path).expanduser()
        if p.is_dir():
            return str(p.resolve())
        if p.parent.is_dir():
            return str(p.parent.resolve())
    except OSError:
        pass
    return ""


def pick_local_path(
    kind: str = "file",
    *,
    initial_path: str | None = None,
    prompt: str | None = None,
    _platform: str | None = None,
    _run=subprocess.run,
) -> dict[str, Any]:
    """Open the OS native file or folder picker and return the selected absolute path."""
    if kind not in ("file", "dir"):
        raise ValueError("kind must be 'file' or 'dir'")
    plat = _platform or sys.platform
    init_dir = _resolve_initial_dir(initial_path)
    title = prompt or ("Select Folder for Map Local" if kind == "dir" else "Select File for Map Local")

    if plat == "darwin":
        verb = "choose folder" if kind == "dir" else "choose file"
        script = (
            "on run argv\n"
            "  set promptText to item 1 of argv\n"
            "  set defaultDir to item 2 of argv\n"
            "  activate\n"
            '  if defaultDir is not "" then\n'
            f"    return POSIX path of ({verb} with prompt promptText default location (POSIX file defaultDir))\n"
            "  else\n"
            f"    return POSIX path of ({verb} with prompt promptText)\n"
            "  end if\n"
            "end run"
        )
        res = _run(
            ["osascript", "-e", script, title, init_dir],
            capture_output=True,
            text=True,
            check=False,
            timeout=300,
        )
        if res.returncode != 0:
            err_txt = (res.stderr or "").strip()
            if "-128" in err_txt or "cancel" in err_txt.lower():
                return {"canceled": True, "path": None}
            raise RuntimeError(err_txt or "macOS file picker failed")
        picked = (res.stdout or "").strip()
        if len(picked) > 1:
            picked = picked.rstrip("/")
        if not picked:
            return {"canceled": True, "path": None}
        info = stat_local_path(picked)
        return {"canceled": False, **info}

    if plat == "win32":
        env = dict(os.environ)
        env["SPIDER_PICK_TITLE"] = title
        env["SPIDER_PICK_DIR"] = init_dir
        if kind == "dir":
            ps = (
                "Add-Type -AssemblyName System.Windows.Forms; "
                "$d = New-Object System.Windows.Forms.FolderBrowserDialog; "
                "$d.Description = $env:SPIDER_PICK_TITLE; "
                "if ($env:SPIDER_PICK_DIR) { $d.SelectedPath = $env:SPIDER_PICK_DIR }; "
                "if ($d.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) { [Console]::Out.Write($d.SelectedPath) }"
            )
        else:
            ps = (
                "Add-Type -AssemblyName System.Windows.Forms; "
                "$d = New-Object System.Windows.Forms.OpenFileDialog; "
                "$d.Title = $env:SPIDER_PICK_TITLE; "
                "if ($env:SPIDER_PICK_DIR) { $d.InitialDirectory = $env:SPIDER_PICK_DIR }; "
                "if ($d.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) { [Console]::Out.Write($d.FileName) }"
            )
        res = _run(
            ["powershell", "-NoProfile", "-STA", "-Command", ps],
            capture_output=True,
            text=True,
            check=False,
            env=env,
            timeout=300,
        )
        if res.returncode != 0:
            raise RuntimeError((res.stderr or "").strip() or "Windows file picker failed")
        picked = (res.stdout or "").strip()
        if not picked:
            return {"canceled": True, "path": None}
        info = stat_local_path(picked)
        return {"canceled": False, **info}

    # Linux fallback (zenity / kdialog)
    if shutil.which("zenity"):
        cmd = ["zenity", "--file-selection", f"--title={title}"]
        if kind == "dir":
            cmd.append("--directory")
        if init_dir:
            cmd.append(f"--filename={init_dir.rstrip('/')}/")
        res = _run(cmd, capture_output=True, text=True, check=False, timeout=300)
        if res.returncode != 0:
            return {"canceled": True, "path": None}
        picked = (res.stdout or "").strip()
        if not picked:
            return {"canceled": True, "path": None}
        info = stat_local_path(picked)
        return {"canceled": False, **info}

    raise RuntimeError(f"Native file picker is not supported on platform {plat!r}")


_COMMON_LOCAL_PROXIES: tuple[tuple[int, str], ...] = (
    (7890, "Clash / Mihomo (port 7890)"),
    (7897, "Clash Verge (port 7897)"),
    (6152, "Surge (port 6152)"),
    (1087, "V2RayU / ShadowsocksX (port 1087)"),
    (10809, "v2rayN (port 10809)"),
    (8118, "Privoxy (port 8118)"),
    (12334, "Hiddify (port 12334)"),
    (20171, "v2rayA (port 20171)"),
)


def _port_open_local(port: int, timeout: float = 0.06) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout):
            return True
    except OSError:
        return False


def _detect_os_sysproxy_url(spider_port: int, *, _platform: str | None = None) -> str | None:
    plat = _platform or sys.platform
    if plat == "darwin" and shutil.which("networksetup"):
        try:
            out = subprocess.run(
                ["networksetup", "-listallnetworkservices"],
                capture_output=True,
                text=True,
                check=False,
                timeout=3,
            )
            for line in out.stdout.splitlines()[1:]:
                svc = line.strip()
                if not svc or svc.startswith("*"):
                    continue
                res = subprocess.run(
                    ["networksetup", "-getwebproxy", svc],
                    capture_output=True,
                    text=True,
                    check=False,
                    timeout=2,
                )
                kv: dict[str, str] = {}
                for row in res.stdout.splitlines():
                    if ":" in row:
                        k, v = row.split(":", 1)
                        kv[k.strip().lower()] = v.strip()
                if kv.get("enabled", "").lower() == "yes" and kv.get("server") and kv.get("port"):
                    try:
                        p = int(kv["port"])
                    except ValueError:
                        continue
                    if p != spider_port and p > 0:
                        return f"http://{kv['server']}:{p}"
        except (OSError, subprocess.TimeoutExpired):
            pass
    elif plat == "win32":
        st = get_proxy_status(expected_port=None)
        if st.get("enabled") and st.get("proxy"):
            raw = str(st["proxy"]).strip()
            if f":{spider_port}" not in raw:
                return raw if "://" in raw else f"http://{raw}"
    return None


def detect_existing_upstream(
    spider_port: int = config.DEFAULT_PROXY_PORT,
    *,
    _env: dict[str, str] | None = None,
    _port_probe=None,
    _os_proxy: str | None = None,
) -> dict[str, Any]:
    """Detect existing local/corporate upstream proxies (OS sysproxy, env vars, common local proxy ports)."""
    from .settings import parse_upstream_proxy, validate_upstream_not_self

    env = _env if _env is not None else os.environ
    probe = _port_probe or _port_open_local
    candidates: list[dict[str, str]] = []
    seen: set[str] = set()

    def _add(raw_url: str | None, source: str) -> None:
        if not raw_url:
            return
        try:
            clean, _ = parse_upstream_proxy(raw_url)
            if not clean:
                return
            validate_upstream_not_self(clean, spider_port)
        except ValueError:
            return
        if clean not in seen:
            seen.add(clean)
            candidates.append({"url": clean, "source": source})

    os_url = _os_proxy if _os_proxy is not None else _detect_os_sysproxy_url(spider_port)
    if os_url:
        _add(os_url, "Current OS System Proxy")

    for k in ("HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy"):
        v = env.get(k)
        if v:
            _add(v, f"Env {k}")

    for port, label in _COMMON_LOCAL_PROXIES:
        if port == spider_port:
            continue
        if probe(port):
            _add(f"http://127.0.0.1:{port}", label)

    return {
        "recommended": candidates[0]["url"] if candidates else None,
        "candidates": candidates,
    }


def make_qr_svg(data: str) -> str:
    import segno

    qr = segno.make(data)
    buf = io.BytesIO()
    qr.save(buf, kind="svg", scale=5, border=2, dark="#0f1117", light="#ffffff", xmldecl=False)
    return buf.getvalue().decode("utf-8")


# ---------------------------------------------------------------- iOS Simulator & Exec Env
def ios_simulators() -> list[dict[str, str]]:
    """List booted iOS Simulators on macOS via xcrun simctl."""
    if sys.platform != "darwin" or not shutil.which("xcrun"):
        return []
    try:
        res = subprocess.run(
            ["xcrun", "simctl", "list", "devices", "booted", "--json"],
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
        if res.returncode != 0:
            return []
        import json

        data = json.loads(res.stdout or "{}")
        out: list[dict[str, str]] = []
        for runtime, devs in (data.get("devices") or {}).items():
            rt_name = runtime.rsplit(".", 1)[-1].replace("-", " ")
            for d in devs or []:
                if d.get("state") == "Booted":
                    out.append(
                        {
                            "udid": str(d.get("udid") or ""),
                            "name": str(d.get("name") or "iOS Simulator"),
                            "runtime": rt_name,
                        }
                    )
        return out
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return []


def ios_sim_install_cert(udid: str = "booted") -> dict[str, Any]:
    """Install Spider root CA certificate into a booted iOS Simulator."""
    if sys.platform != "darwin" or not shutil.which("xcrun"):
        raise RuntimeError("xcrun simctl is only available on macOS with Xcode Command Line Tools")
    src = config.ca_cert_path()
    if not src.exists():
        raise RuntimeError("CA certificate not generated yet (start Spider first)")
    target = (udid or "booted").strip()
    res = subprocess.run(
        ["xcrun", "simctl", "keychain", target, "add-root-cert", str(src)],
        capture_output=True,
        text=True,
        check=False,
        timeout=15,
    )
    if res.returncode != 0:
        raise RuntimeError((res.stderr or res.stdout or "").strip() or "xcrun simctl add-root-cert failed")
    return {"installed": True, "udid": target, "cert": str(src)}


def build_exec_env(
    proxy_port: int = config.DEFAULT_PROXY_PORT,
    proxy_host: str = "127.0.0.1",
    *,
    session: str | None = None,
) -> dict[str, str]:
    """Build environment variables for Node.js, Python, Go, Ruby, Rust, and cURL traffic capture."""
    host = "127.0.0.1" if proxy_host in ("0.0.0.0", "::", "") else proxy_host
    auth = f"{session}:@" if session else ""
    proxy_url = f"http://{auth}{host}:{proxy_port}"
    cert = str(config.ca_cert_path())
    return {
        "HTTP_PROXY": proxy_url,
        "HTTPS_PROXY": proxy_url,
        "ALL_PROXY": proxy_url,
        "http_proxy": proxy_url,
        "https_proxy": proxy_url,
        "SSL_CERT_FILE": cert,
        "REQUESTS_CA_BUNDLE": cert,
        "CURL_CA_BUNDLE": cert,
        "NODE_EXTRA_CA_CERTS": cert,
        "NODE_USE_ENV_PROXY": "1",
        "GLOBAL_AGENT_HTTP_PROXY": proxy_url,
    }


# ---------------------------------------------------------------- read-only phone cert portal
def create_cert_portal_app(proxy_port: int) -> Starlette:
    """Minimal read-only LAN server exclusively for mobile CA certificate download."""

    async def landing(request: Request):
        ip = detect_lan_ip()
        html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Spider CA Certificate</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, sans-serif; background: #0f1117; color: #e6e9f2;
           margin: 0; padding: 24px 16px; line-height: 1.6; }}
    .card {{ max-width: 440px; margin: 0 auto; background: #171a23; border: 1px solid #2a3040;
            border-radius: 14px; padding: 22px; }}
    h1 {{ font-size: 20px; margin: 0 0 8px; }}
    .addr {{ font-family: ui-monospace, monospace; background: #0f1117; padding: 10px 12px;
             border-radius: 8px; border: 1px solid #2a3040; margin: 12px 0; font-size: 15px; }}
    .btn {{ display: block; text-align: center; background: #6366f1; color: #fff; text-decoration: none;
            padding: 13px; border-radius: 10px; font-weight: 600; margin: 16px 0; font-size: 15px; }}
    .steps {{ font-size: 13px; color: #9aa4bc; padding-left: 18px; }}
    .steps li {{ margin-bottom: 6px; }}
    code {{ color: #e6e9f2; }}
  </style>
</head>
<body>
  <div class="card">
    <h1>🕷️ Spider 手机代理配置</h1>
    <div class="addr">代理地址：<strong>{ip}:{proxy_port}</strong></div>
    <a class="btn" href="/spider-ca-cert.crt">下载 CA 根证书 (.crt)</a>
    <ol class="steps">
      <li><strong>iOS</strong>：下载后在「设置 → 通用 → VPN与设备管理」安装描述文件，再到「关于本机 → 证书信任设置」开启完全信任。</li>
      <li><strong>Android</strong>：在「设置 → 安全 → 加密与凭据 → 安装证书 → CA 证书」选择刚下载的 <code>spider-ca-cert.crt</code>。</li>
      <li><strong>Wi-Fi 代理</strong>：在当前 Wi-Fi 详情将代理设为「手动」，主机填 <code>{ip}</code>，端口填 <code>{proxy_port}</code>。</li>
    </ol>
  </div>
</body>
</html>"""
        return HTMLResponse(html)

    async def download_cert(request: Request):
        p = config.ca_cert_path()
        if not p.exists():
            return Response("CA certificate not generated yet", status_code=404)
        return FileResponse(p, media_type="application/x-x509-ca-cert", filename="spider-ca-cert.crt")

    return Starlette(
        routes=[
            Route("/", landing),
            Route("/spider-ca-cert.crt", download_cert),
            Route("/cert", download_cert),
        ]
    )
