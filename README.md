# Spider

**English** | [简体中文](README.zh-CN.md)

**Agent-first programmable network interception & mock proxy with a built-in Web UI and Tauri 2 desktop app.**

Built as a single-process stack on `mitmproxy` + `Starlette` + `SQLite`, Spider lets AI Agents intercept, rewrite, map, mock, diff, replay, and assert HTTP/HTTPS/WebSocket traffic via **CLI / HTTP API / MCP**, while giving developers a clean dual-pane visual console that coexists with Clash / V2Ray / corporate proxies and connects mobile devices out of the box.

![Spider Console — Redesigned Dual-Pane UI](docs/assets/spider-ui.png)

### See It in Action (Agent MCP: Patch → Trigger → Assert)

![Spider MCP Workflow Demo](docs/assets/spider-mcp-demo.gif)

---

## Connect Your AI Agent in 10 Seconds (Zero Clone via `uvx`)

First launch `Spider.app` (or run `uvx --from git+https://github.com/yuqi-builder/Spider.git spider start --open`), then paste the matching command/config into your Agent:

### Claude Code
```bash
claude mcp add spider -- uvx --from git+https://github.com/yuqi-builder/Spider.git spider-mcp
```

### OpenAI Codex CLI
```bash
codex mcp add spider -- uvx --from git+https://github.com/yuqi-builder/Spider.git spider-mcp
```
Or add to `~/.codex/config.toml`:
```toml
[mcp_servers.spider]
command = "uvx"
args = ["--from", "git+https://github.com/yuqi-builder/Spider.git", "spider-mcp"]
```

### Cursor
Add to `.cursor/mcp.json` (project) or `~/.cursor/mcp.json` (global):
```json
{
  "mcpServers": {
    "spider": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/yuqi-builder/Spider.git", "spider-mcp"]
    }
  }
}
```

<details>
<summary>Exposed MCP Tools (20 High-Cohesion Tools + Auto-Start Headless Daemon)</summary>

> On first tool call, `spider-mcp` **automatically starts a headless Spider daemon** if one isn't already running (pass `--no-auto-start` to disable).

- **Daemon, Setup & Settings**: `spider_daemon` (`status`, `start`, `stop`, `setup` w/ `exec_env`, `detect_upstream`, `sysproxy`, `lan`, `cert_install`, `ios_sim_cert`, `adb_reverse`), `spider_settings` (`get`/`update`)
- **Flows, Full-Text Search, Compose & Exports**: `flows_list` (with `body_q` / `header_q` / `llm_only`), `flows_show` (with `shape`, `path`, & parsed LLM chat), `flows_wait`, `flows_diff`, `flows_replay`, `flows_compose`, `flows_codegen`, `flows_export` (OpenAPI 3.0 & HAR import/export), `flows_ws_messages`, `flows_assert`, `flows_clear`
- **Mock Rules & LLM VCR**: `mock_add` (all 8 actions + `from_flow_id` + `vcr=True`), `mock_list`, `mock_manage` (`update`, `toggle`, `solo`, `remove`, `hits`, `wait`, `batch_*`, `load_yaml`, `dump_yaml`)
- **Marks, Baselines, Breakpoints & Python Scripts**: `spider_mark`, `spider_baseline`, `spider_breakpoint`, `spider_script`
- **Resources & Agent Skill**: `spider://status`, `spider://rules/active`, `spider://schema/yaml`, plus official [skills/spider/SKILL.md](skills/spider/SKILL.md)
- **CLI Self-Discovery** (if not using MCP): run `spider --help --json` or `spider mock schema --json`

</details>

---

## Key Features

