"""Unit tests for Spider v1.2 features: codegen, OpenAPI, parsers, settings, multi-mode proxy, exec env."""

from __future__ import annotations

import json

import pytest

from spider.daemon.analysis import (
    parse_graphql_request,
    parse_multipart_body,
    parse_query_params,
    parse_request_cookies,
    parse_response_cookies,
)
from spider.daemon.codegen import LANGUAGES, generate_code, parse_curl_command
from spider.daemon.main import build_proxy_modes
from spider.daemon.openapi import flows_to_openapi, normalize_openapi_path
from spider.daemon.settings import SettingsManager
from spider.daemon.setup import build_exec_env
from spider.daemon.store import Store


def test_codegen_all_languages():
    headers = [["Authorization", "Bearer tok"], ["Content-Type", "application/json"], ["Host", "api.example.com"]]
    body = json.dumps({"hello": "world"}).encode()
    for lang in LANGUAGES:
        code = generate_code(
            lang["id"],
            method="POST",
            url="https://api.example.com/v1/items?page=1",
            headers=headers,
            body=body,
        )
        assert "https://api.example.com/v1/items?page=1" in code or "/v1/items?page=1" in code
        assert "Authorization" in code
        assert "hello" in code


def test_parse_curl_command():
    cmd = """curl -X POST 'https://api.example.com/v1/orders' \\
      -H 'Authorization: Bearer abc123' \\
      -H 'Content-Type: application/json' \\
      --data-raw '{"item":"book","qty":2}'"""
    parsed = parse_curl_command(cmd)
    assert parsed["method"] == "POST"
    assert parsed["url"] == "https://api.example.com/v1/orders"
    assert parsed["headers"]["Authorization"] == "Bearer abc123"
    assert json.loads(parsed["body"]) == {"item": "book", "qty": 2}


def test_parse_curl_implicit_post():
    parsed = parse_curl_command("curl https://example.com/api -d 'a=1'")
    assert parsed["method"] == "POST"
    assert parsed["body"] == "a=1"


def test_openapi_export_and_path_normalization(tmp_path):
    assert normalize_openapi_path("/api/users/42/orders/550e8400-e29b-41d4-a716-446655440000") == (
        "/api/users/{user_id}/orders/{order_id}",
        ["user_id", "order_id"],
    )

    store = Store(path=tmp_path / "spider.db", bodies=tmp_path / "bodies")
    try:
        seq, fid = store.next_flow_id()
        store.insert_flow(
            {
                "seq": seq,
                "id": fid,
                "ts_start": 1700000000.0,
                "ts_end": 1700000000.1,
                "method": "POST",
                "scheme": "https",
                "host": "api.acme.dev",
                "port": 443,
                "path": "/v1/users/123",
                "query": "expand=profile",
                "http_version": "HTTP/1.1",
                "req_headers": [["Content-Type", "application/json"]],
                "req_body_bytes": json.dumps({"vip": True, "age": 30}).encode(),
                "req_size": 24,
                "status": 200,
                "resp_headers": [["Content-Type", "application/json"]],
                "resp_body_bytes": json.dumps({"ok": True, "tags": ["a", "b"]}).encode(),
                "resp_size": 30,
                "content_type": "application/json",
                "duration_ms": 100.0,
                "error": None,
                "mocked_by": None,
            }
        )
        rows = store.query_flows_full([], [])
        spec = flows_to_openapi(store, rows, title="Acme API")
        assert spec["openapi"] == "3.0.3"
        assert spec["servers"][0]["url"] == "https://api.acme.dev"
        op = spec["paths"]["/v1/users/{user_id}"]["post"]
        param_names = {(p["in"], p["name"]) for p in op["parameters"]}
        assert ("path", "user_id") in param_names
        assert ("query", "expand") in param_names
        assert op["requestBody"]["content"]["application/json"]["schema"]["properties"]["vip"]["type"] == "boolean"
        assert op["responses"]["200"]["content"]["application/json"]["schema"]["properties"]["tags"]["type"] == "array"
    finally:
        store.close()


