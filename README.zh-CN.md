# Spider

[English](README.md) | **简体中文**

**面向 AI Agent 的可编程网络拦截与 Mock 代理（内置可视化 Web 控制台与 Tauri 2 桌面客户端）。**

Spider 基于 `mitmproxy` + `Starlette` + `SQLite` 单进程构建，让 AI Agent 能够通过 **CLI / HTTP API / MCP** 精准拦截、改写、映射、Mock、对比、回放并断言 HTTP / HTTPS / WebSocket 流量，同时为开发者提供简洁直观的双栏可视化控制台——支持**上游代理串联（与 Clash / 梯子 / 公司代理和平共处）**与手机即开即连。

![Spider 新版双栏界面](docs/assets/spider-ui.png)

### 30 秒看懂核心工作流（Agent 通过 MCP 改字段 → 触发请求 → 断言通过）

![Spider MCP 实战演示](docs/assets/spider-mcp-demo.gif)

---

## 10 秒接入 AI Agent（`uvx` 零克隆，复制即用）

先打开 `Spider.app`（或执行 `uvx --from git+https://github.com/yuqi-builder/Spider.git spider start --open`），再把对应配置粘进你的 Agent 即可：

### Claude Code
```bash
claude mcp add spider -- uvx --from git+https://github.com/yuqi-builder/Spider.git spider-mcp
```

### OpenAI Codex CLI
```bash
codex mcp add spider -- uvx --from git+https://github.com/yuqi-builder/Spider.git spider-mcp
```
或写入 `~/.codex/config.toml`：
```toml
[mcp_servers.spider]
command = "uvx"
args = ["--from", "git+https://github.com/yuqi-builder/Spider.git", "spider-mcp"]
```

### Cursor
写入项目 `.cursor/mcp.json` 或全局 `~/.cursor/mcp.json`：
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
<summary>查看已暴露的 20 个高内聚 MCP 工具（支持无感冷启动自启）与只读资源</summary>

> 首次调用任意 MCP 工具时，如 Spider 守护进程尚未启动，`spider-mcp` 会**自动在后台无头拉起**（传 `--no-auto-start` 可关闭）。

- **守护进程、环境与配置**：`spider_daemon`（`status` / `start` / `stop` / `setup` 含 `exec_env` / `detect_upstream` / `sysproxy` / `lan` / `cert_install` / `ios_sim_cert` / `adb_reverse`）、`spider_settings`（`get` / `update`）
- **流量、全文搜索、构造与导出**：`flows_list`（支持 `body_q` / `header_q` / `llm_only`）、`flows_show`（支持 `shape` / `path` 及 LLM 聚合对话）、`flows_wait`、`flows_diff`、`flows_replay`、`flows_compose`、`flows_codegen`、`flows_export`（OpenAPI 3.0 与 HAR 导入导出）、`flows_ws_messages`、`flows_assert`、`flows_clear`
- **Mock 规则与 LLM VCR**：`mock_add`（8 种动作 + `from_flow_id` + `vcr=True`）、`mock_list`、`mock_manage`（`update` / `toggle` / `solo` / `remove` / `hits` / `wait` / `batch_*` / `load_yaml` / `dump_yaml`）
- **标记、基线、断点与 Python 脚本**：`spider_mark`、`spider_baseline`、`spider_breakpoint`、`spider_script`
- **只读资源与官方 Skill**：`spider://status`、`spider://rules/active`、`spider://schema/yaml`，以及 [skills/spider/SKILL.md](skills/spider/SKILL.md)
- **CLI 自发现**（不用 MCP 时）：执行 `spider --help --json` 或 `spider mock schema --json`

</details>

---

## 核心特性

