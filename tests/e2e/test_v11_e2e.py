"""Comprehensive end-to-end tests covering all Spider v1.1 features via real proxy, CLI, API, WebSocket, SSE & MCP."""

from __future__ import annotations

import asyncio
import json
import os
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import httpx
import pytest
import uvicorn
from starlette.applications import Starlette
from starlette.responses import StreamingResponse
from starlette.routing import Route, WebSocketRoute
from starlette.websockets import WebSocket

from spider.mcp import server as mcp_srv


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class _UpstreamAHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):  # noqa: A002
        pass

    def _send_json(self, obj, status=200):
        body = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802
        if self.path.startswith("/secret"):
            self._send_json({"user": "bob", "password": "top-secret-password", "access_token": "tok_xyz"})
            return
        if self.path.startswith("/heartbeat"):
            self._send_json({"ok": True, "kind": "bg"})
            return
        if self.path.startswith("/echo"):
            self._send_json(
                {
                    "server": "A",
                    "path": self.path,
                    "headers": {k.lower(): v for k, v in self.headers.items()},
                }
            )
            return
        self._send_json({"server": "A", "path": self.path, "data": {"items": [{"id": 1, "name": "alpha"}, {"id": 2, "name": "beta"}]}})

    def do_POST(self):  # noqa: N802
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n).decode() if n else ""
        parsed = None
        try:
            parsed = json.loads(raw) if raw else None
        except ValueError:
            pass
        self._send_json(
            {
                "server": "A",
                "path": self.path,
                "headers": {k.lower(): v for k, v in self.headers.items()},
                "body": parsed if parsed is not None else raw,
            }
        )


class _UpstreamBHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):  # noqa: A002
        pass

    def do_GET(self):  # noqa: N802
        body = json.dumps({"server": "B", "mapped_path": self.path, "host": self.headers.get("Host")}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def _start_ws_sse_server(port: int):
    async def sse_endpoint(request):
        async def gen():
            yield 'id: 1\nevent: token\ndata: {"chunk": "hello"}\n\n'
            yield 'id: 2\nevent: token\ndata: {"chunk": "world"}\n\n'

        return StreamingResponse(gen(), media_type="text/event-stream")

    async def ws_endpoint(ws: WebSocket):
        await ws.accept()
        try:
            while True:
                msg = await ws.receive_text()
                await ws.send_text(json.dumps({"echo": msg, "from": "server"}))
        except Exception:
            pass

    app = Starlette(routes=[Route("/sse", sse_endpoint), WebSocketRoute("/ws/chat", ws_endpoint)])
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error", lifespan="off"))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                break
        except OSError:
            time.sleep(0.05)
    return server


@pytest.fixture(scope="module")
def env_ctx(tmp_path_factory):
    home = tmp_path_factory.mktemp("spider_v11")
    port_a = _free_port()
    port_b = _free_port()
    port_ws = _free_port()
    proxy_port = _free_port()
    api_port = _free_port()

    up_a = HTTPServer(("127.0.0.1", port_a), _UpstreamAHandler)
    up_b = HTTPServer(("127.0.0.1", port_b), _UpstreamBHandler)
    threading.Thread(target=up_a.serve_forever, daemon=True).start()
    threading.Thread(target=up_b.serve_forever, daemon=True).start()
    ws_srv = _start_ws_sse_server(port_ws)

    env = {**os.environ, "SPIDER_HOME": str(home)}

    def cli(*args: str, check: bool = True) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-m", "spider.cli.main", "--json", *args],
            env=env,
            capture_output=True,
            text=True,
            check=check,
        )

    res = cli("start", "--port", str(proxy_port), "--ui-port", str(api_port))
    assert res.returncode == 0, res.stderr

    yield {
        "home": home,
        "env": env,
        "up_a": f"http://127.0.0.1:{port_a}",
        "up_b": f"http://127.0.0.1:{port_b}",
        "ws_port": port_ws,
        "proxy_port": proxy_port,
        "proxy": f"http://127.0.0.1:{proxy_port}",
        "ui": f"http://127.0.0.1:{api_port}",
        "cli": cli,
    }

    stop_res = cli("stop", check=False)
    assert stop_res.returncode == 0
    ws_srv.should_exit = True
    up_a.shutdown()
    up_b.shutdown()