def test_parsers_multipart_graphql_cookies_query():
    assert parse_query_params("a=1&b=hello%20world") == [
        {"name": "a", "value": "1"},
        {"name": "b", "value": "hello world"},
    ]
    assert parse_request_cookies([["Cookie", "sid=abc; theme=dark"]]) == [
        {"name": "sid", "value": "abc"},
        {"name": "theme", "value": "dark"},
    ]
    rc = parse_response_cookies([["Set-Cookie", "sid=xyz; Path=/; HttpOnly; Secure; SameSite=Lax"]])
    assert rc[0]["name"] == "sid"
    assert rc[0]["httpOnly"] is True
    assert rc[0]["secure"] is True
    assert rc[0]["sameSite"] == "Lax"

    gql = parse_graphql_request(
        json.dumps({"operationName": "GetUser", "query": "query GetUser { user { id } }", "variables": {"id": 1}}).encode(),
        "application/json",
        "/graphql",
    )
    assert gql is not None
    assert gql["operationName"] == "GetUser"
    assert gql["operationType"] == "query"
    assert gql["variables"] == {"id": 1}

    boundary = "----SpiderBoundary"
    mp_body = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="title"\r\n\r\n'
        "hello\r\n"
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="file"; filename="note.txt"\r\n'
        "Content-Type: text/plain\r\n\r\n"
        "file-body\r\n"
        f"--{boundary}--\r\n"
    ).encode()
    parts = parse_multipart_body(mp_body, f"multipart/form-data; boundary={boundary}")
    assert parts is not None and len(parts) == 2
    assert parts[0]["name"] == "title" and parts[0]["text"] == "hello"
    assert parts[1]["filename"] == "note.txt" and parts[1]["text"] == "file-body"


def test_settings_new_fields_and_proxy_modes(tmp_path):
    sm = SettingsManager(path=tmp_path / "settings.json")
    updated = sm.update(
        {
            "no_caching": True,
            "socks_port": 8889,
            "local_capture": True,
            "local_capture_apps": ["curl", "node"],
            "reverse_proxies": [{"listen_host": "127.0.0.1", "listen_port": 8890, "target": "https://httpbin.org", "enabled": True}],
            "dns_spoofing": [{"domain": "*.internal.test", "ip": "127.0.0.1", "enabled": True}],
            "access_control": {"mode": "allow_list", "ips": ["192.168.1.*"]},
            "throttle": {"enabled": True, "profile": "3g"},
        }
    )
    assert updated["no_caching"] is True
    assert updated["throttle"]["latency_ms"] == 150
    assert sm.resolve_dns_spoof("api.internal.test") == "127.0.0.1"
    assert sm.is_client_allowed("127.0.0.1") is True
    assert sm.is_client_allowed("192.168.1.42") is True
    assert sm.is_client_allowed("10.0.0.9") is False

    modes = build_proxy_modes("127.0.0.1", 8888, updated)
    assert "regular@127.0.0.1:8888" in modes
    assert "socks5@127.0.0.1:8889" in modes
    assert "reverse:https://httpbin.org@127.0.0.1:8890" in modes
    assert "local:curl,node" in modes

    with pytest.raises(ValueError):
        sm.update({"socks_port": 99999})


def test_build_exec_env():
    env = build_exec_env(8888, "0.0.0.0", session="agent-1")
    assert env["HTTP_PROXY"] == "http://agent-1:@127.0.0.1:8888"
    assert env["HTTPS_PROXY"] == "http://agent-1:@127.0.0.1:8888"
    assert env["NODE_USE_ENV_PROXY"] == "1"
    assert "NODE_EXTRA_CA_CERTS" in env
    assert "SSL_CERT_FILE" in env


