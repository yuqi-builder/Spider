"""End-to-end tests for Spider v1.2 features: Breakpoints, Python Scripts, Compose, No-Cache, DNS Spoof, Throttle, Codegen, OpenAPI & Modern UI."""

from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import httpx
import pytest

from spider.mcp import server as mcp_srv


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class _TestUpstreamHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):  # noqa: A002
        pass

    def _reply(self, obj, status=200, extra_headers=None):
        body = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("ETag", '"v1-etag"')
        self.send_header("Set-Cookie", "session_id=abc123; Path=/; HttpOnly; SameSite=Lax")
        for k, v in (extra_headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802
        self._reply(
            {
                "method": "GET",
                "path": self.path,
                "host": self.headers.get("Host"),
                "headers": {k.lower(): v for k, v in self.headers.items()},
                "value": "original",
            }
        )

    def do_POST(self):  # noqa: N802
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n).decode("utf-8", errors="replace") if n else ""
        try:
            parsed = json.loads(raw) if raw else None
        except ValueError:
            parsed = raw
        self._reply(
            {
                "method": "POST",
                "path": self.path,
                "host": self.headers.get("Host"),
                "headers": {k.lower(): v for k, v in self.headers.items()},
                "body": parsed,
            }
        )


@pytest.fixture(scope="module")
def v12_env(tmp_path_factory):
    home = tmp_path_factory.mktemp("spider_v12_home")
    up_port = _free_port()
    proxy_port = _free_port()
    api_port = _free_port()

    up_srv = HTTPServer(("127.0.0.1", up_port), _TestUpstreamHandler)
    up_t = threading.Thread(target=up_srv.serve_forever, daemon=True)
    up_t.start()

    env = dict(os.environ)
    env["SPIDER_HOME"] = str(home)
    env["SPIDER_API_URL"] = f"http://127.0.0.1:{api_port}"

    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "spider.daemon.main",
            "--port",
            str(proxy_port),
            "--api-port",
            str(api_port),
            "--cert-port",
            "0",
        ],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    api_url = f"http://127.0.0.1:{api_port}"
    deadline = time.monotonic() + 10
    token = None
    while time.monotonic() < deadline:
        tp = home / "token"
        if tp.exists():
            token = tp.read_text().strip()
            try:
                r = httpx.get(f"{api_url}/api/v1/status", headers={"Authorization": f"Bearer {token}"}, timeout=1.0)
                if r.status_code == 200:
                    break
            except httpx.HTTPError:
                pass
        time.sleep(0.15)
    assert token, "Spider daemon failed to start"

    old_home = os.environ.get("SPIDER_HOME")
    old_api = os.environ.get("SPIDER_API_URL")
    os.environ["SPIDER_HOME"] = str(home)
    os.environ["SPIDER_API_URL"] = api_url

    yield {
        "home": home,
        "env": env,
        "up": f"http://127.0.0.1:{up_port}",
        "up_port": up_port,
        "proxy": f"http://127.0.0.1:{proxy_port}",
        "proxy_port": proxy_port,
        "api": api_url,
        "token": token,
        "headers": {"Authorization": f"Bearer {token}"},
    }

    if old_home is None:
        os.environ.pop("SPIDER_HOME", None)
    else:
        os.environ["SPIDER_HOME"] = old_home
    if old_api is None:
        os.environ.pop("SPIDER_API_URL", None)
    else:
        os.environ["SPIDER_API_URL"] = old_api

    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
    up_srv.shutdown()


def test_modern_web_ui_assets_served(v12_env):
    r = httpx.get(f"{v12_env['api']}/", timeout=5)
    assert r.status_code == 200
    assert '<div id="root"></div>' in r.text
    assets = re.findall(r'(/static/assets/[^"\']+)', r.text)
    assert assets, "expected Vite built JS/CSS assets in index.html"
    for a in assets:
        ar = httpx.get(f"{v12_env['api']}{a}", timeout=5)
        assert ar.status_code == 200 and len(ar.content) > 100


def test_interactive_breakpoint_request_and_response(v12_env):
    # Create breakpoint on both request & response via MCP
    bp = json.loads(mcp_srv.breakpoint_add(match="POST */bp-test", on_request=True, on_response=True, name="test-bp"))
    assert bp["id"].startswith("bp")

    result_box: dict = {}

    def _send():
        with httpx.Client(proxy=v12_env["proxy"], timeout=15) as c:
            result_box["resp"] = c.post(f"{v12_env['up']}/bp-test", json={"step": "orig"})

    t = threading.Thread(target=_send, daemon=True)
    t.start()

    # Wait for request phase pause
    pending_req = None
    for _ in range(50):
        p = json.loads(mcp_srv.breakpoint_pending())
        if p["items"] and p["items"][0]["phase"] == "request":
            pending_req = p["items"][0]
            break
        time.sleep(0.05)
    assert pending_req is not None
    mcp_srv.breakpoint_resolve(pending_id=pending_req["id"], action="continue", body_json={"step": "edited-req"})

    # Wait for response phase pause
    pending_resp = None
    for _ in range(50):
        p = json.loads(mcp_srv.breakpoint_pending())
        if p["items"] and p["items"][0]["phase"] == "response":
            pending_resp = p["items"][0]
            break
        time.sleep(0.05)
    assert pending_resp is not None
    mcp_srv.breakpoint_resolve(
        pending_id=pending_resp["id"],
        action="continue",
        status=201,
        body_json={"edited_resp": True, "saw_req": json.loads(pending_resp["response"]["body"])["body"]},
    )

    t.join(timeout=5)
    resp = result_box["resp"]
    assert resp.status_code == 201
    data = resp.json()
    assert data["edited_resp"] is True
    assert data["saw_req"] == {"step": "edited-req"}

    # Clean up breakpoint
    mcp_srv.breakpoint_remove(bp["id"])