def test_body_match_rewrite_and_map_remote(env_ctx):
    cli = env_ctx["cli"]
    up_a, up_b, proxy = env_ctx["up_a"], env_ctx["up_b"], env_ctx["proxy"]

    # 1. Request Body JSON matching (GraphQL / RPC style)
    r_gql = json.loads(
        cli(
            "mock",
            "add",
            "POST */graphql",
            "--match-body-json",
            ".operationName=GetProfile",
            "--body-json",
            '{"data":{"profile":"mocked-gql"}}',
        ).stdout
    )
    with httpx.Client(proxy=proxy, timeout=10) as c:
        resp1 = c.post(f"{up_a}/graphql", json={"operationName": "GetProfile", "variables": {"id": 1}})
        assert resp1.json() == {"data": {"profile": "mocked-gql"}}
        assert resp1.headers.get("x-spider-mock") == r_gql["id"]

        # Different operationName falls through to real upstream
        resp2 = c.post(f"{up_a}/graphql", json={"operationName": "OtherOp"})
        assert resp2.json()["server"] == "A"
        assert "x-spider-mock" not in resp2.headers

    # 2. Request Rewrite (inject header, delete header, add query, patch request JSON body)
    r_rw = json.loads(
        cli(
            "mock",
            "add",
            "POST */rw-target",
            "--req-header",
            "X-Injected: canary-v2",
            "--del-req-header",
            "X-Remove-Me",
            "--req-query",
            "debug=1",
            "--req-patch",
            ".injected = true",
        ).stdout
    )
    with httpx.Client(proxy=proxy, timeout=10) as c:
        rw_resp = c.post(
            f"{up_a}/rw-target",
            headers={"X-Remove-Me": "bye"},
            json={"orig": 1},
        )
        data = rw_resp.json()
        assert data["server"] == "A"
        assert data["headers"].get("x-injected") == "canary-v2"
        assert "x-remove-me" not in data["headers"]
        assert "debug=1" in data["path"]
        assert data["body"] == {"orig": 1, "injected": True}

    # 3. Map Remote (redirect Upstream A /v1/mapped/* -> Upstream B)
    r_mr = json.loads(
        cli("mock", "add", "GET */v1/mapped/*", "--map-remote", up_b, "--strip-prefix", "/v1").stdout
    )
    with httpx.Client(proxy=proxy, timeout=10) as c:
        mr_resp = c.get(f"{up_a}/v1/mapped/hello?k=1")
        assert mr_resp.status_code == 200
        assert mr_resp.json()["server"] == "B"
        assert mr_resp.json()["mapped_path"] == "/mapped/hello?k=1"

    # Verify mapped_to metadata recorded on flow
    flows = json.loads(cli("flows", "list", "--rule", r_mr["id"]).stdout)["items"]
    assert len(flows) == 1
    assert flows[0]["mapped_to"].startswith(up_b)

    cli("mock", "rm", r_gql["id"], r_rw["id"], r_mr["id"])


