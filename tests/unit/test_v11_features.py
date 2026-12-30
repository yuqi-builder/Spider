"""Unit tests for Spider v1.1 features: settings, store limits, body/regex matching, rewrite, sessions, analysis, Windows."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from spider.daemon.analysis import (
    REDACTED,
    diff_flows,
    evaluate_assertions,
    flow_to_curl,
    flows_to_har,
    import_har_entries,
    infer_shape,
    parse_sse_events,
    redact_body_bytes,
    redact_headers,
)
from spider.daemon.common import build_url
from spider.daemon.rules import RuleEngine, RuleError, match_request, match_ws_message, normalize_action
from spider.daemon.settings import SettingsManager, host_pattern_to_mitm_regex
from spider.daemon.setup import install_cert
from spider.daemon.store import Store
from spider.sysproxy import windows as win_sysproxy


def test_settings_manager_filters_passthrough_and_persistence(tmp_path):
    p = tmp_path / "settings.json"
    notified = []
    sm = SettingsManager(path=p, on_change=lambda snap: notified.append(snap))

    assert sm.should_record("api.example.com", "/v1/user", "application/json") is True
    assert host_pattern_to_mitm_regex("*.apple.com") == r"^.*\.apple\.com(:\d+)?$"
    assert host_pattern_to_mitm_regex("re:^bank\\.local$") == r"^bank\.local$"

    sm.update(
        {
            "ssl_passthrough": ["*.apple.com", "re:^pin\\.test:443$"],
            "include_hosts": ["*.myapp.com"],
            "exclude_hosts": ["metrics.myapp.com"],
            "exclude_paths": ["/health", "*.map"],
            "exclude_static": True,
            "max_flows": 100,
            "redact": True,
            "active_session": "agent-1",
        }
    )
    assert len(notified) == 1
    assert len(sm.mitm_ignore_hosts()) == 2
    assert sm.should_record("api.myapp.com", "/v1/orders", "application/json") is True
    assert sm.should_record("other.com", "/v1/orders", "application/json") is False
    assert sm.should_record("metrics.myapp.com", "/v1/ping", "application/json") is False
    assert sm.should_record("api.myapp.com", "/health", "application/json") is False
    assert sm.should_record("api.myapp.com", "/logo.png", "image/png") is False

    # Recording OFF overrides everything
    sm.update({"recording": False})
    assert sm.should_record("api.myapp.com", "/v1/orders", "application/json") is False

    # Reload from disk preserves settings
    sm2 = SettingsManager(path=p)
    assert sm2.get()["active_session"] == "agent-1"
    assert sm2.get()["redact"] is True
    assert sm2.get()["recording"] is False


def test_store_prune_orphan_bodies_marks_baseline_and_ws(tmp_path):
    store = Store(path=tmp_path / "spider.db", bodies=tmp_path / "bodies")

    big = b"A" * 70_000
    for i in range(5):
        seq, fid = store.next_flow_id()
        store.insert_flow(
            {
                "seq": seq,
                "id": fid,
                "ts_start": 1000.0 + i,
                "ts_end": 1000.5 + i,
                "method": "GET",
                "scheme": "http",
                "host": "api.test",
                "port": 80,
                "path": f"/item/{i}",
                "query": None,
                "http_version": "HTTP/1.1",
                "req_headers": [],
                "req_body_bytes": b"",
                "req_size": 0,
                "status": 200,
                "resp_headers": [],
                "resp_body_bytes": big,
                "resp_size": len(big),
                "content_type": "text/plain",
                "duration_ms": 10.0,
                "error": None,
                "mocked_by": None,
                "session": "s1" if i % 2 == 0 else "s2",
            },
            max_flows=3,
        )

    assert store.count_flows() == 3
    # Oldest 2 body files (f1.resp, f2.resp) were cleaned up
    assert not (tmp_path / "bodies" / "f1.resp").exists()
    assert not (tmp_path / "bodies" / "f2.resp").exists()
    assert (tmp_path / "bodies" / "f5.resp").exists()

    # Orphan body cleanup
    orphan = tmp_path / "bodies" / "f999.resp"
    orphan.write_bytes(b"orphan")
    assert store.cleanup_orphan_bodies() == 1
    assert not orphan.exists()

    # Marks
    mk = store.create_mark("step-1", session="s1")
    assert mk["id"] == "mk1"
    assert store.get_mark("step-1")["id"] == "mk1"
    assert len(store.list_marks(session="s1")) == 1
    assert store.delete_mark("mk1") is True

    # Baseline
    sigs = store.record_baseline([("GET", "api.test", "/heartbeat"), ("GET", "api.test", "/heartbeat")], session="s1")
    assert sigs == ["GET api.test /heartbeat"]
    assert "GET api.test /heartbeat" in store.baseline_signatures(session="s1")
    assert store.clear_baseline(session="s1") == 1

    # WebSocket messages
    msg = store.insert_ws_message("f5", 1, 1001.0, True, True, b'{"hi":1}')
    assert msg["direction"] == "client"
    total, items = store.get_ws_messages("f5")
    assert total == 1
    assert items[0]["text"] == '{"hi":1}'
    assert store.get_flow("f5")["is_websocket"] == 1
    assert store.get_flow("f5")["ws_count"] == 1

    # Session listing
    assert set(store.list_sessions()) >= {"default", "s1", "s2"}
    store.close()


def test_rules_body_match_regex_rewrite_map_remote_ws_and_sessions(tmp_path):
    # Body & Regex matching
    m_gql = {
        "method": "POST",
        "url": "re:^https://api\\.test/graphql$",
        "body_contains": "GetUser",
        "body_json": {".operationName": "GetUser", ".variables.id": 42},
    }
    assert match_request(
        m_gql,
        method="POST",
        scheme="https",
        host="api.test",
        port=443,
        path="/graphql",
        query="",
        query_items={},
        headers={},
        body_text=json.dumps({"operationName": "GetUser", "variables": {"id": 42}}),
    )
    assert not match_request(
        m_gql,
        method="POST",
        scheme="https",
        host="api.test",
        port=443,
        path="/graphql",
        query="",
        query_items={},
        headers={},
        body_text=json.dumps({"operationName": "UpdateUser", "variables": {"id": 42}}),
    )

    # Action validation
    act_rw = normalize_action({"type": "rewrite", "req_headers": {"X-Canary": "1"}, "req_ops": [".debug = true"]})
    assert act_rw["type"] == "rewrite"
    act_mr = normalize_action({"type": "map_remote", "target": "http://127.0.0.1:3000", "strip_prefix": "/v1"})
    assert act_mr["target"] == "http://127.0.0.1:3000"
    act_ws = normalize_action({"type": "ws_mock", "mode": "patch", "ops": [".x = 1"]})
    assert act_ws["mode"] == "patch"
    with pytest.raises(RuleError):
        normalize_action({"type": "map_remote", "target": "not-a-url"})

    # Session isolation + priority
    store = Store(path=tmp_path / "r.db", bodies=tmp_path / "b")
    eng = RuleEngine(store)
    r_global = eng.create({"match": "GET */v1/x", "action": {"type": "replace", "status": 200, "body": "global"}})
    r_sess_a = eng.create(
        {"match": "GET */v1/x", "session": "agent-a", "action": {"type": "replace", "status": 200, "body": "a"}}
    )
    r_sess_b = eng.create(
        {"match": "GET */v1/x", "session": "agent-b", "action": {"type": "replace", "status": 200, "body": "b"}}
    )
    req_kw = dict(method="GET", scheme="http", host="h", port=80, path="/v1/x", query="", query_items={}, headers={})
    assert eng.find_match(session="agent-a", **req_kw)["id"] == r_sess_a["id"]
    assert eng.find_match(session="agent-b", **req_kw)["id"] == r_sess_b["id"]
    assert eng.find_match(session="default", **req_kw)["id"] == r_global["id"]

    # WS rule match
    assert match_ws_message(
        {"url": "*/ws/chat", "ws_direction": "server", "ws_contains": "hello"},
        scheme="ws",
        host="h",
        port=80,
        path="/ws/chat",
        query="",
        direction="server",
        text='{"msg": "hello world"}',
    )
    store.close()


def test_analysis_shape_diff_assert_redact_sse_curl_har(tmp_path):
    # Shape
    shape = infer_shape({"code": 0, "items": [{"id": 1, "name": "a"}, {"id": 2, "name": "b", "tag": None}]})
    assert shape["code"] == "int"
    assert shape["items"]["__array__"] == 2
    assert shape["items"]["item"]["id"] == "int"
    assert shape["items"]["item"]["tag"] == "null"

    # Redaction
    hdrs = redact_headers([["Authorization", "Bearer secret123"], ["X-Foo", "bar"], ["Cookie", "sid=abc"]], ["authorization", "cookie"])
    assert hdrs == [["Authorization", f"Bearer {REDACTED}"], ["X-Foo", "bar"], ["Cookie", REDACTED]]
    red_body = json.loads(
        redact_body_bytes(
            json.dumps({"user": "alice", "password": "pw", "nested": {"access_token": "tok"}}).encode(),
            "application/json",
            ["password", "access_token"],
        )
    )
    assert red_body["user"] == "alice"
    assert red_body["password"] == REDACTED
    assert red_body["nested"]["access_token"] == REDACTED

    # SSE parsing
    sse_raw = b'id: 1\nevent: delta\ndata: {"token": "Hi"}\n\ndata: [DONE]\n\n'
    evs = parse_sse_events(sse_raw)
    assert len(evs) == 2
    assert evs[0]["event"] == "delta"
    assert evs[0]["json"] == {"token": "Hi"}
    assert evs[1]["data"] == "[DONE]"

    # Store-backed Diff, Assert, cURL, HAR round-trip
    store = Store(path=tmp_path / "a.db", bodies=tmp_path / "b")
    for idx, (status, body) in enumerate([(200, {"code": 0, "vip": False}), (200, {"code": 0, "vip": True, "extra": 1})], 1):
        seq, fid = store.next_flow_id()
        store.insert_flow(
            {
                "seq": seq,
                "id": fid,
                "ts_start": 100.0 + idx,
                "ts_end": 100.1 + idx,
                "method": "POST",
                "scheme": "https",
                "host": "api.example.com",
                "port": 443,
                "path": "/v1/user",
                "query": "lang=en",
                "http_version": "HTTP/1.1",
                "req_headers": [["Content-Type", "application/json"], ["Authorization", "Bearer tok"]],
                "req_body_bytes": b'{"id": 1}',
                "req_size": 9,
                "status": status,
                "resp_headers": [["Content-Type", "application/json"]],
                "resp_body_bytes": json.dumps(body).encode(),
                "resp_size": len(json.dumps(body)),
                "content_type": "application/json",
                "duration_ms": 25.0,
                "error": None,
                "mocked_by": "m1" if idx == 2 else None,
            }
        )

    ra, rb = store.get_flow("f1"), store.get_flow("f2")
    d = diff_flows(store, ra, rb)
    paths = {c["path"]: c["kind"] for c in d["response"]["body"]["changes"]}
    assert paths == {".vip": "changed", ".extra": "added"}

    # Assertions
    ok_res = evaluate_assertions(store, [rb], {"count": 1, "status": "2xx", "mocked_by": "m1", "resp_json": {".vip": True}})
    assert ok_res["passed"] is True
    bad_res = evaluate_assertions(store, [ra], {"status": 201, "resp_json": {".vip": True}})
    assert bad_res["passed"] is False
    assert len(bad_res["failures"]) == 2

    # cURL
    curl = flow_to_curl(store, ra, url_builder=build_url)
    assert "curl -X POST" in curl and "https://api.example.com/v1/user?lang=en" in curl and "--data-raw" in curl

    # HAR export + import
    har = flows_to_har(store, [ra, rb], url_builder=build_url)
    assert har["log"]["version"] == "1.2"
    assert len(har["log"]["entries"]) == 2
    imported_ids = import_har_entries(store, har, session="imported")
    assert len(imported_ids) == 2
    assert store.get_flow(imported_ids[0])["session"] == "imported"
    store.close()


def test_windows_sysproxy_and_cert_install_mocked(tmp_path, monkeypatch):
    # Fake winreg module to test Windows registry logic deterministically on any OS
    reg_store: dict[str, object] = {}

    class FakeKey:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    fake_winreg = SimpleNamespace(
        HKEY_CURRENT_USER="HKCU",
        KEY_READ=1,
        KEY_SET_VALUE=2,
        REG_DWORD=4,
        REG_SZ=1,
        OpenKey=lambda root, path, res, access: FakeKey(),
        SetValueEx=lambda key, name, res, typ, val: reg_store.__setitem__(name, val),
        QueryValueEx=lambda key, name: (reg_store[name], 1) if name in reg_store else (_ for _ in ()).throw(OSError("missing")),
    )
    notified = []
    res_on = win_sysproxy.set_proxy(True, host="127.0.0.1", port=8888, _winreg=fake_winreg, _notify=lambda: notified.append(1))
    assert res_on["enabled"] is True
    assert reg_store["ProxyEnable"] == 1
    assert reg_store["ProxyServer"] == "127.0.0.1:8888"
    assert len(notified) == 1

    st_on = win_sysproxy.get_proxy_status(expected_port=8888, _winreg=fake_winreg)
    assert st_on["supported"] is True and st_on["enabled"] is True
    st_wrong_port = win_sysproxy.get_proxy_status(expected_port=9999, _winreg=fake_winreg)
    assert st_wrong_port["enabled"] is False

    res_off = win_sysproxy.set_proxy(False, _winreg=fake_winreg, _notify=lambda: notified.append(2))
    assert res_off["enabled"] is False
    assert reg_store["ProxyEnable"] == 0
    assert len(notified) == 2

    # Test Windows certutil invocation via install_cert
    monkeypatch.setenv("SPIDER_HOME", str(tmp_path))
    cert = tmp_path / "certs" / "mitmproxy-ca-cert.pem"
    cert.parent.mkdir(parents=True, exist_ok=True)
    cert.write_text("FAKE-CERT")

    called_cmds = []

    def fake_run(cmd, **kw):
        called_cmds.append(cmd)
        return SimpleNamespace(returncode=0, stdout="ok", stderr="")

    r = install_cert(_platform="win32", _run=fake_run)
    assert r["installed"] is True
    assert r["store"] == "CurrentUser\\Root"
    assert called_cmds[0][:4] == ["certutil", "-user", "-addstore", "Root"]


def test_map_local_validation_yaml_and_path_resolution(tmp_path):
    from spider.daemon.addon import resolve_map_local_file
    from spider.daemon.rules import action_summary
    from spider.rulebuild import rules_from_yaml

    # Validation
    f = tmp_path / "mock.json"
    f.write_text('{"ok": true}')
    act = normalize_action({"type": "map_local", "path": str(f), "headers": {"X-Local": "1"}})
    assert act["type"] == "map_local"
    assert act["path"] == str(f)
    assert "map_local ->" in action_summary(act)

    act_fb = normalize_action({"type": "map_local", "path": str(tmp_path), "fallback_to_remote": True})
    assert "[fallback]" in action_summary(act_fb)

    with pytest.raises(RuleError):
        normalize_action({"type": "map_local", "path": ""})
    with pytest.raises(RuleError):
        normalize_action({"type": "map_local", "path": "relative/file.json"})

    # YAML relative path resolution against YAML base dir
    yaml_text = """
