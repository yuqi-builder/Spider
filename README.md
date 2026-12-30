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
<summary>Exposed MCP Tools (30+) & Read-Only Resources</summary>

- **Flows & Assertions**: `spider_status`, `flows_list`, `flows_show`, `flows_wait`, `flows_diff`, `flows_replay`, `flows_curl`, `flows_ws_messages`, `flows_assert`, `flows_clear`
- **Mock / Rewrite / Map Rules**: `mock_add`, `mock_show`, `mock_update`, `mock_from_flow`, `mock_list`, `mock_solo`, `mock_wait`, `mock_hits`, `mock_toggle`, `mock_remove`, `mock_batch`, `mock_load_yaml`, `mock_dump_yaml`
- **Marks, Baselines & Settings**: `mark_create`, `mark_list`, `mark_delete`, `baseline_record`, `baseline_list`, `baseline_clear`, `settings_get`, `settings_update`
- **Resources**: `spider://status`, `spider://rules/active`, `spider://schema/yaml`
- **CLI Self-Discovery** (if not using MCP): run `spider --help --json` or `spider mock schema --json`

</details>

---

## Key Features

- **HTTP / HTTPS / WebSocket / SSE Interception**:
  - Local MITM proxy (default `:8888`) recording flows in SQLite with large bodies (>64KB) offloaded to disk and automatic retention pruning (`max_flows`).
  - Live **WebSocket** bidirectional frame capture & inspection, plus automatic **SSE (`text/event-stream`)** event parsing.
  - **Upstream Proxy Chaining**: Chain Spider directly to **Clash / Mihomo / V2Ray / Surge / corporate HTTP/HTTPS proxies** with one-click **Detect Proxy**, optional Basic auth, self-loop protection, and host bypass (`localhost`, `127.0.0.1`, `*.local`) — leave Spider running alongside your VPN every day without conflicts.
  - **Runtime Controls**: `Recording` toggle (pause capture while keeping mock rules active), **SSL Pass-through** (`ignore_hosts`), host/path include & exclude filters, static-asset exclusion, multi-session isolation (`X-Spider-Session` / `Proxy-Authorization`), and automatic secret redaction.
- **Full-Featured Mock, Rewrite & Mapping Engine (8 Actions)**:
  - `replace` (full response override), `patch` (jq-style JSON field updates / `del()` / RFC 7386 Merge Patch on live responses), `error` (HTTP/business errors), `fault` (`delay` / `timeout` / `reset`), `rewrite` (modify upstream request headers, query params, JSON body, or response), `map_remote` (forward traffic to another upstream), `map_local` (serve a live local file or directory with auto MIME, `strip_prefix`, `index.html`, optional `fallback_to_remote`, and path-traversal protection), and `ws_mock` (replace / patch / drop WebSocket frames).
  - Rich matching: URL globs & regex (`re:` / `--url-regex`), query/header matching, and request body matching (`body_contains` / `body_json`).
  - Safe multi-case workflows: `times`, `ttl` (default `30m`), `priority`, `--group`, `--session`, `--disabled`, `spider mock solo <id>`, `spider mock wait <id>`, and YAML batch load/dump.
- **Debugging, Diff, Replay & Agent Verification**:
  - **Flow Diff** (`flows diff`), **Replay / Edit & Replay** (`flows replay`), **cURL export** (`flows curl`), **HAR 1.2** import/export, and JSON **`--shape`** schema summaries.
  - **Declarative Assertions & Baselines**: `spider expect` (exits with code `5` on failure), timeline markers (`spider mark`), and regression baselines (`spider baseline`).
- **Redesigned Web Console (`http://127.0.0.1:9999`) & Tauri 2 Desktop App (`Spider.app`)**:
  - **Dual-Pane ChatGPT/Codex-Style UI**: High-contrast light default with dark theme toggle, collapsible sidebar, **Tree** / **Seq** views with live green arrival highlights, Headers above Body, full un-truncated JSON tree & raw view.
  - **Right-Click Request Menu**: `Mock This Request`, `Map Local...`, `Replay`, `Edit & Replay...`, `Copy as cURL`, `Diff with...`, and `Copy URL`.
  - **Native File & Folder Picker**: Map Local supports native OS **Choose File...** / **Choose Folder...** with live path status; body & payload editors include **Load File...** and **Format JSON**.
  - **Out-of-the-Box Phone Connection**: Desktop app listens on `0.0.0.0:8888` by default with hot LAN socket rebind (`127.0.0.1` ↔ `0.0.0.0`), QR-code CA cert portal (`:9998`), and USB Android ADB cert push / reverse proxy.
  - **Native Desktop Shell (`desktop/`)**: Tauri 2 app with macOS native Menu Bar (`Spider / Edit / Proxy / Rules / View`), tray menu, macOS & Windows system proxy / CA cert helpers, and automatic cleanup on quit.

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

To build the standalone desktop app locally (requires Rust & Node.js):

```bash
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

### Shell / Test Scripts & System Proxy
```bash
export HTTP_PROXY=http://127.0.0.1:8888
export HTTPS_PROXY=http://127.0.0.1:8888

# macOS / Windows system proxy
spider sysproxy on
spider sysproxy off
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

# ── Flow Inspection, Diff, Replay, Export & Assertions
spider flows list [--host H] [--method M] [--path GLOB] [--status 2xx|500] [--mocked] [--ws] [--session S] [--limit 20] --json
spider flows show <flow_id> [--headers] [--body] [--shape] [--path '.data.vip'] [--side req|resp|both] --json
spider flows diff <flow_a> <flow_b> --json
spider flows replay <flow_id> [--url ...] [-H 'K: V'] [--body '...'] --json
spider flows curl <flow_id>
spider flows ws <flow_id> --json
spider flows export out.har [--host H]
spider flows import in.har [--session S]
spider flows watch [filters...]
spider flows wait --match 'POST */api/order' --timeout 15 --json
spider flows clear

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
| `GET` | `/api/v1/flows/{id}/curl` | Generate cURL command for a flow |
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
  examples/rules.yaml     # Sample YAML mock rules
  desktop/                # Tauri 2 desktop shell (native menu bar, tray, daemon lifecycle)
  src/spider/
    daemon/               # mitmproxy addon, rule engine, patch, analysis, settings, SQLite, Control API, setup
    cli/                  # Typer CLI & HTTP API client
    mcp/                  # stdio MCP server
    sysproxy/             # macOS & Windows system proxy helpers
    static/               # Built-in Web UI (ChatGPT/Codex light/dark console, Map Local picker)
  tests/
    unit/                 # Patch, rule engine, analysis, Map Local, upstream proxy, settings & Windows tests
    e2e/                  # Local upstream + daemon + CLI + WS + SSE + Map Local + Upstream Proxy + MCP E2E tests
```

Run tests and linter:

```bash
uv run pytest -v
uv run ruff check src tests
```