- **Multi-Protocol Capture & Network Governance**:
  - Local MITM proxy (default `:8888`) recording HTTP/1.1, HTTP/2, HTTPS, **WebSocket** bidirectional frames, and **SSE (`text/event-stream`)** events in SQLite (bodies >64KB offloaded to disk, auto-pruned by `max_flows`).
  - **Multi-Mode Proxy Engine**: Optional **Transparent Local Capture** (capture apps/CLIs ignoring proxy settings via `mitmproxy local`), **SOCKS5 proxy port**, and **Reverse Proxy** local listeners.
  - **Upstream Proxy Chaining**: Chain Spider directly to **Clash / Mihomo / V2Ray / Surge / corporate HTTP/HTTPS proxies** with one-click **Detect Proxy**, Basic auth, self-loop protection, and host bypass (`localhost`, `127.0.0.1`, `*.local`).
  - **Network Governance & Security**: **No Caching** one-click toggle, **DNS Spoofing** (preserving original `Host` & TLS SNI), **Network Conditions** throttling & packet-loss presets (`4G`, `3G`, `Slow 3G`, `Poor Wi-Fi`, `EDGE`, custom), **LAN Access Control** (IP allowlist/blocklist), **SSL Pass-through**, host/path/static filters, **mTLS client certificates**, **TLS Key Logging (`SSLKEYLOGFILE`)**, multi-session isolation (`X-Spider-Session` / `Proxy-Authorization`), and automatic secret redaction.
- **Interactive Breakpoints & Programmable Python Scripting**:
  - **Interactive Breakpoints**: Pause matching requests and/or responses in flight, inspect and edit method/URL/status/headers/body live in the Web UI (with CodeMirror) or headlessly via CLI (`spider bp`) & MCP (`breakpoint_pending` / `breakpoint_resolve`), then **Apply & Execute**, **Continue Original**, **Abort 503**, or **Drop**.
  - **Programmable Python Scripts**: Write `on_request(flow, ctx)`, `on_response(flow, ctx)`, and `on_ws(msg, flow, ctx)` hooks with async `ctx.http`, cross-request `ctx.shared` state, built-in templates, hot-reload on save, and live SSE Console output (`ctx.log` / `print`).
- **Full-Featured Mock, Rewrite & Mapping Engine (8 Actions)**:
  - `replace`, `patch` (JSON path + `del()` + RFC 7386 Merge Patch), `error`, `fault` (`delay` / `timeout` / `reset`), `rewrite`, `map_remote`, `map_local` (live file or directory with auto MIME, `strip_prefix`, `index.html`, `fallback_to_remote`, path-traversal guard, and native OS file/folder picker), and `ws_mock`.
  - Rich matching (URL globs & `re:` regex, query, header, `body_contains`, `body_json`) + test-hygiene controls (`times`, `ttl`, `priority`, `--group`, `--session`, `--disabled`, `solo`, `wait`, YAML batch load/dump).
- **Compose, Diff, Code Generator, OpenAPI 3.0 & Declarative Assertions**:
  - **Compose & cURL Import**: Build and send HTTP/HTTPS requests from scratch or paste a cURL command to auto-fill.
  - **10-Language Code Generator**: Export any captured flow as `cURL`, `Python (httpx / requests)`, `JavaScript (fetch)`, `Node.js (axios)`, `Go`, `Swift`, `Kotlin`, `Rust`, or `Raw HTTP`.
  - **OpenAPI 3.0.3 & HAR 1.2 Export**: Infer OpenAPI 3.0 YAML/JSON specs (path parameter normalization + JSON schemas) from captured traffic, plus HAR 1.2 import/export, **Flow Diff**, **Replay / Edit & Replay**, and JSON **`--shape`** schema summaries.
  - **Declarative Assertions & Denoising**: `spider expect` (exits with code `5` on failure), timeline marks (`spider mark`), and background noise baselines (`spider baseline`).
- **LLM / AI Traffic Inspector & 1-Click VCR Mock**:
  - Automatically detects **OpenAI (Chat Completions & Responses)**, **Anthropic Messages**, **Google Gemini**, **DeepSeek**, **Ollama**, and OpenAI-compatible APIs — reassembling streaming SSE chunks into clean **System / User / Assistant / Thinking / Tool Calls** views with **Token usage & estimated cost**.
  - **1-Click LLM VCR Replay (`spider mock vcr <id>` / `Save VCR Mock`)**: Turn any captured LLM JSON or SSE stream into a deterministic $0-cost, <5ms replay mock for AI app & agent testing.