def test_settings_recording_filters_and_sessions(env_ctx):
    cli = env_ctx["cli"]
    up_a, proxy, proxy_port = env_ctx["up_a"], env_ctx["proxy"], env_ctx["proxy_port"]

    # Recording OFF skips flow recording while mock still runs
    cli("record", "off")
    before = json.loads(cli("flows", "list", "--limit", "1").stdout)["total"]
    with httpx.Client(proxy=proxy, timeout=10) as c:
        r = c.get(f"{up_a}/unrecorded")
        assert r.status_code == 200
    after = json.loads(cli("flows", "list", "--limit", "1").stdout)["total"]
    assert after == before
    cli("record", "on")

    # Exclude path & SSL passthrough hot update
    st = json.loads(cli("settings", "set", "--exclude-path", "/skip-me", "--ssl-passthrough", "*.apple.com").stdout)
    assert "/skip-me" in st["exclude_paths"]
    assert "*.apple.com" in st["ssl_passthrough"]
    with httpx.Client(proxy=proxy, timeout=10) as c:
        c.get(f"{up_a}/skip-me")
    assert json.loads(cli("flows", "list", "--path", "/skip-me").stdout)["total"] == 0
    cli("settings", "set", "--exclude-path", "", "--ssl-passthrough", "")

    # Multi-session isolation via X-Spider-Session header AND Proxy-Auth username
    r_sa = json.loads(cli("mock", "add", "GET */sess-api", "--session", "sessA", "--body-json", '{"s":"A"}').stdout)
    r_sb = json.loads(cli("mock", "add", "GET */sess-api", "--session", "sessB", "--body-json", '{"s":"B"}').stdout)

    with httpx.Client(proxy=proxy, timeout=10) as c:
        ra = c.get(f"{up_a}/sess-api", headers={"X-Spider-Session": "sessA"})
        assert ra.json() == {"s": "A"}
    with httpx.Client(proxy=f"http://sessB:x@127.0.0.1:{proxy_port}", timeout=10) as c:
        rb = c.get(f"{up_a}/sess-api")
        assert rb.json() == {"s": "B"}

    fa = json.loads(cli("flows", "list", "--session", "sessA", "--path", "/sess-api").stdout)
    fb = json.loads(cli("flows", "list", "--session", "sessB", "--path", "/sess-api").stdout)
    assert fa["total"] == 1 and fb["total"] == 1
    assert fa["items"][0]["mocked_by"] == r_sa["id"]
    assert fb["items"][0]["mocked_by"] == r_sb["id"]

    cli("mock", "rm", "--session", "sessA")
    cli("mock", "rm", "--session", "sessB")


def test_marks_baseline_shape_diff_assert_redact_replay_curl_har_sse(env_ctx, tmp_path):
    cli = env_ctx["cli"]
    up_a, proxy = env_ctx["up_a"], env_ctx["proxy"]
    ws_port = env_ctx["ws_port"]

    # 1. Baseline noise + Mark time window
    with httpx.Client(proxy=proxy, timeout=10) as c:
        c.get(f"{up_a}/heartbeat")
    bl = json.loads(cli("baseline", "record", "--since", "10s").stdout)
    assert bl["recorded"] >= 1

    mk = json.loads(cli("mark", "add", "checkout-start").stdout)
    with httpx.Client(proxy=proxy, timeout=10) as c:
        c.get(f"{up_a}/heartbeat")
        c.get(f"{up_a}/biz/checkout")
        c.get(f"{up_a}/secret", headers={"Authorization": "Bearer supersecret"})

    scoped = json.loads(cli("flows", "list", "--since-mark", mk["name"], "--no-baseline").stdout)
    paths = [f["path"] for f in scoped["items"]]
    assert "/biz/checkout" in paths
    assert "/heartbeat" not in paths

    # 2. JSON Shape
    biz_id = next(f["id"] for f in scoped["items"] if f["path"] == "/biz/checkout")
    sh = json.loads(cli("flows", "show", biz_id, "--shape").stdout)
    assert sh["shape"]["data"]["items"]["__array__"] == 2
    assert sh["shape"]["data"]["items"]["item"]["name"] == "str"

    # 3. Redaction
    sec_id = next(f["id"] for f in scoped["items"] if f["path"] == "/secret")
    red = json.loads(cli("flows", "show", sec_id, "--headers", "--body", "--redact").stdout)
    assert red["redacted"] is True
    auth_hdr = dict(red["request"]["headers"]).get("Authorization")
    assert auth_hdr == "Bearer ***REDACTED***"
    red_json = json.loads(red["response"]["body"]["text"])
    assert red_json["password"] == "***REDACTED***"
    assert red_json["access_token"] == "***REDACTED***"
    assert red_json["user"] == "bob"

    # 4. Replay & Diff
    r_patch = json.loads(cli("mock", "add", "GET */biz/checkout", "--patch", ".server = \"MOCKED\"").stdout)
    rep = json.loads(cli("flows", "replay", biz_id).stdout)
    assert rep["status"] == 200
    assert rep["mocked_by"] == r_patch["id"]
    new_fid = rep["flow"]["id"]

    diff = json.loads(cli("flows", "diff", biz_id, new_fid).stdout)
    assert any(c["path"] == ".server" and c["b"] == "MOCKED" for c in diff["response"]["body"]["changes"])

    # 5. Declarative Assertions (`spider expect`)
    ok_exp = cli("expect", "--flow", new_fid, "--status", "200", "--resp-json", '.server="MOCKED"', "--rule", r_patch["id"])
    assert ok_exp.returncode == 0
    assert json.loads(ok_exp.stdout)["passed"] is True

    fail_exp = cli("expect", "--flow", new_fid, "--status", "500", check=False)
    assert fail_exp.returncode == 5
    assert json.loads(fail_exp.stdout)["passed"] is False

    # 6. cURL & HAR export/import round-trip
    curl_data = json.loads(cli("flows", "curl", biz_id).stdout)
    assert "curl -X GET" in curl_data["curl"] and "/biz/checkout" in curl_data["curl"]

    har_path = tmp_path / "export.har"
    cli("flows", "export", "-o", str(har_path), "--since-mark", mk["id"])
    har_doc = json.loads(har_path.read_text())
    assert har_doc["log"]["version"] == "1.2" and len(har_doc["log"]["entries"]) >= 2

    imp = json.loads(cli("flows", "import", str(har_path), "--session", "har-session").stdout)
    assert imp["imported"] >= 2

    # 7. SSE streaming response capture & structured events parsing
    with httpx.Client(proxy=proxy, timeout=10) as c:
        sse_r = c.get(f"http://127.0.0.1:{ws_port}/sse")
        assert sse_r.status_code == 200
    sse_flows = json.loads(cli("flows", "list", "--path", "/sse").stdout)["items"]
    assert len(sse_flows) >= 1
    sse_detail = json.loads(cli("flows", "show", sse_flows[0]["id"], "--body").stdout)
    assert len(sse_detail["response"]["body"]["sse_events"]) == 2
    assert sse_detail["response"]["body"]["sse_events"][0]["json"] == {"chunk": "hello"}

    cli("mock", "rm", r_patch["id"])
    cli("baseline", "clear")


