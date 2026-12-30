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
<summary>查看已暴露的 30+ MCP 工具与只读资源</summary>

- **流量与断言**：`spider_status`、`flows_list`、`flows_show`、`flows_wait`、`flows_diff`、`flows_replay`、`flows_curl`、`flows_ws_messages`、`flows_assert`、`flows_clear`
- **Mock / 改写 / 映射规则**：`mock_add`、`mock_show`、`mock_update`、`mock_from_flow`、`mock_list`、`mock_solo`、`mock_wait`、`mock_hits`、`mock_toggle`、`mock_remove`、`mock_batch`、`mock_load_yaml`、`mock_dump_yaml`
- **标记、基线与配置**：`mark_create`、`mark_list`、`mark_delete`、`baseline_record`、`baseline_list`、`baseline_clear`、`settings_get`、`settings_update`
- **只读资源**：`spider://status`、`spider://rules/active`、`spider://schema/yaml`
- **CLI 自发现**（不用 MCP 时）：执行 `spider --help --json` 或 `spider mock schema --json`

</details>

---

## 核心特性

- **HTTP / HTTPS / WebSocket / SSE 全协议捕获**：
  - 本地 MITM 代理（默认 `:8888`），请求/响应元数据落盘 SQLite，大包体（>64KB）自动转存文件并按 `max_flows` 自动清理。
  - 实时捕获 **WebSocket** 双向消息帧，自动解析 **SSE（`text/event-stream`）** 流式事件。
  - **上游代理（Upstream Proxy）**：支持将流量继续转发给 **Clash / Mihomo / V2Ray / Surge / 公司 HTTP(S) 代理**，内置一键 **Detect Proxy** 自动探测、Basic 认证、防自环死循环校验与本机/内网直连白名单（`localhost` / `127.0.0.1` / `*.local`），和梯子彻底不打架。
  - **运行时治理**：独立 `Recording` 录制开关（关录制但保持 Mock 生效）、**SSL Pass-through**（`ignore_hosts` 域名透传）、域名/路径黑白名单、排除静态资源、多 Session 会话隔离（`X-Spider-Session` / `Proxy-Authorization`）与敏感字段自动脱敏。
- **8 种 Mock / 改写 / 映射规则动作**：
  - `replace`（整体替换响应）、`patch`（真实 JSON 响应字段补丁 / `del()` / RFC 7386 Merge Patch）、`error`（HTTP/业务报错）、`fault`（延迟 / 超时 / 断连）、`rewrite`（改写上游请求头、Query、JSON 请求体或响应）、`map_remote`（转发重定向到目标服务）、`map_local`（映射到本地文件或目录，支持改完即生效、自动 MIME、`strip_prefix`、`index.html`、`fallback_to_remote` 回源与路径穿越防护）、`ws_mock`（替换/补丁/丢弃 WebSocket 帧）。
  - 丰富的匹配条件：URL 通配符与正则（`re:` / `--url-regex`）、Query/Header 匹配、请求体匹配（`body_contains` / `body_json`）。
  - 面向自动化测试：`times`、`ttl`（默认 `30m`）、`priority`、`--group`、`--session`、`--disabled`、`spider mock solo <id>`、`spider mock wait <id>` 与 YAML 批量导入导出。
- **分析、对比、回放与断言验证**：
  - **Flow Diff**（结构与字段对比）、**Replay / Edit & Replay**（一键/编辑重放）、**导出 cURL**、**HAR 1.2** 导入导出、JSON **`--shape`** 结构摘要。
  - **声明式断言与基线**：`spider expect`（失败返回退出码 `5`）、时间点标记 `spider mark`、接口回归基线 `spider baseline`。
- **全新双栏 Web 控制台（`http://127.0.0.1:9999`）与 Tauri 2 桌面客户端（`Spider.app`）**：
  - **ChatGPT / Codex 风格双栏布局**：默认高对比度浅色界面（支持切换暗色主题）、可折叠侧边栏、**Tree** / **Seq** 双视图与实时新流量高亮、Headers 在 Body 上方、请求与响应体默认完整展开。
  - **请求行右键菜单**：一键 `Mock This Request`、`Map Local...`、`Replay`、`Edit & Replay...`、`Copy as cURL`、`Diff with...`、`Copy URL`。
  - **原生文件/目录选择器**：Map Local 支持直接点击 **Choose File...** / **Choose Folder...** 调起系统原生选择框并实时显示文件状态；Replace / Patch / WS / Edit & Replay 文本区均支持 **Load File...** 与 **Format JSON**。
  - **手机即开即连**：桌面端默认开启 `0.0.0.0:8888` 局域网监听（支持运行时真 socket 热切换 `127.0.0.1` ↔ `0.0.0.0`），内置扫码下证书门户（`:9998`）及 USB Android ADB 一键推证书与反向代理。
  - **原生桌面外壳（`desktop/`）**：Tauri 2 客户端内置 macOS 顶部原生菜单栏（`Spider / Edit / Proxy / Rules / View`）、系统托盘菜单、macOS/Windows 系统代理与 CA 证书安装辅助，退出时自动清理进程并恢复系统代理。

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

如需在本地自行构建独立版桌面客户端（需 Rust 与 Node.js）：

```bash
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

### 本机命令行 & 系统代理
```bash
export HTTP_PROXY=http://127.0.0.1:8888
export HTTPS_PROXY=http://127.0.0.1:8888

# macOS / Windows 系统代理
spider sysproxy on
spider sysproxy off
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

# ── 流量查询、对比、回放、导出与等待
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
| `GET` | `/api/v1/flows/{id}/curl` | 生成可执行的 cURL 命令 |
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
  examples/rules.yaml     # YAML 规则示例
  desktop/                # Tauri 2 桌面客户端（原生菜单栏、托盘与守护进程托管）
  src/spider/
    daemon/               # mitmproxy addon、规则引擎、Patch、分析对比、配置、SQLite、Control API、配置辅助
    cli/                  # Typer CLI 与 API Client
    mcp/                  # stdio MCP Server
    sysproxy/             # macOS / Windows 系统代理开关
    static/               # 内置 Web 控制台（浅/暗双色布局、Map Local 原生文件选择）
  tests/
    unit/                 # 规则引擎、Patch、分析、Map Local、上游代理、配置与 Windows 单元测试
    e2e/                  # 本地 upstream + 守护进程 + CLI + WS + SSE + Map Local + 上游代理 + MCP 端到端测试
```

运行测试与代码检查：

```bash
uv run pytest -v
uv run ruff check src tests
```