- **Full-Text Body & Header Search**:
  - Search captured traffic across **Request/Response Bodies** (`--body-q` / `body_q`, supports `re:` regex) and **Headers** (`--header-q` / `header_q`) with matched context snippets — available in Web UI, CLI, and MCP.
- **Modern Three-Pane Desktop Console (`web/` + Tauri 2 `Spider.app`)**:
  - Built with **React + TypeScript + Tailwind + CodeMirror 6 + TanStack Virtual**: Domain filter sidebar, virtualized high-density traffic table with multi-criteria filter bar, and **Dual-Split Request & Response Inspector** (view Request and Response side-by-side simultaneously).
  - **Rich Protocol Inspectors**: Dedicated **Headers**, **Query**, **Cookies**, **Multipart Form-Data**, **GraphQL** (operationName badge + formatted query/variables), **SSE**, **JSON Tree**, live **JSONPath** query filter, **Shape**, **WebSocket**, and **Raw** tabs.
  - **Power-User Ergonomics**: Floating **Quick Preview** (highlight any JWT, Base64, URL-encoded string, or Unix timestamp for instant decoding), **`⌘K` Command Palette**, light/dark themes, keyboard navigation, and Tauri 2 native macOS `Overlay` titlebar + Menu Bar + tray.
  - **1-Click Setup**: `spider exec -- <cmd>` / `eval "$(spider env)"` automatic proxy & CA env injection for Node.js/Python/Go/Ruby/cURL, QR-code phone cert portal (`:9998`), USB Android ADB push/reverse, and 1-click macOS **iOS Simulator** CA install (`xcrun simctl`).

---

## Quick Start

### Option A: Download Desktop Installer (Zero Dependencies — Recommended)