- **多协议抓包与网络治理**：
  - 本地 MITM 代理（默认 `:8888`），捕获 HTTP/1.1、HTTP/2、HTTPS、**WebSocket** 双向帧与 **SSE（`text/event-stream`）** 流式事件，元数据落盘 SQLite，大包体（>64KB）自动转存文件并按 `max_flows` 清理。
  - **多模式代理引擎**：支持 **无代理透明抓包（Local Capture）**（基于 `mitmproxy local`，捕获忽略系统代理的应用/命令行）、**SOCKS5 代理监听**与 **Reverse Proxy 反向代理**，均支持运行时热切换。
  - **上游代理串联（Upstream Proxy）**：串联 **Clash / Mihomo / V2Ray / Surge / 公司 HTTP(S) 代理**，一键 **Detect Proxy** 自动探测、Basic 鉴权、防自环校验与本机/内网直连白名单。
  - **高级网络治理与安全**：**No Caching 一键禁缓存**、**DNS Spoofing 域名劫持**（保留原 `Host` 与 TLS SNI）、**Network Conditions 弱网节流与丢包模拟**（`4G`/`3G`/`Slow 3G`/`Poor Wi-Fi`/`EDGE`/自定义）、**局域网 Access Control（IP 白/黑名单）**、**SSL Pass-through**、域名/路径/静态资源过滤、**mTLS 客户端证书**、**TLS Key Logging（`SSLKEYLOGFILE`）**、多 Session 并发隔离与敏感字段自动脱敏。
- **交互式断点与可编程 Python 脚本引擎**：
  - **交互式 Breakpoint**：按规则实时暂停请求和/或响应，在 Web UI（内置 CodeMirror 编辑器）或无头 CLI（`spider bp`）/ MCP（`breakpoint_pending` / `breakpoint_resolve`）中直接修改 Method/URL/状态码/Headers/Body 后放行（`Apply & Execute` / `Continue Original` / `Abort 503` / `Drop`）。
  - **可编程 Python 脚本（Scripts）**：支持 `on_request(flow, ctx)`、`on_response(flow, ctx)`、`on_ws(msg, flow, ctx)`，内置异步 `ctx.http`、跨请求共享状态 `ctx.shared`、5 个开箱模板、保存即热重载与实时 SSE Console 日志输出（`ctx.log` / `print`）。
- **8 种声明式 Mock / 改写 / 映射规则动作**：
  - `replace`、`patch`（JSON 路径补丁 / `del()` / RFC 7386 Merge Patch）、`error`、`fault`（延迟 / 超时 / 断连）、`rewrite`、`map_remote`、`map_local`（本地文件或目录，支持热生效、自动 MIME、`strip_prefix`、`index.html`、`fallback_to_remote`、路径穿越防护与原生文件/目录选择框）、`ws_mock`。
  - 支持 URL 通配符与正则、Query/Header/请求体 JSON 匹配，以及 `times`、`ttl`、`priority`、`--group`、`--session`、`solo`、`wait` 与 YAML 批量导入导出。
- **请求构造、多语言代码生成、OpenAPI 3.0 与声明式断言**：
  - **Compose & cURL 导入**：从零构造发送请求，或粘贴 cURL 一键解析回填。
  - **10 语言 Code Generator**：将任意抓包流量一键生成为 `cURL`、`Python (httpx / requests)`、`JavaScript (fetch)`、`Node.js (axios)`、`Go`、`Swift`、`Kotlin`、`Rust`、`Raw HTTP`。
  - **OpenAPI 3.0.3 与 HAR 1.2**：自动归一化路径参数并推断 JSON Schema 导出 OpenAPI 3.0 YAML/JSON；支持 HAR 1.2 导入导出、**Flow Diff**、**Replay / Edit & Replay**、JSON **`--shape`** 摘要。
  - **声明式断言与基线去噪**：`spider expect`（失败退出码 `5`）、时间点标记 `spider mark`、背景噪音基线 `spider baseline`。
- **LLM / AI 流量专享解析器与一键 VCR Mock**：
  - 自动识别 **OpenAI（Chat Completions / Responses）**、**Anthropic Messages**、**Google Gemini**、**DeepSeek**、**Ollama** 等大模型接口，自动拼装流式 SSE 分片为清晰的 **System / User / Assistant / Thinking / Tool Calls** 对话视图，并统计 **Token 用量与估算成本**。
  - **一键 LLM VCR 回放（`spider mock vcr <id>` / `Save VCR Mock`）**：将任意抓到的 LLM JSON 或 SSE 流式响应保存为确定性回放规则，让 AI 应用与 Agent 自动化测试 0 费用、毫秒级返回。
