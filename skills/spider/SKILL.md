---
name: spider
description: Use Spider (open-source, cross-platform, agent-native HTTP/HTTPS/WebSocket proxy) to capture, inspect, mock, patch, script, breakpoint, replay, diff, and declaratively assert network traffic via CLI or MCP.
---

# Spider — Agent-Native Network Proxy & Testing Engine

Spider is an open-source, cross-platform (macOS, Windows, Linux, Docker, CI) MITM proxy built for AI agents and developers.

## Quick Start (Zero-Clone)

```bash
# Start daemon headlessly (proxy :8888, control API + Web UI :9999)
uvx --from git+https://github.com/yuqi-builder/Spider.git spider start

# Run any command (Node.js, Python, Go, Ruby, cURL, pytest) through Spider with CA cert trusted automatically
spider exec -- curl https://httpbin.org/get
spider exec --session agent-a -- npm test

# Or export proxy/cert env vars into the current shell
eval "$(spider env)"
```

## Connect via MCP

- **Claude Code**: `claude mcp add spider -- uvx --from git+https://github.com/yuqi-builder/Spider.git spider-mcp`
- **Codex CLI**: `codex mcp add spider -- uvx --from git+https://github.com/yuqi-builder/Spider.git spider-mcp`

## Recommended Agent Workflows

### 1. Token-Efficient Inspection (Never Blow Up Context)
1. Create a time-window mark before triggering an action: `mark_create(name="before-checkout")`
2. Optionally record idle background noise once: `baseline_record(since="15s")`
3. Trigger the app/test, then list only relevant flows:
   `flows_list(since_mark="before-checkout", exclude_baseline=True, limit=20)`
4. Inspect large JSON payloads by schema first (`flows_show(flow_id="f12", shape=True)`), then extract only needed fields (`flows_show(flow_id="f12", path=".data.items[0]")`).

### 2. Zero-Script Surgical Mocking & Safe Cleanup
- **Patch real upstream JSON** (auto-expires after 1 hit or 30m TTL):
  `mock_add(match="GET */api/user/profile", patch=[".data.vip = true", "del(.data.ads)"], times=1)`
- **Map Local (file or directory)** with remote fallback:
  `mock_add(match="GET */static/*", map_local="/path/to/dist", strip_prefix="/static", fallback_to_remote=True)`
- **Map Remote** (redirect prod API to localhost):
  `mock_add(match="GET *://api.prod.com/v1/*", map_remote="http://127.0.0.1:3000", strip_prefix="/v1")`
- **Exclusive case switching**: `mock_solo(rule_id="m2")` enables `m2` and disables competing rules in the same group/URL.
- **Wait deterministically** (no `sleep`): `mock_wait(rule_id="m1", timeout=15)` or `flows_wait(match="POST */api/order")`.

### 3. Declarative Assertions (CI & Automated Verification)
Verify traffic expectations in one call (`spider expect` exits with code `5` on failure):
```bash
spider expect --match 'POST */api/order' --since-mark before-checkout \
  --count 1 --status 2xx --resp-json '.code=0' --no-errors --json
```
Or via MCP: `flows_assert(match="POST */api/order", since_mark="before-checkout", status="2xx", resp_json={".code": 0})`.

### 4. Interactive Breakpoints (Headless or UI)
1. `breakpoint_add(match="POST */api/checkout", on_request=True)`
2. Trigger the request; inspect paused flows via `breakpoint_pending()`.
3. Edit & resume (`breakpoint_resolve(pending_id="p1", action="continue", body_json={...})`), continue unmodified (`action="original"`), or abort (`action="abort", status=503`).

### 5. Programmable Python Scripts
For dynamic signing, stateful mocks, encryption, or async external calls:
```python
def on_request(flow, ctx):
    flow.headers["X-Debug"] = "1"
    ctx.log("Intercepted", flow.method, flow.path)

def on_response(flow, ctx):
    data = flow.response.json()
    if isinstance(data, dict):
        data["injected"] = True
        flow.response.set_json(data)
```
Register via `script_add(match="*://api.example.com/*", code=...)` and inspect console output via `script_logs()`.

### 6. Compose, Diff, Multi-Language Codegen & OpenAPI
- **Compose / Import cURL**: `flows_compose(curl="curl -X POST https://api.example.com/v1/items -d '{}'")`
- **Diff two flows**: `flows_diff(flow_a="f1", flow_b="f2")`
- **Code Generator**: `flows_codegen(flow_id="f1", lang="python_httpx")` (`curl`, `python_httpx`, `python_requests`, `js_fetch`, `node_axios`, `go`, `swift`, `kotlin`, `rust`, `http_raw`)
- **OpenAPI 3.0 Export**: `flows_export_openapi(host="api.example.com", fmt="yaml")`

### 7. Multi-Mode Proxy & Governance (`settings_update`)
- **No Caching**: `settings_update(no_caching=True)`
- **Upstream Proxy Chaining** (Clash/V2Ray/Corp): `settings_update(upstream_proxy="http://127.0.0.1:7890")`
- **Transparent Local Capture**: `settings_update(local_capture=True, local_capture_apps=["curl", "node"])`
- **SOCKS5 / Reverse Proxy / DNS Spoofing / Network Throttling / Access Control**: all hot-configurable via `settings_update(...)`.