Download the prebuilt installer from [**GitHub Releases**](https://github.com/yuqi-builder/Spider/releases/latest) — no Python, `uv`, or Rust required:

- **macOS (Apple Silicon)**: `Spider_1.1.1_aarch64.dmg`
- **Windows (x64)**: `Spider_1.1.1_x64-setup.exe`

> **macOS First Launch**: Since this open-source build is not yet notarized with an Apple Developer certificate, if macOS warns about an unidentified developer, run once:
> ```bash
> xattr -cr /Applications/Spider.app
> ```
> Then open `Spider.app`. It automatically launches the local proxy (`0.0.0.0:8888`, mobile-ready out of the box) and control server (`127.0.0.1:9999`), provides a native macOS Menu Bar + tray icon, hides to tray on close, and stops the daemon & restores system proxy on **Quit Spider**. Press `Cmd + R` / `F5` inside the window to reload.

### Option B: Run Instantly via `uvx` (No Clone) or From Source

With [`uv`](https://docs.astral.sh/uv/) installed, launch Spider directly without cloning:

```bash
uvx --from git+https://github.com/yuqi-builder/Spider.git spider start --open
```

Or install globally / develop from source (Python `3.11 – 3.13`):

```bash
git clone https://github.com/yuqi-builder/Spider.git
cd Spider
uv sync
uv tool install -e .
uv run spider start --open
```

To build the web console and standalone desktop app locally (requires Rust & Node.js):

```bash
cd web && npm install && npm run build && cd ..
uv run python scripts/build_sidecar.py
cd desktop && npm install && npx tauri build --bundles app,dmg
open src-tauri/target/release/bundle/macos/Spider.app
```

### Trust the Root CA Certificate (for HTTPS)

```bash
# Print CA cert path
spider cert path

# Install and trust on macOS (login keychain) or Windows (CurrentUser\Root)
spider cert install

# Or test directly with curl
curl -x http://127.0.0.1:8888 --cacert ~/.spider/certs/mitmproxy-ca-cert.pem https://httpbin.org/get
```

---

## Proxy Configuration (Desktop, Upstream VPN & Mobile)

### Coexisting with Clash / Mihomo / V2Ray / Corporate Proxy (Upstream Proxy)
Chain traffic as `App / System → Spider (:8888) → Clash / Corporate Proxy (:7890)` with zero conflict:
- **In Web UI / `Spider.app`**: Click **Spider ▾ → Upstream Proxy** (or **Settings...**), click **Detect Proxy** to auto-discover Clash/Surge/V2Ray/OS proxy, and **Save** (hot-applied immediately without restarting Spider).
- **Via CLI**:
  ```bash
  # Hot-chain running Spider to Clash / Mihomo (localhost/intranet auto-bypassed)
  spider settings set --upstream http://127.0.0.1:7890

  # Corporate proxy with Basic auth + custom bypass list
  spider settings set --upstream http://proxy.corp.local:8080 \
    --upstream-auth user:pass \
    --upstream-bypass localhost --upstream-bypass 127.0.0.1 --upstream-bypass '*.corp.local'

  # Disable upstream proxy (back to direct)
  spider settings set --upstream ""
  ```

### Shell / Test Scripts, Automatic Setup & System Proxy
```bash
# 1-click capture Node.js, Python, Go, Ruby, cURL, or pytest (auto-injects proxy + CA cert env vars)
spider exec -- curl https://httpbin.org/get
spider exec --session agent-a -- npm test

# Or inject into your current shell session
eval "$(spider env)"

# macOS / Windows system proxy
spider sysproxy on
spider sysproxy off

# macOS iOS Simulator 1-click CA cert install
spider cert install-ios-sim
```

### Physical Mobile Devices (iOS / Android)
In `Spider.app`, LAN listening (`0.0.0.0:8888`) is enabled by default. Open **Spider ▾ → Connect Phone & CA Cert...** (or macOS Menu Bar **Proxy → Connect Phone & CA Cert...**):
- **Over Wi-Fi**: Scan the QR code to open `http://<LAN_IP>:9998/` and download `spider-ca-cert.crt` (or visit `http://spider.cert` once proxied), then set manual Wi-Fi proxy to `<LAN_IP>:8888`.
- **Android over USB (no LAN exposure)**: Connect via USB with debugging enabled and click **Push Cert** / **USB Proxy ON** (`adb push` + `adb reverse`).
- *(Note: On iOS, enable full trust under Settings → General → About → Certificate Trust Settings. On Android 7+, third-party apps ignore user CAs unless your debug build includes `<certificates src="user" />` in `network_security_config.xml`.)*

---

## CLI Cheat Sheet

> `--json` and `--table` can be placed either before or after subcommands (e.g. `spider status --json`).

```bash
# ── Lifecycle & Settings
spider start [--port 8888] [--ui-port 9999] [--listen-host 0.0.0.0] [--upstream http://127.0.0.1:7890] [--open]
spider stop
spider status --json
spider record on | off
spider settings show --json
spider settings set --upstream http://127.0.0.1:7890 --ssl-passthrough '*.apple.com' --exclude-static
spider session list | use <name>

# ── Flow Inspection, Compose, Diff, Replay, Codegen & OpenAPI
spider flows list [--host H] [--method M] [--path GLOB] [--status 2xx|500] [--mocked] [--ws] [--session S] [--limit 20] --json
spider flows show <flow_id> [--headers] [--body] [--shape] [--path '.data.vip'] [--side req|resp|both] --json
spider flows compose https://httpbin.org/post -X POST --body-json '{"hi":1}' --json
spider flows compose --curl "curl -X GET https://httpbin.org/get" --json
spider flows diff <flow_a> <flow_b> --json
spider flows replay <flow_id> [--url ...] [-H 'K: V'] [--body '...'] --json
spider flows curl <flow_id>
spider flows codegen <flow_id> --lang python_httpx
spider flows export-openapi -o api.yaml [--host H]
spider flows ws <flow_id> --json
spider flows export out.har [--host H]
spider flows import in.har [--session S]
spider flows watch [filters...]
spider flows wait --match 'POST */api/order' --timeout 15 --json
spider flows clear

# ── Interactive Breakpoints & Programmable Python Scripts
spider bp add 'POST */api/checkout' --request --response
spider bp pending --json
spider bp resolve p1 --action continue --body-json '{"patched":true}'
spider script add '*://api.example.com/*' --file ./hook.py --name my-hook
spider script logs --limit 50

# ── Timeline Marks, Baselines & Declarative Assertions
spider mark add before-checkout
spider baseline record --group checkout --since before-checkout
spider expect --match 'POST */api/order' --since before-checkout --status 2xx --resp-json '.code=0' --json

# ── Mock, Rewrite, Map Remote, Map Local & WebSocket Rules
# 1. Replace response (with --group and --disabled for multi-case suites)
spider mock add 'POST */api/v1/order' --body-json '{"code":0,"order_id":"ord_123"}' \
  --group orderSuite --disabled --ttl 30m --json

# 2. Patch live JSON response without replacing untouched fields
spider mock add 'GET */api/v1/user/*' --patch '.data.vip = true' --patch 'del(.data.ads)' --times 1 --json

# 3. Rewrite upstream request headers / query / JSON body (with request body matching)
spider mock add 'POST */graphql' --match-body-json '.operationName=GetUser' \
  --req-header 'X-Canary: 1' --req-patch '.variables.debug = true' --json

# 4. Map Remote (forward to another server)
spider mock add 'GET *://api.prod.com/v1/*' --map-remote http://127.0.0.1:3000 --strip-prefix /v1 --json

# 5. Map Local (serve a live local file or directory, with optional fallback to upstream)
spider mock add 'GET */api/config' --map-local ./mock/config.json -H 'Access-Control-Allow-Origin: *' --json
spider mock add 'GET *://cdn.example.com/static/*' --map-local ./dist --strip-prefix /static --fallback-to-remote --json

# 6. WebSocket frame mock
spider mock add '*/ws/chat' --ws-mode patch --ws-direction server --ws-contains hello --patch '.text = "mocked"' --json

# 7. Simulate HTTP errors or network faults
spider mock add 'POST */api/v1/pay' --status 500 --body-json '{"msg":"mock error"}' --delay 500 --json
spider mock add 'GET */api/v1/slow' --fault delay --delay 2000 --json

# 8. Exclusively activate one rule, update in place, or generate from a flow
spider mock solo m1 --json
spider mock wait m1 --timeout 10 --json
spider mock update m1 --priority 10 --ttl 1h --json
spider mock from-flow f1 --patch '.data.balance = 999' --json

# 9. Bulk manage & YAML import/export
spider mock list [--group orderSuite] [--status active] --json
spider mock show m1 --json
spider mock hits m1 --json
spider mock enable m1 m2
spider mock disable --all
spider mock rm --group orderSuite
spider mock schema
spider mock load examples/rules.yaml --group demo --disabled --json
spider mock dump -o my-rules.yaml [--group demo]
```

---

## Control HTTP API

Listens on `http://127.0.0.1:9999` with header `Authorization: Bearer <~/.spider/token>`:

| Method | Path | Description |
|---|---|---|
| `GET` | `/api/v1/status` | Daemon status, ports, upstream proxy, flow & active rule counts |
| `POST` | `/api/v1/shutdown` | Graceful daemon shutdown |
| `GET / PATCH` | `/api/v1/settings` | Read/update upstream proxy, recording, SSL pass-through, filters, `max_flows`, redaction |
| `GET` | `/api/v1/sessions` | List active and captured session names |
| `GET / POST / DELETE` | `/api/v1/marks` | Manage timeline marks |
| `GET / POST / DELETE` | `/api/v1/baseline` | Record, list, or clear API baselines |
| `POST` | `/api/v1/assert` | Run declarative assertions against captured flows |
| `GET / DELETE` | `/api/v1/flows` | Filtered flow list or clear flows |
| `GET` | `/api/v1/flows/{id}` | Flow detail (`path` extraction, `shape`, `max_bytes`, SSE events) |
| `GET` | `/api/v1/flows/diff` | Structural & field diff between two flows |
| `POST` | `/api/v1/flows/{id}/replay` | Replay or edit-and-replay a flow through Spider |
| `POST` | `/api/v1/flows/compose`, `/parse-curl` | Compose a new request (or parse a cURL command) |
| `GET` | `/api/v1/flows/{id}/curl`, `/codegen` | Generate cURL or 10-language client code snippets |
| `GET` | `/api/v1/flows/export.openapi` | Export captured flows as OpenAPI 3.0.3 YAML/JSON |
| `GET / POST / PATCH / DELETE` | `/api/v1/breakpoints`, `/breakpoints/pending/*` | Manage interactive breakpoint rules and resolve paused flows |
| `GET / POST / PATCH / DELETE` | `/api/v1/scripts`, `/scripts/logs`, `/scripts/templates` | Manage hot-reloaded Python scripts and stream console logs |
| `GET` | `/api/v1/flows/{id}/ws` | List captured WebSocket frames for a flow |
| `GET / POST` | `/api/v1/flows/export.har`, `/import.har` | Export or import HAR 1.2 archives |
| `GET` | `/api/v1/flows/stream` | SSE stream for live flows, WS frames, and rule updates |
| `POST` | `/api/v1/flows/wait` | Block until a matching flow or specific `rule` hits |
| `GET / POST / DELETE` | `/api/v1/rules` | List, create, or clear rules (`map_local`, `map_remote`, `rewrite`, `ws_mock`, etc.) |
| `POST` | `/api/v1/rules/batch` | Single-call bulk `create` / `enable` / `disable` / `delete` |
| `GET / POST` | `/api/v1/rules/export.yaml`, `/import.yaml` | Export or import rules in YAML format |
| `POST` | `/api/v1/rules/{id}/solo` | Enable one rule exclusively and disable competing rules |
| `GET / PATCH / DELETE` | `/api/v1/rules/{id}` | Inspect, update, toggle, or delete a rule |
| `GET` | `/api/v1/setup`, `/setup/qr`, `/setup/detect-upstream` | LAN IP, sysproxy, cert portal QR, ADB devices, auto-detect existing upstream proxy |
| `POST` | `/api/v1/setup/sysproxy`, `/lan`, `/cert-install` | Toggle system proxy, hot-rebind LAN (`0.0.0.0` ↔ `127.0.0.1`), install CA cert |
| `POST` | `/api/v1/setup/adb/push-cert`, `/reverse` | Push CA cert or toggle USB reverse proxy on Android via ADB |
| `POST` | `/api/v1/fs/pick`, `/api/v1/fs/stat` | Localhost-only OS native file/folder picker & path stat for Map Local |

---

## Storage & Rule Lifecycle

Runtime data is stored under `~/.spider/` (override with `SPIDER_HOME`):

```text
~/.spider/
  spider.db          # SQLite database (flows, rules, ws_messages, marks, baselines)
  settings.json      # Persisted runtime settings (upstream proxy, recording, LAN, filters, SSL pass-through)
  bodies/            # Offloaded request/response bodies > 64KB
  certs/             # mitmproxy root CA certificate
  token              # Control API bearer token
  daemon.pid / .log  # Daemon PID and logs
```

Rules persist in `spider.db` across restarts, with a default `30m` TTL (`--ttl 0` for permanent). Expired (`expired`) or hit-exhausted (`exhausted`) rules stop intercepting traffic while remaining inspectable for debugging.

---

## Project Structure & Development

```text
Spider/
  docs/
    DESIGN.md             # Design document
    assets/               # README screenshots & MCP workflow GIF
  skills/spider/SKILL.md  # Official Agent skill definition (Claude Code / Codex / Cursor)
  examples/rules.yaml     # Sample YAML mock rules
  web/                    # Modern React + TypeScript + Tailwind + CodeMirror 6 console source
  desktop/                # Tauri 2 desktop shell (macOS Overlay titlebar, menu bar, tray, daemon lifecycle)
  src/spider/
    daemon/               # mitmproxy addon, rules, breakpoints, Python scripts, codegen, OpenAPI, SQLite, API, setup
    cli/                  # Typer CLI & HTTP API client
    mcp/                  # stdio MCP server (45+ tools)
    sysproxy/             # macOS & Windows system proxy helpers
    static/               # Built Vite static assets (bundled directly in Python package & sidecar)
  tests/
    unit/                 # Patch, rules, analysis, codegen, OpenAPI, settings, Map Local & Windows tests
    e2e/                  # Real daemon + CLI + Breakpoints + Python Scripts + WS + SSE + Upstream + MCP E2E tests
```

Run tests and linter:

```bash
uv run pytest -v
uv run ruff check src tests
```