- **全局 Body / Header 全文搜索**：
  - 支持在 Web UI、CLI（`--body-q` / `--header-q`）和 MCP 中按关键词或 `re:` 正则检索所有请求/响应正文与请求头，直接返回命中上下文摘要。
- **全新三段式桌面控制台（`web/` + Tauri 2 `Spider.app`）**：
  - 基于 **React + TypeScript + Tailwind + CodeMirror 6 + TanStack Virtual** 重构：左侧域名树过滤、中间虚拟滚动高密度请求表 + 多维组合筛选栏、右侧/底部 **Request 与 Response 同屏双栏对照**。
  - **专享协议检查器**：独立 **Headers**、**Query**、**Cookies**、**Multipart Form-Data**、**GraphQL**（自动提取 OperationName 并格式化 Query/Variables）、**SSE**、**JSON Tree**、实时 **JSONPath** 筛选、**Shape**、**WebSocket**、**Raw** 视图。
  - **效率工具**：划词自动浮现 **Quick Preview**（即时解码 JWT / Base64 / URL 编码 / Unix 时间戳 / JSON）、**`⌘K` 全局命令面板**、浅/暗双主题、键盘导航、以及 Tauri 2 macOS 原生 `Overlay` 通栏可拖动标题栏 + 原生菜单栏与托盘。
  - **一键环境接入**：`spider exec -- <cmd>` / `eval "$(spider env)"` 一键注入 Node.js/Python/Go/Ruby/cURL 代理与 CA 证书环境变量；内置扫码下证门户（`:9998`）、USB Android ADB 推证与反向代理、以及 macOS **iOS 模拟器一键装证**（`xcrun simctl`）。

---

## 快速开始

### 方式 A：直接下载桌面安装包（零依赖，开箱即用，推荐）