def test_websocket_capture_and_ws_mock(env_ctx):
    """Verify real WebSocket traffic through Spider proxy + ws_mock frame patching."""
    import wsproto
    import wsproto.events

    cli = env_ctx["cli"]
    ws_port = env_ctx["ws_port"]
    proxy_port = env_ctx["proxy_port"]

    # Add ws_mock rule that patches server echo frames
    r_ws = json.loads(
        cli(
            "mock",
            "add",
            "*/ws/chat",
            "--ws-mode",
            "patch",
            "--ws-direction",
            "server",
            "--ws-contains",
            "ping-spider",
            "--patch",
            '.from = "spider-mock"',
        ).stdout
    )

    # Connect to ws server via HTTP proxy using plain Upgrade over proxy (HTTP WS)
    sock = socket.create_connection(("127.0.0.1", proxy_port), timeout=5)
    ws = wsproto.WSConnection(wsproto.ConnectionType.CLIENT)
    # Send HTTP/1.1 absolute-form or CONNECT tunnel to proxy
    connect_req = f"CONNECT 127.0.0.1:{ws_port} HTTP/1.1\r\nHost: 127.0.0.1:{ws_port}\r\n\r\n".encode()
    sock.sendall(connect_req)
    buf = b""
    while b"\r\n\r\n" not in buf:
        buf += sock.recv(4096)
    assert b"200" in buf.splitlines()[0]

    # Now perform WebSocket handshake inside tunnel
    sock.sendall(ws.send(wsproto.events.Request(host=f"127.0.0.1:{ws_port}", target="/ws/chat")))
    accepted = False
    while not accepted:
        ws.receive_data(sock.recv(4096))
        for ev in ws.events():
            if isinstance(ev, wsproto.events.AcceptConnection):
                accepted = True

    sock.sendall(ws.send(wsproto.events.TextMessage(data="ping-spider")))
    received = None
    while received is None:
        ws.receive_data(sock.recv(4096))
        for ev in ws.events():
            if isinstance(ev, wsproto.events.TextMessage):
                received = ev.data
                break

    sock.sendall(ws.send(wsproto.events.CloseConnection(code=1000)))
    sock.close()

    assert json.loads(received) == {"echo": "ping-spider", "from": "spider-mock"}

    # Give daemon a brief moment to persist frames
    time.sleep(0.25)
    ws_flows = json.loads(cli("flows", "list", "--ws").stdout)["items"]
    assert len(ws_flows) >= 1
    ws_fid = ws_flows[0]["id"]
    msgs = json.loads(cli("flows", "ws", ws_fid).stdout)
    assert msgs["total"] >= 2
    assert any(m["direction"] == "client" and m["text"] == "ping-spider" for m in msgs["items"])
    assert any(m["direction"] == "server" and m.get("mocked_by") == r_ws["id"] for m in msgs["items"])

    cli("mock", "rm", r_ws["id"])