rules:
  - name: local-file
    match: "GET */v1/cfg"
    action:
      type: map_local
      path: "./mock.json"
"""
    parsed = rules_from_yaml(yaml_text, base=tmp_path)
    assert parsed[0]["action"]["path"] == str(f.resolve())

    # Directory resolution, auto-prefix stripping, index.html, and traversal blocking
    dist = tmp_path / "dist"
    (dist / "sub").mkdir(parents=True)
    (dist / "app.js").write_text("console.log('hi');")
    (dist / "sub" / "index.html").write_text("<h1>Sub</h1>")
    secret = tmp_path / "secret.txt"
    secret.write_text("TOP_SECRET")

    # Single file
    resolved, err = resolve_map_local_file({"path": str(f)}, "GET */anything", "/anything")
    assert err is None and resolved == f.resolve()

    # Directory with explicit strip_prefix
    resolved, err = resolve_map_local_file({"path": str(dist), "strip_prefix": "/static"}, "*://cdn/static/*", "/static/app.js?v=1")
    assert err is None and resolved == (dist / "app.js").resolve()

    # Directory with auto prefix stripping from match_url
    resolved, err = resolve_map_local_file({"path": str(dist)}, "*://cdn/static/*", "/static/app.js")
    assert err is None and resolved == (dist / "app.js").resolve()

    # Directory index.html resolution
    resolved, err = resolve_map_local_file({"path": str(dist), "strip_prefix": "/static"}, "*://cdn/static/*", "/static/sub/")
    assert err is None and resolved == (dist / "sub" / "index.html").resolve()

    # Missing file
    resolved, err = resolve_map_local_file({"path": str(dist), "strip_prefix": "/static"}, "*://cdn/static/*", "/static/nope.js")
    assert resolved is None and err == "not_found"

    # Path traversal blocked (plain and percent-encoded)
    resolved, err = resolve_map_local_file({"path": str(dist), "strip_prefix": "/static"}, "*://cdn/static/*", "/static/../secret.txt")
    assert resolved is None and err == "forbidden"
    resolved, err = resolve_map_local_file({"path": str(dist), "strip_prefix": "/static"}, "*://cdn/static/*", "/static/%2e%2e/secret.txt")
    assert resolved is None and err == "forbidden"


def test_native_file_picker_and_stat(tmp_path):
    from spider.daemon.setup import pick_local_path, stat_local_path

    f = tmp_path / "sample.json"
    f.write_text('{"a": 1}', encoding="utf-8")

    st_f = stat_local_path(str(f))
    assert st_f["exists"] is True and st_f["is_file"] is True and st_f["is_dir"] is False and st_f["size"] == 8
    st_d = stat_local_path(str(tmp_path))
    assert st_d["exists"] is True and st_d["is_dir"] is True
    st_m = stat_local_path(str(tmp_path / "missing.json"))
    assert st_m["exists"] is False

    # macOS file pick
    seen = []

    def fake_mac_ok(cmd, **kw):
        seen.append(cmd)
        return SimpleNamespace(returncode=0, stdout=f"{f}\n", stderr="")

    res = pick_local_path("file", initial_path=str(f), _platform="darwin", _run=fake_mac_ok)
    assert res["canceled"] is False and res["is_file"] is True and res["path"] == str(f.resolve())
    assert seen[0][0] == "osascript" and "choose file" in seen[0][2] and seen[0][4] == str(tmp_path.resolve())

    # macOS folder pick strips trailing slash
    def fake_mac_dir(cmd, **kw):
        return SimpleNamespace(returncode=0, stdout=f"{tmp_path}/\n", stderr="")

    res_dir = pick_local_path("dir", _platform="darwin", _run=fake_mac_dir)
    assert res_dir["canceled"] is False and res_dir["is_dir"] is True and res_dir["path"] == str(tmp_path.resolve())

    # macOS user cancel (-128)
    def fake_mac_cancel(cmd, **kw):
        return SimpleNamespace(returncode=1, stdout="", stderr="execution error: User canceled. (-128)")

    res_cancel = pick_local_path("file", _platform="darwin", _run=fake_mac_cancel)
    assert res_cancel == {"canceled": True, "path": None}

    # Windows file pick
    def fake_win_ok(cmd, **kw):
        assert cmd[0] == "powershell" and "OpenFileDialog" in cmd[4]
        return SimpleNamespace(returncode=0, stdout=str(f), stderr="")

    res_win = pick_local_path("file", _platform="win32", _run=fake_win_ok)
    assert res_win["canceled"] is False and res_win["is_file"] is True


def test_upstream_proxy_parsing_loop_guard_bypass_and_detect(tmp_path):
    from spider.daemon.settings import (
        SettingsManager,
        parse_upstream_proxy,
        validate_upstream_not_self,
    )
    from spider.daemon.setup import detect_existing_upstream

    # Bare host:port normalization
    u, a = parse_upstream_proxy("127.0.0.1:7890")
    assert u == "http://127.0.0.1:7890" and a == ""

    # Embedded credentials extraction
    u, a = parse_upstream_proxy("http://alice:s%40cret@proxy.corp.local:8080")
    assert u == "http://proxy.corp.local:8080" and a == "alice:s@cret"

    # Reject socks5 with helpful message
    with pytest.raises(ValueError, match="http:// or https://"):
        parse_upstream_proxy("socks5://127.0.0.1:7890")

    # Reject bad auth format
    with pytest.raises(ValueError, match="username:password"):
        parse_upstream_proxy("http://127.0.0.1:7890", "no-colon")

    # Reject self-loop
    with pytest.raises(ValueError, match="loop"):
        validate_upstream_not_self("http://127.0.0.1:8888", 8888)
    with pytest.raises(ValueError, match="loop"):
        validate_upstream_not_self("http://10.0.0.5:8888", 8888, extra_hosts=("10.0.0.5",))
    # Different port is fine
    validate_upstream_not_self("http://127.0.0.1:7890", 8888)

    # Persistence + bypass matching
    sm = SettingsManager(path=tmp_path / "settings.json")
    snap = sm.update({"upstream_proxy": "127.0.0.1:7890", "upstream_bypass": ["localhost", "127.0.0.1", "*.corp.internal"]})
    assert snap["upstream_proxy"] == "http://127.0.0.1:7890"
    assert sm.should_bypass_upstream("localhost") is True
    assert sm.should_bypass_upstream("api.corp.internal") is True
    assert sm.should_bypass_upstream("example.com") is False

    sm2 = SettingsManager(path=tmp_path / "settings.json")
    assert sm2.effective_upstream() == ("http://127.0.0.1:7890", None)

    # Auto-detection skips Spider's own port and deduplicates
    det = detect_existing_upstream(
        spider_port=8888,
        _os_proxy="http://127.0.0.1:7890",
        _env={"HTTPS_PROXY": "http://127.0.0.1:8888", "HTTP_PROXY": "http://127.0.0.1:6152"},
        _port_probe=lambda p: p in (7890, 7897),
    )
    urls = [c["url"] for c in det["candidates"]]
    assert det["recommended"] == "http://127.0.0.1:7890"
    assert urls == ["http://127.0.0.1:7890", "http://127.0.0.1:6152", "http://127.0.0.1:7897"]