前往 [**GitHub Releases**](https://github.com/yuqi-builder/Spider/releases/latest) 直接下载对应平台安装包，**无需安装 Python / `uv` / Rust**：

- **macOS (Apple Silicon)**：`Spider_1.1.1_aarch64.dmg`
- **Windows (x64)**：`Spider_1.1.1_x64-setup.exe`

> **macOS 首次打开提示**：由于当前开源版本尚未使用 Apple Developer 证书公证，如系统提示“无法验证开发者”或“文件已损坏”，在终端执行一次即可：
> ```bash
> xattr -cr /Applications/Spider.app
> ```
> 打开 `Spider.app` 后会自动拉起代理（默认 `0.0.0.0:8888`，手机即开即连）与控制面板（`127.0.0.1:9999`）；支持 macOS 顶部原生菜单栏与右上角托盘常驻，退出时自动清理代理并恢复系统代理。窗口内支持 `Cmd + R` / `F5` 刷新。

### 方式 B：用 `uvx` 零克隆直跑或从源码运行

已安装 [`uv`](https://docs.astral.sh/uv/) 时，一行直接启动：

```bash
uvx --from git+https://github.com/yuqi-builder/Spider.git spider start --open
```

或从源码安装到本地（Python `3.11 ~ 3.13`）：

```bash
git clone https://github.com/yuqi-builder/Spider.git
cd Spider
uv sync
uv tool install -e .
uv run spider start --open
```

如需在本地自行构建前端与独立版桌面客户端（需 Rust 与 Node.js）：

```bash
cd web && npm install && npm run build && cd ..
uv run python scripts/build_sidecar.py
cd desktop && npm install && npx tauri build --bundles app,dmg
open src-tauri/target/release/bundle/macos/Spider.app
```

### 信任 HTTPS 根证书

```bash
# 查看证书路径
spider cert path

# 一键安装并信任根证书（支持 macOS 登录钥匙串 / Windows CurrentUser\Root）
spider cert install

# 或在 curl 中直接指定证书验证
curl -x http://127.0.0.1:8888 --cacert ~/.spider/certs/mitmproxy-ca-cert.pem https://httpbin.org/get
```

---

## 配置代理（本机、梯子/公司代理串联、手机真机）

### 与 Clash / Mihomo / V2Ray / 公司代理共存（Upstream Proxy）
将流量串联为 `本机/手机 → Spider (:8888) → Clash / 公司代理 (:7890)`，开着抓包同时正常翻墙/访问内网：
- **在 Web UI / `Spider.app` 中**：点击左上角 **Spider ▾ → Upstream Proxy**（或 **Settings...**），点击 **Detect Proxy** 自动识别当前 Clash / Surge / V2Ray / 系统代理，点 **Save Settings** 立即热生效（无需重启 Spider）。
- **通过 CLI**：
  ```bash
  # 热开启上游代理（localhost 与本机地址默认自动直连不走梯子）
  spider settings set --upstream http://127.0.0.1:7890

  # 公司代理带 Basic 鉴权 + 自定义直连域名
  spider settings set --upstream http://proxy.corp.local:8080 \
    --upstream-auth user:pass \
    --upstream-bypass localhost --upstream-bypass 127.0.0.1 --upstream-bypass '*.corp.local'

  # 关闭上游代理（恢复直连）
  spider settings set --upstream ""
  ```

### 本机命令行一键注入 & 系统代理 & iOS 模拟器
```bash
# 一键捕获 Node.js / Python / Go / Ruby / cURL / pytest 流量（自动注入代理与 CA 证书环境变量）
spider exec -- curl https://httpbin.org/get
spider exec --session agent-a -- npm test

# 或直接注入当前 Shell 会话
eval "$(spider env)"

# macOS / Windows 系统代理
spider sysproxy on
spider sysproxy off

# macOS 一键给已启动的 iOS 模拟器安装 CA 证书
spider cert install-ios-sim
```

### 手机真机代理（Android / iOS）
`Spider.app` 启动即默认开启局域网监听（`0.0.0.0:8888`），点击左上角 **Spider ▾ → Connect Phone & CA Cert...**（或顶部菜单栏 **Proxy → Connect Phone & CA Cert...**）：
- **无线 Wi-Fi 方式**：手机直接扫描二维码访问 `http://<电脑局域网IP>:9998/` 下载 `.crt` 证书（或配好代理后访问 `http://spider.cert`），然后在手机 Wi-Fi 详情设置手动代理 `<电脑局域网IP>:8888`。
- **Android USB 方式（无需暴露局域网）**：插上 USB 并开启调试，在弹窗的 ADB 设备栏点 **推送证书** 与 **USB 代理 ON**（自动执行 `adb push` 与 `adb reverse`）。
- *(注：iOS 装完描述文件后需在「设置 → 通用 → 关于本机 → 证书信任设置」开启完全信任；Android 7.0+ 普通第三方 App 默认不信任用户 CA，需在 Debug 包的 `network_security_config.xml` 中允许 `<certificates src="user" />`。)*

---

## CLI 常用命令

> `--json` / `--table` 可放在子命令前或后（例如 `spider status --json` 与 `spider --json status` 等效）。

```bash
# ── 生命周期与全局配置
spider start [--port 8888] [--ui-port 9999] [--listen-host 0.0.0.0] [--upstream http://127.0.0.1:7890] [--open]
spider stop
spider status --json
spider record on | off
spider settings show --json
spider settings set --upstream http://127.0.0.1:7890 --ssl-passthrough '*.apple.com' --exclude-static
spider session list | use <name>

# ── 流量查询、构造、对比、回放、代码生成、OpenAPI 与等待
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

# ── 交互式断点与可编程 Python 脚本
spider bp add 'POST */api/checkout' --request --response
spider bp pending --json
spider bp resolve p1 --action continue --body-json '{"patched":true}'
spider script add '*://api.example.com/*' --file ./hook.py --name my-hook
spider script logs --limit 50

# ── 时间点标记、基线与声明式断言
spider mark add before-checkout
spider baseline record --group checkout --since before-checkout
spider expect --match 'POST */api/order' --since before-checkout --status 2xx --resp-json '.code=0' --json

# ── Mock / 改写 / 远程映射 / 本地映射 / WebSocket 规则
# 1. 整体替换响应（支持 --group 分组、--disabled 创建即禁用）
spider mock add 'POST */api/v1/order' --body-json '{"code":0,"order_id":"ord_123"}' \
  --group orderSuite --disabled --ttl 30m --json

# 2. 在真实 JSON 响应上打补丁
spider mock add 'GET */api/v1/user/*' --patch '.data.vip = true' --patch 'del(.data.ads)' --times 1 --json

# 3. 改写上游请求（支持按请求体 JSON 字段精准匹配）
spider mock add 'POST */graphql' --match-body-json '.operationName=GetUser' \
  --req-header 'X-Canary: 1' --req-patch '.variables.debug = true' --json

# 4. Map Remote（转发到另一台服务）
spider mock add 'GET *://api.prod.com/v1/*' --map-remote http://127.0.0.1:3000 --strip-prefix /v1 --json

# 5. Map Local（映射到本地文件或目录，改完刷新即生效）
spider mock add 'GET */api/config' --map-local ./mock/config.json -H 'Access-Control-Allow-Origin: *' --json
spider mock add 'GET *://cdn.example.com/static/*' --map-local ./dist --strip-prefix /static --fallback-to-remote --json

# 6. WebSocket 帧 Mock
spider mock add '*/ws/chat' --ws-mode patch --ws-direction server --ws-contains hello --patch '.text = "mocked"' --json

# 7. 模拟错误或网络故障
spider mock add 'POST */api/v1/pay' --status 500 --body-json '{"msg":"mock error"}' --delay 500 --json
spider mock add 'GET */api/v1/slow' --fault delay --delay 2000 --json

# 8. 独占切换、原地更新、从已有流量生成
spider mock solo m1 --json
spider mock wait m1 --timeout 10 --json
spider mock update m1 --priority 10 --ttl 1h --json
spider mock from-flow f1 --patch '.data.balance = 999' --json

# 9. 批量管理 & YAML 导入导出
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

## 控制 HTTP API 速查

默认监听 `http://127.0.0.1:9999`，请求头携带 `Authorization: Bearer <~/.spider/token>`：

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/api/v1/status` | 守护进程状态、端口、上游代理、流量与规则统计 |
| `POST` | `/api/v1/shutdown` | 优雅关闭守护进程 |
| `GET / PATCH` | `/api/v1/settings` | 读写上游代理、录制开关、SSL 透传、过滤规则、`max_flows`、脱敏配置 |
| `GET` | `/api/v1/sessions` | 获取会话列表 |
| `GET / POST / DELETE` | `/api/v1/marks` | 管理时间点标记 |
| `GET / POST / DELETE` | `/api/v1/baseline` | 记录、查询或清理接口基线 |
| `POST` | `/api/v1/assert` | 对捕获流量执行声明式断言 |
| `GET / DELETE` | `/api/v1/flows` | 流量过滤查询或清空 |
| `GET` | `/api/v1/flows/{id}` | 单条流量详情（支持 `path`、`shape`、`max_bytes`、SSE 事件解析） |
| `GET` | `/api/v1/flows/diff` | 对比两条流量的结构与字段差异 |
| `POST` | `/api/v1/flows/{id}/replay` | 原样重放或编辑后重放指定流量 |
| `POST` | `/api/v1/flows/compose`, `/parse-curl` | 从零构造发送请求或解析粘贴的 cURL 命令 |
| `GET` | `/api/v1/flows/{id}/curl`, `/codegen` | 生成 cURL 或 10 种编程语言客户端代码 |
| `GET` | `/api/v1/flows/export.openapi` | 从捕获流量自动推断并导出 OpenAPI 3.0.3 YAML/JSON |
| `GET / POST / PATCH / DELETE` | `/api/v1/breakpoints`, `/breakpoints/pending/*` | 管理交互式断点规则与放行/编辑暂停中的流量 |
| `GET / POST / PATCH / DELETE` | `/api/v1/scripts`, `/scripts/logs`, `/scripts/templates` | 管理热重载 Python 脚本与读取控制台日志 |
| `GET` | `/api/v1/flows/{id}/ws` | 查询 WebSocket 帧消息 |
| `GET / POST` | `/api/v1/flows/export.har`, `/import.har` | 导出或导入 HAR 1.2 文件 |
| `GET` | `/api/v1/flows/stream` | SSE 实时流量、WS 帧与规则事件流 |
| `POST` | `/api/v1/flows/wait` | 阻塞等待匹配流量或指定 `rule` 命中 |
| `GET / POST / DELETE` | `/api/v1/rules` | 规则列表、创建（支持 `map_local`/`map_remote`/`rewrite`/`ws_mock` 等）或清理 |
| `POST` | `/api/v1/rules/batch` | 单次请求批量 `create` / `enable` / `disable` / `delete` |
| `GET / POST` | `/api/v1/rules/export.yaml`, `/import.yaml` | 导出或导入 YAML 规则 |
| `POST` | `/api/v1/rules/{id}/solo` | 独占启用单条规则并禁用同组/同 URL 规则 |
| `GET / PATCH / DELETE` | `/api/v1/rules/{id}` | 查看、更新、启停或删除单条规则 |
| `GET` | `/api/v1/setup`, `/setup/qr`, `/setup/detect-upstream` | 局域网 IP、系统代理、二维码、ADB 设备、自动探测上游代理 |
| `POST` | `/api/v1/setup/sysproxy`, `/lan`, `/cert-install` | 开关系统代理、热切换局域网监听（`0.0.0.0` ↔ `127.0.0.1`）、安装本机 CA 证书 |
| `POST` | `/api/v1/setup/adb/push-cert`, `/reverse` | 通过 ADB 向 Android 设备推送证书或开关 USB 反向代理 |
| `POST` | `/api/v1/fs/pick`, `/api/v1/fs/stat` | 仅限本机的原生文件/目录选择框与路径状态探测（供 Map Local 使用） |

---

## 数据存储与规则生命周期

本地运行数据默认保存在 `~/.spider/`（可通过 `SPIDER_HOME` 环境变量修改）：

```text
~/.spider/
  spider.db          # SQLite 数据库（flows、rules、ws_messages、marks、baselines）
  settings.json      # 持久化配置（上游代理、录制开关、局域网监听、过滤规则、SSL 透传）
  bodies/            # >64KB 的请求/响应体文件
  certs/             # mitmproxy 根 CA 证书
  token              # 控制 API 访问令牌
  daemon.pid / .log  # 守护进程 PID 与日志
```

规则记录持久化在 `spider.db`，默认带有 `30m` TTL（`--ttl 0` 为永久）；过期（`expired`）或命中耗尽（`exhausted`）后不再拦截流量，仅保留历史记录供复盘。

---

## 项目结构与开发测试

```text
Spider/
  docs/
    DESIGN.md             # 设计文档
    assets/               # README 主界面截图与 MCP 演示 GIF
  skills/spider/SKILL.md  # 官方 Agent Skill 技能说明（Claude Code / Codex / Cursor）
  examples/rules.yaml     # YAML 规则示例
  web/                    # 现代 React + TypeScript + Tailwind + CodeMirror 6 控制台源码
  desktop/                # Tauri 2 桌面客户端（macOS Overlay 标题栏、原生菜单栏、托盘与守护进程托管）
  src/spider/
    daemon/               # mitmproxy addon、规则引擎、断点、Python 脚本、代码生成、OpenAPI、SQLite、Control API
    cli/                  # Typer CLI 与 API Client
    mcp/                  # stdio MCP Server（45+ 工具）
    sysproxy/             # macOS / Windows 系统代理开关
    static/               # Vite 构建后的内置 Web 控制台静态资源
  tests/
    unit/                 # 规则引擎、Patch、分析、代码生成、OpenAPI、Map Local、配置与 Windows 单元测试
    e2e/                  # 真实守护进程 + CLI + 断点 + Python 脚本 + WS + SSE + 上游代理 + MCP 端到端测试
```

运行测试与代码检查：

```bash
uv run pytest -v
uv run ruff check src tests
```