def test_mcp_new_tools_and_resources(env_ctx, monkeypatch):
    monkeypatch.setenv("SPIDER_HOME", str(env_ctx["home"]))

    # Resources
    st_res = json.loads(mcp_srv.res_status())
    assert "proxy" in st_res
    assert "map_remote" in mcp_srv.res_yaml_schema()

    # Batch create + show + update + yaml dump + mark + assert + settings
    batch = json.loads(
        mcp_srv.mock_batch(
            op="create",
            group="mcpGrp",
            rules=[
                {"name": "b1", "match": "GET */mcp-b1", "action": {"type": "replace", "status": 200, "body_json": {"ok": 1}}},
                {"name": "b2", "match": "GET */mcp-b2", "action": {"type": "replace", "status": 200, "body_json": {"ok": 2}}},
            ],
        )
    )
    assert batch["created"] == 2
    rid = batch["items"][0]["id"]

    full = json.loads(mcp_srv.mock_show(rid))
    assert full["action"]["body_json"] == {"ok": 1}

    upd = json.loads(mcp_srv.mock_update(rid, name="b1-renamed", priority=9))
    assert upd["name"] == "b1-renamed" and upd["priority"] == 9

    dumped = mcp_srv.mock_dump_yaml(group="mcpGrp")
    assert "b1-renamed" in dumped

    # Cleanup via batch delete
    del_res = json.loads(mcp_srv.mock_batch(op="delete", group="mcpGrp"))
    assert del_res["deleted"] == 2

    # Settings & Marks tools
    s = json.loads(mcp_srv.settings_get())
    assert "recording" in s
    mk = json.loads(mcp_srv.mark_create(name="mcp-mark"))
    assert mk["name"] == "mcp-mark"
    assert any(m["name"] == "mcp-mark" for m in json.loads(mcp_srv.mark_list())["items"])
    _ = asyncio  # keep import available if needed


def test_lan_hot_rebind_actually_rebinds_socket(env_ctx):
    """Verify toggling /api/v1/setup/lan truly rebinds the listening proxy socket on LAN IP."""
    from spider.daemon.setup import detect_lan_ip

    lan_ip = detect_lan_ip()
    if lan_ip.startswith("127."):
        pytest.skip("no non-loopback LAN IP available in test environment")

    tok = (env_ctx["home"] / "token").read_text().strip()
    hdrs = {"Authorization": f"Bearer {tok}"}
    ui = env_ctx["ui"]
    proxy_port = env_ctx["proxy_port"]

    def can_connect_lan() -> bool:
        try:
            with socket.create_connection((lan_ip, proxy_port), timeout=1.0):
                return True
        except OSError:
            return False

    # Initially bound to 127.0.0.1 -> LAN IP refused
    assert can_connect_lan() is False

    # Toggle LAN ON -> must genuinely accept TCP connections on LAN IP
    r_on = httpx.post(f"{ui}/api/v1/setup/lan", headers=hdrs, json={"enabled": True}, timeout=5)
    assert r_on.status_code == 200
    assert r_on.json()["proxy_host"] == "0.0.0.0"
    assert can_connect_lan() is True

    # Toggle LAN OFF -> LAN IP refused again
    r_off = httpx.post(f"{ui}/api/v1/setup/lan", headers=hdrs, json={"enabled": False}, timeout=5)
    assert r_off.status_code == 200
    assert r_off.json()["proxy_host"] == "127.0.0.1"
    assert can_connect_lan() is False