def test_python_scripting_engine_and_console_logs(v12_env):
    code = (
        "def on_request(flow, ctx):\n"
        "    flow.headers['X-From-PyScript'] = 'yes'\n"
        "    ctx.shared['counter'] = ctx.shared.get('counter', 0) + 1\n"
        "    ctx.log('req-hit', ctx.shared['counter'])\n\n"
        "def on_response(flow, ctx):\n"
        "    d = flow.response.json()\n"
        "    d['script_count'] = ctx.shared['counter']\n"
        "    flow.response.set_json(d)\n"
    )
    sc = json.loads(mcp_srv.script_add(match="GET */script-test", code=code, name="py-hook"))
    assert set(sc["detected_hooks"]) == {"on_request", "on_response"}

    with httpx.Client(proxy=v12_env["proxy"], timeout=10) as c:
        r1 = c.get(f"{v12_env['up']}/script-test").json()
        r2 = c.get(f"{v12_env['up']}/script-test").json()

    assert r1["headers"]["x-from-pyscript"] == "yes"
    assert r1["script_count"] == 1
    assert r2["script_count"] == 2

    logs = json.loads(mcp_srv.script_logs(script_id=sc["id"]))
    assert any("req-hit 2" in item["message"] for item in logs["items"])

    mcp_srv.script_remove(sc["id"])


def test_compose_codegen_openapi_graphql_and_nocache(v12_env):
    # Enable No Caching
    mcp_srv.settings_update(no_caching=True)

    # Compose via cURL string
    curl = f"curl -X POST '{v12_env['up']}/graphql?debug=1' -H 'If-None-Match: \"v1-etag\"' -H 'Cookie: a=1' -H 'Content-Type: application/json' -d '{{\"operationName\":\"FetchOrders\",\"query\":\"query FetchOrders {{ orders {{ id }} }}\",\"variables\":{{\"limit\":5}}}}'"
    comp = json.loads(mcp_srv.flows_compose(curl=curl))
    assert comp["status"] == 200
    fid = comp["flow"]["id"]

    # Check detail has GraphQL, query_params, cookies, and no-cache headers applied
    detail = httpx.get(f"{v12_env['api']}/api/v1/flows/{fid}", headers=v12_env["headers"]).json()
    assert detail["request"]["graphql"]["operationName"] == "FetchOrders"
    assert detail["request"]["query_params"] == [{"name": "debug", "value": "1"}]
    assert detail["request"]["cookies"] == [{"name": "a", "value": "1"}]
    assert any(c["name"] == "session_id" and c["httpOnly"] for c in detail["response"]["cookies"])

    resp_body = json.loads(detail["response"]["body"]["text"])
    assert "if-none-match" not in resp_body["headers"]
    resp_hdrs = {k.lower(): v for k, v in detail["response"]["headers"]}
    assert "no-cache" in resp_hdrs.get("cache-control", "")

    # Codegen via MCP
    cg = json.loads(mcp_srv.flows_codegen(flow_id=fid, lang="python_httpx"))
    assert "import httpx" in cg["code"]
    assert "FetchOrders" in cg["code"]

    # OpenAPI export via MCP
    oa_yaml = mcp_srv.flows_export_openapi(title="Test Captured API", fmt="yaml")
    assert "openapi: 3.0.3" in oa_yaml
    assert "/graphql:" in oa_yaml

    mcp_srv.settings_update(no_caching=False)


def test_dns_spoofing_and_throttling(v12_env):
    mcp_srv.settings_update(
        dns_spoofing=[{"domain": "spoofed.spider.test", "ip": "127.0.0.1", "enabled": True}],
        throttle={"enabled": True, "profile": "custom", "latency_ms": 120, "download_kbps": 0, "upload_kbps": 0, "packet_loss_pct": 0.0, "hosts": ["spoofed.spider.test"]},
    )
    t0 = time.monotonic()
    with httpx.Client(proxy=v12_env["proxy"], timeout=10) as c:
        r = c.get(f"http://spoofed.spider.test:{v12_env['up_port']}/dns-check")
    elapsed_ms = (time.monotonic() - t0) * 1000
    assert r.status_code == 200
    data = r.json()
    assert data["path"] == "/dns-check"
    assert "spoofed.spider.test" in (data["host"] or "")
    assert elapsed_ms >= 100

    mcp_srv.settings_update(dns_spoofing=[], throttle={"enabled": False})


def test_cli_env_and_exec(v12_env):
    res_env = subprocess.run(
        [sys.executable, "-m", "spider.cli.main", "env", "--json", "--session", "ci-runner"],
        env=v12_env["env"],
        capture_output=True,
        text=True,
        check=True,
    )
    parsed = json.loads(res_env.stdout)
    assert f"ci-runner:@127.0.0.1:{v12_env['proxy_port']}" in parsed["env"]["HTTP_PROXY"]

    res_exec = subprocess.run(
        [
            sys.executable,
            "-m",
            "spider.cli.main",
            "exec",
            "--session",
            "exec-sess",
            "--",
            sys.executable,
            "-c",
            "import os; print(os.environ['HTTP_PROXY'], os.environ['NODE_USE_ENV_PROXY'])",
        ],
        env=v12_env["env"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert f"http://exec-sess:@127.0.0.1:{v12_env['proxy_port']} 1" in res_exec.stdout
