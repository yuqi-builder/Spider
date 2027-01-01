---
name: spider
description: Use Spider (open-source, cross-platform, agent-native HTTP/HTTPS/WebSocket/LLM proxy) to capture, search, inspect, mock, VCR-replay, script, breakpoint, diff, and declaratively assert network & AI API traffic via CLI or MCP.
---

# Spider — Agent-Native Network Proxy & Testing Engine

Spider is an open-source, cross-platform (macOS, Windows, Linux, Docker, CI) MITM proxy built for AI agents and developers.

## Zero-Friction Headless Setup (Auto-Start MCP)

Just register `spider-mcp` — on the first tool call, Spider **automatically starts a headless local daemon** if one isn't already running (no GUI window, no dialogs):

- **Claude Code**: `claude mcp add spider -- uvx --from git+https://github.com/yuqi-builder/Spider.git spider-mcp`
- **Codex CLI**: `codex mcp add spider -- uvx --from git+https://github.com/yuqi-builder/Spider.git spider-mcp`

To route any CLI / Node.js / Python / Go / Ruby / pytest command through Spider with the CA cert trusted automatically:
1. Call `spider_daemon(action="setup")` to get `exec_env` (exact `HTTP_PROXY`, `HTTPS_PROXY`, `SSL_CERT_FILE`, `NODE_EXTRA_CA_CERTS`, `NODE_USE_ENV_PROXY`), **or**
2. Run `spider exec -- <command>` (e.g. `spider exec -- pytest` or `spider exec -- curl https://httpbin.org/get`).

## 20 High-Cohesion MCP Tools

| Tool | Purpose |
|---|---|
| `spider_daemon` | `status`, `start`, `stop`, `setup` (incl. `exec_env`, ADB, iOS Sims), `detect_upstream`, `sysproxy`, `lan`, `cert_install`, `ios_sim_cert`, `adb_reverse` |
| `spider_settings` | `get` / `update` (recording, `no_caching`, `upstream_proxy`, `local_capture`, `socks_port`, `reverse_proxies`, `dns_spoofing`, `throttle`, `access_control`, `redact`) |
| `flows_list` | Search flows by URL (`q`), **body (`body_q`, supports `re:`)**, **headers (`header_q`)**, **`llm_only=True`**, `since_mark`, `exclude_baseline` |
| `flows_show` | Inspect flow detail (`shape=True`, `path='.data.user'`), auto-parses GraphQL, Multipart, Cookies & **LLM chat/tokens/tool_calls** |
| `flows_wait` | Block deterministically until a matching flow or rule hits |
| `flows_diff` | Structural JSON & header diff between two flows |
| `flows_replay` / `flows_compose` | Replay/edit a captured flow or compose a fresh HTTP request / pasted cURL |
| `flows_codegen` / `flows_export` | Generate code in 10+ languages (`curl`, `python_httpx`, `js_fetch`, `go`, `swift`...) & import/export HAR or OpenAPI 3.0 |
| `flows_ws_messages` / `flows_assert` / `flows_clear` | Inspect WS frames, run declarative CI assertions, or clear traffic |
| `mock_add` / `mock_list` / `mock_manage` | All 8 rule types (`replace`, `patch`, `error`, `fault`, `rewrite`, `map_remote`, `map_local`, `ws_mock`) + **`vcr=True` for LLM VCR replay** + `solo`, `batch`, YAML |
| `spider_mark` / `spider_baseline` | Time-window marks & background noise baseline filtering |
| `spider_breakpoint` | Interactive breakpoints (`add`, `pending`, `resolve` headlessly) |
| `spider_script` | Hot-reloaded Python scripts (`on_request`, `on_response`, `on_ws`) & console logs |

## Killer Agent Workflows

### 1. Find Needle-in-Haystack Errors Without Burning Context
```text
flows_list(body_q="ORDER_EXPIRED", limit=10)
flows_list(header_q="x-trace-id: abc123", limit=10)
```
Returns compact summaries with `match_context` snippets showing why each flow matched.

### 2. Inspect & VCR-Mock LLM / AI API Traffic ($0 Cost Tests)
1. List captured OpenAI / Anthropic / Gemini / DeepSeek calls: `flows_list(llm_only=True)`
2. Inspect reassembled streaming text, thinking blocks, tool calls, token counts & cost estimate: `flows_show(flow_id="f8")`
3. Save as a deterministic 0ms / $0 VCR replay mock (works for both JSON and SSE streams!):
   `mock_add(from_flow_id="f8", vcr=True)`

### 3. Surgical Testing Loop with Assertions
1. `spider_mark(action="create", name="before-pay")`
2. `mock_add(match="GET */api/user", patch=[".data.vip = true"], times=1)`
3. Run tests via `spider exec -- pytest`
4. `flows_assert(match="POST */api/pay", since_mark="before-pay", status="2xx", resp_json={".code": 0})`