def test_map_local_file_dir_fallback_and_security(env_ctx, tmp_path):
    cli = env_ctx["cli"]
    up = env_ctx["up_a"]
    proxy = env_ctx["proxy"]

    # Prepare local files & directory
    local_json = tmp_path / "profile.json"
    local_json.write_text(json.dumps({"user": "local-v1", "vip": True}), encoding="utf-8")

    dist = tmp_path / "dist"
    (dist / "docs").mkdir(parents=True)
    (dist / "bundle.js").write_text("window.__SPIDER_LOCAL__ = 1;", encoding="utf-8")
    (dist / "docs" / "index.html").write_text("<html><body>Docs</body></html>", encoding="utf-8")
    (tmp_path / "outside.txt").write_text("DO_NOT_LEAK", encoding="utf-8")

    # 1. Single-file Map Local via CLI + live edit reflection
    r_file = json.loads(
        cli(
            "mock",
            "add",
            "GET */local-profile",
            "--map-local",
            str(local_json),
            "-H",
            "X-From-Local: yes",
        ).stdout
    )
    with httpx.Client(proxy=proxy, timeout=5) as c:
        resp1 = c.get(f"{up}/local-profile")
        assert resp1.status_code == 200
        assert "application/json" in resp1.headers["content-type"]
        assert resp1.headers["x-from-local"] == "yes"
        assert resp1.headers["x-spider-mock"] == r_file["id"]
        assert resp1.json() == {"user": "local-v1", "vip": True}

        # Live edit on disk takes effect immediately without touching the rule
        local_json.write_text(json.dumps({"user": "local-v2", "vip": True}), encoding="utf-8")
        resp2 = c.get(f"{up}/local-profile")
        assert resp2.json() == {"user": "local-v2", "vip": True}

    # Verify mapped_to metadata starts with file://
    flows = json.loads(cli("flows", "list", "--q", "/local-profile", "--limit", "1").stdout)["items"]
    assert flows[0]["mapped_to"] == f"file://{local_json.resolve()}"

    # 2. Directory Map Local (strict 404 + traversal 403 + index.html + JS mime)
    r_dir = json.loads(
        cli(
            "mock",
            "add",
            "GET */assets/*",
            "--map-local",
            str(dist),
            "--strip-prefix",
            "/assets",
        ).stdout
    )
    with httpx.Client(proxy=proxy, timeout=5) as c:
        r_js = c.get(f"{up}/assets/bundle.js")
        assert r_js.status_code == 200
        assert "javascript" in r_js.headers["content-type"]
        assert r_js.text == "window.__SPIDER_LOCAL__ = 1;"

        r_idx = c.get(f"{up}/assets/docs/")
        assert r_idx.status_code == 200
        assert "text/html" in r_idx.headers["content-type"]
        assert "Docs" in r_idx.text

        r_miss = c.get(f"{up}/assets/missing.js")
        assert r_miss.status_code == 404

        r_trav = c.get(f"{up}/assets/%2e%2e/outside.txt")
        assert r_trav.status_code == 403
        assert "DO_NOT_LEAK" not in r_trav.text

    cli("mock", "rm", r_dir["id"])

    # 3. Directory Map Local with fallback_to_remote=True
    r_fb = json.loads(
        cli(
            "mock",
            "add",
            "GET */echo*",
            "--map-local",
            str(dist),
            "--strip-prefix",
            "/echo",
            "--fallback-to-remote",
        ).stdout
    )
    with httpx.Client(proxy=proxy, timeout=5) as c:
        # Local file exists -> served locally
        r_hit = c.get(f"{up}/echo/bundle.js")
        assert r_hit.status_code == 200
        assert r_hit.headers.get("x-spider-mock") == r_fb["id"]
        assert r_hit.text == "window.__SPIDER_LOCAL__ = 1;"

        # Local file missing -> falls back to real upstream server
        r_remote = c.get(f"{up}/echo?from=upstream")
        assert r_remote.status_code == 200
        assert "x-spider-mock" not in r_remote.headers
        assert r_remote.json()["server"] == "A"

    cli("mock", "rm", r_file["id"])
    cli("mock", "rm", r_fb["id"])
    assert "map_local" in mcp_srv.res_yaml_schema()

    # Verify /api/v1/fs/stat endpoint
    tok = (env_ctx["home"] / "token").read_text().strip()
    st_r = httpx.post(
        f"{env_ctx['ui']}/api/v1/fs/stat",
        headers={"Authorization": f"Bearer {tok}"},
        json={"path": str(local_json)},
        timeout=5,
    )
    assert st_r.status_code == 200
    assert st_r.json()["exists"] is True and st_r.json()["is_file"] is True