def test_llm_parser_openai_anthropic_gemini():
    from spider.daemon.llm import parse_llm_flow

    # 1. OpenAI streaming SSE with reasoning + text + tool call + usage
    oa_req = json.dumps(
        {
            "model": "gpt-4o",
            "stream": True,
            "messages": [
                {"role": "system", "content": "Be brief."},
                {"role": "user", "content": "Check weather in Tokyo"},
            ],
            "tools": [{"type": "function", "function": {"name": "get_weather"}}],
        }
    ).encode()
    oa_sse = (
        b'data: {"model":"gpt-4o","choices":[{"delta":{"reasoning_content":"Need weather."}}]}\n\n'
        b'data: {"model":"gpt-4o","choices":[{"delta":{"content":"Checking "}}]}\n\n'
        b'data: {"model":"gpt-4o","choices":[{"delta":{"content":"Tokyo!","tool_calls":[{"index":0,"id":"call_1","function":{"name":"get_weather","arguments":"{\\"city\\":\\"Tokyo\\"}"}}]}}]}\n\n'
        b'data: {"model":"gpt-4o","choices":[{"finish_reason":"tool_calls","delta":{}}],"usage":{"prompt_tokens":100,"completion_tokens":50,"total_tokens":150}}\n\n'
        b"data: [DONE]\n\n"
    )
    oa = parse_llm_flow(
        host="api.openai.com",
        path="/v1/chat/completions",
        req_body=oa_req,
        resp_body=oa_sse,
        resp_content_type="text/event-stream",
    )
    assert oa is not None
    assert oa["provider"] == "openai"
    assert oa["model"] == "gpt-4o"
    assert oa["system"] == ["Be brief."]
    assert oa["assistant_text"] == "Checking Tokyo!"
    assert oa["thinking_text"] == "Need weather."
    assert oa["assistant_tool_calls"][0]["name"] == "get_weather"
    assert oa["usage"]["total_tokens"] == 150
    assert oa["estimated_cost_usd"] is not None and oa["estimated_cost_usd"] > 0

    # 2. Anthropic SSE with thinking + text + tool_use
    ant_req = json.dumps(
        {
            "model": "claude-3-7-sonnet-20250219",
            "system": "Act as QA.",
            "messages": [{"role": "user", "content": "Hi"}],
        }
    ).encode()
    ant_sse = (
        b'event: message_start\ndata: {"type":"message_start","message":{"model":"claude-3-7-sonnet-20250219","usage":{"input_tokens":40}}}\n\n'
        b'event: content_block_delta\ndata: {"type":"content_block_delta","index":0,"delta":{"type":"thinking_delta","thinking":"Plan..."}}\n\n'
        b'event: content_block_delta\ndata: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":"Hello!"}}\n\n'
        b'event: content_block_start\ndata: {"type":"content_block_start","index":2,"content_block":{"type":"tool_use","id":"tu_1","name":"run_sql"}}\n\n'
        b'event: content_block_delta\ndata: {"type":"content_block_delta","index":2,"delta":{"type":"input_json_delta","partial_json":"{\\"q\\":\\"SELECT 1\\"}"}}\n\n'
        b'event: message_delta\ndata: {"type":"message_delta","delta":{"stop_reason":"tool_use"},"usage":{"output_tokens":20}}\n\n'
    )
    ant = parse_llm_flow(
        host="api.anthropic.com",
        path="/v1/messages",
        req_body=ant_req,
        resp_body=ant_sse,
        resp_content_type="text/event-stream",
    )
    assert ant is not None
    assert ant["provider"] == "anthropic"
    assert ant["thinking_text"] == "Plan..."
    assert ant["assistant_text"] == "Hello!"
    assert ant["assistant_tool_calls"][0]["name"] == "run_sql"
    assert ant["usage"]["total_tokens"] == 60

    # 3. Gemini JSON response
    gem_req = json.dumps({"contents": [{"role": "user", "parts": [{"text": "Ping"}]}]}).encode()
    gem_resp = json.dumps(
        {
            "modelVersion": "gemini-2.5-flash",
            "candidates": [
                {
                    "finishReason": "STOP",
                    "content": {"parts": [{"text": "Pong"}]},
                }
            ],
            "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 5, "totalTokenCount": 15},
        }
    ).encode()
    gem = parse_llm_flow(
        host="generativelanguage.googleapis.com",
        path="/v1beta/models/gemini-2.5-flash:generateContent",
        req_body=gem_req,
        resp_body=gem_resp,
        resp_content_type="application/json",
    )
    assert gem is not None
    assert gem["provider"] == "gemini"
    assert gem["assistant_text"] == "Pong"
    assert gem["usage"]["total_tokens"] == 15


def test_mcp_tool_count_consolidated():
    from spider.mcp.server import mcp

    tools = mcp._tool_manager.list_tools()
    names = [t.name for t in tools]
    assert len(names) == 20
    assert "spider_daemon" in names
    assert "spider_settings" in names
    assert "flows_export" in names
    assert "spider_breakpoint" in names
    assert "spider_script" in names