def test_upstream_proxy_hot_chain_auth_bypass_and_loop_guard(env_ctx):
    """End-to-end test: hot-enable upstream HTTP proxy with Basic auth, verify forwarding + bypass + hot-disable."""
    import base64

    cli = env_ctx["cli"]
    up = env_ctx["up_a"]
    proxy = env_ctx["proxy"]
    proxy_port = env_ctx["proxy_port"]
    tok = (env_ctx["home"] / "token").read_text().strip()
    hdrs = {"Authorization": f"Bearer {tok}"}

    # Spin up a tiny mock upstream HTTP proxy that records received requests and responds directly
    seen_upstream: list[dict] = []

    class _MockUpstreamProxy(BaseHTTPRequestHandler):
        def log_message(self, format, *args):  # noqa: A002
            pass

        def do_GET(self):  # noqa: N802
            seen_upstream.append(
                {
                    "path": self.path,
                    "proxy_auth": self.headers.get("Proxy-Authorization"),
                }
            )
            body = json.dumps({"via_upstream": True, "url": self.path}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    up_proxy_port = _free_port()
    srv = HTTPServer(("127.0.0.1", up_proxy_port), _MockUpstreamProxy)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()

    try:
        # 1. Self-loop must be rejected with HTTP 400
        bad = httpx.patch(
            f"{env_ctx['ui']}/api/v1/settings",
            headers=hdrs,
            json={"upstream_proxy": f"http://127.0.0.1:{proxy_port}"},
            timeout=5,
        )
        assert bad.status_code == 400

        # 2. Hot-enable upstream proxy with credentials + bypass rule for 127.0.0.1
        cli(
            "settings",
            "set",
            "--upstream",
            f"http://127.0.0.1:{up_proxy_port}",
            "--upstream-auth",
            "dev:secret123",
            "--upstream-bypass",
            "127.0.0.1",
            "--upstream-bypass",
            "localhost",
        )

        # Status exposes clean upstream URL without password
        st = json.loads(cli("status").stdout)
        assert st["upstream_proxy"] == f"http://127.0.0.1:{up_proxy_port}"

        with httpx.Client(proxy=proxy, timeout=5) as c:
            # External host (not in bypass) -> routed through mock upstream proxy WITH Basic Proxy-Authorization
            r_ext = c.get("http://upstream-check.example/ping")
            assert r_ext.status_code == 200
            assert r_ext.json()["via_upstream"] is True
            expected_auth = "Basic " + base64.b64encode(b"dev:secret123").decode()
            assert seen_upstream and seen_upstream[-1]["proxy_auth"] == expected_auth

            # Bypassed host (127.0.0.1) -> hits local upstream A directly, NOT mock upstream proxy
            count_before = len(seen_upstream)
            r_local = c.get(f"{up}/echo")
            assert r_local.status_code == 200
            assert r_local.json()["server"] == "A"
            assert len(seen_upstream) == count_before

        # 3. Hot-disable upstream proxy back to direct mode
        cli("settings", "set", "--upstream", "", "--upstream-auth", "")
        st2 = json.loads(cli("status").stdout)
        assert st2["upstream_proxy"] == ""

        with httpx.Client(proxy=proxy, timeout=5) as c:
            r_direct = c.get(f"{up}/echo")
            assert r_direct.status_code == 200
            assert r_direct.json()["server"] == "A"
    finally:
        cli("settings", "set", "--upstream", "", "--upstream-auth", "")
        srv.shutdown()
        srv.server_close()
