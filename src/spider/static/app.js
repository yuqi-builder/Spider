(() => {
  const $ = (s) => document.querySelector(s);
  const $$ = (s) => [...document.querySelectorAll(s)];

  const PAGE_SIZE = 200;
  const FLASH_MS = 2200;

  const state = {
    theme: localStorage.getItem("spider_theme") || "light",
    sidebarCollapsed: false,
    activeTab: "flows",
    status: null,
    setup: null,
    settings: null,
    flows: [],
    flowsTotal: 0,
    rules: [],
    rulesStatusFilter: "",
    rulesLoadedAt: Date.now(),
    selectedRuleIds: new Set(),
    selectedFlowId: null,
    selectedFlow: null,
    ctxFlowId: null,
    selectedFlowShape: null,
    selectedWsMessages: [],
    detailTab: "resp",
    bodyViewMode: "tree", // "tree" | "raw" | "sse"
    bodySearch: "",
    viewMode: "tree", // "tree" | "list"
    expanded: new Set(),
    flashFlows: new Map(),
    flashNodes: new Map(),
    flashTimer: null,
    es: null,
  };

  // -------------------- Theme --------------------
  function applyTheme(t) {
    state.theme = t === "dark" ? "dark" : "light";
    document.documentElement.setAttribute("data-theme", state.theme);
    localStorage.setItem("spider_theme", state.theme);
    const lbl = $("#theme-label");
    if (lbl) lbl.textContent = state.theme === "dark" ? "Dark" : "Light";
  }
  applyTheme(state.theme);

  // -------------------- Helpers --------------------
  const esc = (s) =>
    String(s ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");

  function toast(msg) {
    const el = $("#toast");
    el.textContent = msg;
    el.classList.remove("hidden");
    clearTimeout(toast._t);
    toast._t = setTimeout(() => el.classList.add("hidden"), 2400);
  }

  async function api(path, opts = {}) {
    const headers = { "X-Spider-Client": "web", ...(opts.headers || {}) };
    if (opts.body && typeof opts.body !== "string") {
      headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(opts.body);
    }
    const r = await fetch(path, { ...opts, headers });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) {
      throw new Error(data?.error?.message || `HTTP ${r.status}`);
    }
    return data;
  }

  function fmtSize(n) {
    n = n || 0;
    if (n < 1024) return `${n}B`;
    if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)}K`;
    return `${(n / (1024 * 1024)).toFixed(1)}M`;
  }

  function fmtTtl(sec) {
    if (sec == null) return "∞";
    if (sec <= 0) return "0s";
    if (sec < 120) return `${sec}s`;
    return `${Math.floor(sec / 60)}m${sec % 60}s`;
  }

  function statusClass(s, err) {
    if (err || s == null) return "st-err";
    if (s < 300) return "st-2xx";
    if (s < 400) return "st-3xx";
    if (s < 500) return "st-4xx";
    return "st-5xx";
  }

  function methodClass(m) {
    return ["GET", "POST", "PUT", "PATCH", "DELETE"].includes(m) ? `m-${m}` : "m-OTHER";
  }

  function prettyBody(b) {
    if (!b) return "";
    if (b.binary) return `[Binary content, ${fmtSize(b.size)}]`;
    const txt = b.text || "";
    try {
      return JSON.stringify(JSON.parse(txt), null, 2);
    } catch {
      return txt;
    }
  }

  function tryParseJson(b) {
    if (!b || b.binary || !b.text) return { ok: false };
    try {
      return { ok: true, value: JSON.parse(b.text) };
    } catch {
      return { ok: false };
    }
  }

  function renderJsonNode(val, key = null, depth = 0) {
    const keyHtml = key !== null ? `<span class="jk">"${esc(key)}"</span>: ` : "";
    if (val === null) return `<div class="json-leaf">${keyHtml}<span class="jnull">null</span></div>`;
    if (typeof val === "boolean") return `<div class="json-leaf">${keyHtml}<span class="jb">${val}</span></div>`;
    if (typeof val === "number") return `<div class="json-leaf">${keyHtml}<span class="jn">${val}</span></div>`;
    if (typeof val === "string") return `<div class="json-leaf">${keyHtml}<span class="js">"${esc(val)}"</span></div>`;
    if (Array.isArray(val)) {
      if (!val.length) return `<div class="json-leaf">${keyHtml}[]</div>`;
      const inner = val.map((item, i) => renderJsonNode(item, i, depth + 1)).join("");
      return `<details open><summary>${keyHtml}<span class="muted">Array(${val.length})</span></summary>${inner}</details>`;
    }
    const keys = Object.keys(val);
    if (!keys.length) return `<div class="json-leaf">${keyHtml}{}</div>`;
    const inner = keys.map((k) => renderJsonNode(val[k], k, depth + 1)).join("");
    return `<details open><summary>${keyHtml}<span class="muted">{${keys.length}}</span></summary>${inner}</details>`;
  }

  function highlightText(text, query) {
    const safe = esc(text);
    if (!query) return { html: safe, count: 0 };
    const re = new RegExp(query.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "gi");
    let count = 0;
    const html = safe.replace(re, (m) => {
      count += 1;
      return `<mark>${m}</mark>`;
    });
    return { html, count };
  }

  function hostOrigin(f) {
    try {
      return new URL(f.url).host || f.host || "(unknown)";
    } catch {
      return f.host || "(unknown)";
    }
  }

  function markFlowIncoming(f) {
    const exp = Date.now() + FLASH_MS;
    state.flashFlows.set(f.id, exp);
    const origin = hostOrigin(f);
    state.flashNodes.set(origin, exp);
    const rawPath = (f.path || "/").replace(/^\/+|\/+$/g, "");
    const segs = rawPath ? rawPath.split("/") : [];
    let cur = origin;
    for (const seg of segs) {
      cur += "/" + seg;
      state.flashNodes.set(cur, exp);
    }
    scheduleFlashCleanup();
  }

  function scheduleFlashCleanup() {
    if (state.flashTimer) return;
    state.flashTimer = setTimeout(() => {
      state.flashTimer = null;
      const now = Date.now();
      let changed = false;
      for (const [k, exp] of state.flashFlows) {
        if (exp <= now) {
          state.flashFlows.delete(k);
          changed = true;
        }
      }
      for (const [k, exp] of state.flashNodes) {
        if (exp <= now) {
          state.flashNodes.delete(k);
          changed = true;
        }
      }
      if (changed) renderFlows();
      if (state.flashFlows.size || state.flashNodes.size) scheduleFlashCleanup();
    }, 450);
  }

  // -------------------- Data loading --------------------
  function renderRecordingUI(on) {
    const lbl = $("#recording-label");
    if (lbl) {
      lbl.textContent = on ? "ON" : "OFF";
      lbl.classList.toggle("on", on);
    }
  }

  function renderUpstreamUI(url) {
    const lbl = $("#upstream-label");
    if (!lbl) return;
    const clean = (url || "").trim();
    if (clean) {
      lbl.textContent = clean.replace(/^https?:\/\//, "");
      lbl.classList.add("on");
    } else {
      lbl.textContent = "Direct";
      lbl.classList.remove("on");
    }
  }

  async function loadSettings() {
    state.settings = await api("/api/v1/settings");
    renderRecordingUI(Boolean(state.settings.recording));
    renderUpstreamUI(state.settings.upstream_proxy);
  }

  async function loadSetup() {
    state.setup = await api("/api/v1/setup");
    const s = state.setup;
    const spOn = Boolean(s.sysproxy?.enabled);
    $("#sysproxy-label").textContent = spOn ? "ON" : "OFF";
    $("#sysproxy-label").classList.toggle("on", spOn);
    $("#btn-sysproxy").classList.toggle("hidden", !s.sysproxy?.supported);

    const lanOn = Boolean(s.lan_enabled);
    $("#lan-label").textContent = lanOn ? "ON" : "OFF";
    $("#lan-label").classList.toggle("on", lanOn);
    $("#btn-setup-lan-toggle").textContent = lanOn ? "关闭局域网监听" : "开启局域网监听";

    const displayAddr = lanOn ? `${s.lan_ip}:${s.proxy_port}` : `${s.proxy_host}:${s.proxy_port}`;
    $("#proxy-addr").textContent = displayAddr;
    $("#setup-lan-proxy").textContent = `${s.lan_ip}:${s.proxy_port}`;
    $("#setup-cert-url").textContent = s.cert_url || "http://spider.cert";
    $("#setup-qr-img").src = `/api/v1/setup/qr?t=${Date.now()}`;

    const adbEl = $("#adb-list");
    if (!s.adb_devices || !s.adb_devices.length) {
      adbEl.innerHTML = `<span class="muted">未检测到 USB Android 设备（插上数据线并开启 USB 调试即可一键推送证书）</span>`;
    } else {
      adbEl.innerHTML = s.adb_devices
        .map(
          (d) => `<div class="adb-item" data-serial="${esc(d.serial)}">
            <div>
              <strong>${esc(d.model)}</strong>
              <span class="muted mono">Android ${esc(d.android_version || "?")} · ${esc(d.serial)}</span>
            </div>
            <div class="row-gap">
              <button class="btn btn-outline btn-sm" data-adb="push">推送证书</button>
              <button class="btn btn-solid btn-sm" data-adb="rev-on">USB 代理 ON</button>
              <button class="btn btn-outline btn-sm" data-adb="rev-off">OFF</button>
            </div>
          </div>`
        )
        .join("");
    }
    if (!state.selectedFlow) renderFlowDetail();
  }

  async function loadStatus() {
    state.status = await api("/api/v1/status");
    $("#proxy-addr").textContent = state.status.proxy;
    $("#tab-rules-count").textContent = state.status.rules.active;
    renderRecordingUI(Boolean(state.status.recording));
    $("#setup-cmds").textContent = [
      `# Test via curl`,
      `curl -x http://127.0.0.1:${state.status.proxy_port} --cacert ${state.status.cert} https://httpbin.org/get`,
      ``,
      `# Environment variables for test scripts / Agent`,
      `export HTTP_PROXY=http://127.0.0.1:${state.status.proxy_port}`,
      `export HTTPS_PROXY=http://127.0.0.1:${state.status.proxy_port}`,
    ].join("\n");
  }

  function flowQueryParams(offset = 0) {
    const p = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(offset) });
    const q = $("#f-q").value.trim();
    if (q) p.set("q", q);
    return p;
  }

  async function loadFlows(append = false) {
    const offset = append ? state.flows.length : 0;
    const data = await api(`/api/v1/flows?${flowQueryParams(offset)}`);
    const items = data.items || [];
    state.flows = append ? state.flows.concat(items) : items;
    state.flowsTotal = data.total ?? state.flows.length;
    $("#tab-flows-count").textContent = state.flowsTotal;
    $("#flows-more").classList.toggle("hidden", !data.truncated);
    renderFlows();
  }

  async function loadRules() {
    const p = new URLSearchParams();
    const grp = $("#r-group").value.trim();
    if (state.rulesStatusFilter) p.set("status", state.rulesStatusFilter);
    if (grp) p.set("group", grp);
    const qs = p.toString();
    const data = await api(`/api/v1/rules${qs ? `?${qs}` : ""}`);
    state.rules = data.items || [];
    state.rulesLoadedAt = Date.now();
    const active = state.rules.filter((r) => r.status === "active").length;
    if (!state.rulesStatusFilter && !grp) {
      $("#tab-rules-count").textContent = active;
      $("#rules-subtitle").textContent = `${active} active of ${state.rules.length} rules · CLI, MCP, and Web sync in real time`;
    }
    renderRules();
  }

  async function selectFlow(id, maxBytes = 0) {
    state.selectedFlowId = id;
    state.selectedFlowShape = null;
    state.selectedWsMessages = [];
    switchTab("flows");
    renderFlows();
    const detail = await api(`/api/v1/flows/${id}?view=full&max_bytes=${maxBytes}`);
    state.selectedFlow = detail;
    if (detail.is_websocket) {
      const wsData = await api(`/api/v1/flows/${id}/ws?limit=200`);
      state.selectedWsMessages = wsData.items || [];
    } else if (state.detailTab === "ws") {
      state.detailTab = "resp";
    }
    if (state.detailTab === "shape") {
      await loadFlowShape();
    }
    renderFlowDetail();
  }

  async function loadFlowShape() {
    if (!state.selectedFlowId) return;
    state.selectedFlowShape = await api(`/api/v1/flows/${state.selectedFlowId}?view=shape&side=resp`);
  }

  // -------------------- Tree Building (Compact, No Latency in Sidebar) --------------------
  function buildFlowTree(flows) {
    const root = { key: "", name: "", kind: "root", children: new Map(), flows: [], total: 0, mocked: 0 };
    for (const f of flows) {
      const origin = hostOrigin(f);
      let node = root.children.get(origin);
      if (!node) {
        node = { key: origin, name: origin, kind: "host", children: new Map(), flows: [], total: 0, mocked: 0 };
        root.children.set(origin, node);
      }
      node.total += 1;
      if (f.mocked_by) node.mocked += 1;

      const rawPath = (f.path || "/").replace(/^\/+|\/+$/g, "");
      const segs = rawPath ? rawPath.split("/") : [];
      // Group by directory segments except keep final leaf clean
      let curKey = origin;
      for (const seg of segs.slice(0, -1)) {
        curKey += "/" + seg;
        let child = node.children.get(seg);
        if (!child) {
          child = { key: curKey, name: seg, kind: "dir", children: new Map(), flows: [], total: 0, mocked: 0 };
          node.children.set(seg, child);
        }
        child.total += 1;
        if (f.mocked_by) child.mocked += 1;
        node = child;
      }
      node.flows.push(f);
    }
    return root;
  }

  function hasActiveFilter() {
    return Boolean($("#f-q").value.trim());
  }

  function collectAllKeys(node, out = []) {
    for (const child of node.children.values()) {
      out.push(child.key);
      collectAllKeys(child, out);
    }
    return out;
  }

  function renderTreeNodes(node, depth, forceOpen) {
    let html = "";
    const dirs = [...node.children.values()].sort((a, b) => a.name.localeCompare(b.name));
    for (const d of dirs) {
      const isOpen = forceOpen || state.expanded.has(d.key);
      const isNew = (state.flashNodes.get(d.key) || 0) > Date.now();
      const pad = 6 + depth * 14;
      const cls = d.kind === "host" ? "tree-host" : "tree-dir";
      html += `<div class="tree-row ${cls} ${isNew ? "is-new" : ""}" data-node="${esc(d.key)}" style="padding-left:${pad}px">
        <span class="tree-caret">${isOpen ? "▾" : "▸"}</span>
        <span class="tree-label" title="${esc(d.key)}">${esc(d.name)}</span>
        ${isNew ? `<span class="new-dot"></span>` : ""}
        ${d.mocked ? `<span class="mini-badge b-mock">M${d.mocked}</span>` : ""}
        <span class="tree-count">${d.total}</span>
      </div>`;
      if (isOpen) html += renderTreeNodes(d, depth + 1, forceOpen);
    }
    for (const f of node.flows) {
      const pad = 6 + depth * 14 + 12;
      const sel = f.id === state.selectedFlowId ? "selected" : "";
      const isNew = (state.flashFlows.get(f.id) || 0) > Date.now();
      const st = f.is_websocket && f.status === 101 ? "WS" : f.status != null ? f.status : f.error ? "ERR" : "-";
      const rawPath = (f.path || "/").replace(/^\/+|\/+$/g, "");
      const lastSeg = rawPath ? "/" + rawPath.split("/").pop() : "/";
      const qIdx = f.url.indexOf("?");
      const leafLabel = qIdx >= 0 ? lastSeg + f.url.slice(qIdx) : lastSeg;
      html += `<div class="tree-row ${sel} ${isNew ? "is-new" : ""}" data-fid="${esc(f.id)}" style="padding-left:${pad}px" title="${esc(f.method)} ${esc(f.url)}">
        ${isNew ? `<span class="new-dot"></span>` : ""}
        <span class="m-tag ${methodClass(f.method)}">${esc(f.method)}</span>
        <span class="tree-label">${esc(leafLabel)}</span>
        ${f.mocked_by ? `<span class="mini-badge b-mock">${esc(f.mocked_by)}</span>` : ""}
        ${f.is_websocket ? `<span class="mini-badge b-ws">WS</span>` : ""}
        <span class="st-tag ${statusClass(f.status, f.error)}">${esc(st)}</span>
      </div>`;
    }
    return html;
  }

  function renderFlows() {
    const treeEl = $("#flows-tree");
    const seqEl = $("#flows-seq");
    const empty = $("#flows-empty");
    const isTree = state.viewMode === "tree";

    treeEl.classList.toggle("hidden", !isTree);
    seqEl.classList.toggle("hidden", isTree);

    if (!state.flows.length) {
      treeEl.innerHTML = "";
      seqEl.innerHTML = "";
      empty.classList.remove("hidden");
      return;
    }
    empty.classList.add("hidden");

    if (isTree) {
      const tree = buildFlowTree(state.flows);
      // Auto-expand hosts on first arrival if nothing expanded yet
      if (state.expanded.size === 0 && tree.children.size <= 5) {
        for (const k of tree.children.keys()) state.expanded.add(k);
      }
      treeEl.innerHTML = renderTreeNodes(tree, 0, hasActiveFilter());
      return;
    }

    seqEl.innerHTML = state.flows
      .map((f) => {
        const sel = f.id === state.selectedFlowId ? "selected" : "";
        const isNew = (state.flashFlows.get(f.id) || 0) > Date.now();
        const st = f.is_websocket && f.status === 101 ? "WS" : f.status != null ? f.status : f.error ? "ERR" : "-";
        return `<div class="seq-row ${sel} ${isNew ? "is-new" : ""}" data-fid="${esc(f.id)}" title="${esc(f.url)}">
          ${isNew ? `<span class="new-dot"></span>` : ""}
          <span class="m-tag ${methodClass(f.method)}">${esc(f.method)}</span>
          <span class="tree-label">${esc(f.path || "/")}</span>
          ${f.mocked_by ? `<span class="mini-badge b-mock">${esc(f.mocked_by)}</span>` : ""}
          ${f.is_websocket ? `<span class="mini-badge b-ws">WS</span>` : ""}
          <span class="st-tag ${statusClass(f.status, f.error)}">${esc(st)}</span>
        </div>`;
      })
      .join("");
  }

  // -------------------- Right Detail Panel (Headers ABOVE Body) --------------------
  function renderHeadersCard(title, headers) {
    const count = (headers || []).length;
    const rowsHtml = count
      ? `<div class="kv-list">${headers
          .map(([k, v]) => `<div class="kv-row"><span class="kv-k">${esc(k)}</span><span class="kv-v">${esc(v)}</span></div>`)
          .join("")}</div>`
      : `<div style="padding:12px 14px" class="muted">No headers</div>`;
    return `<details open class="card">
      <summary class="card-summary">
        <span class="card-title">${esc(title)} <span class="muted" style="font-weight:400">(${count})</span></span>
        <span class="muted" style="font-size:11px">▾</span>
      </summary>
      ${rowsHtml}
    </details>`;
  }

  function renderWelcomeState() {
    const addr = $("#proxy-addr").textContent || "127.0.0.1:8888";
    const lanOn = Boolean(state.setup?.lan_enabled);
    return `
      <div class="welcome-wrap">
        <div class="welcome-inner">
          <div class="welcome-mark">S</div>
          <h1 class="welcome-title">Ready to intercept traffic.</h1>
          <p class="welcome-sub">Select a request on the left, or route your browser, phone, or AI agent through Spider.</p>
          <div class="welcome-pill">
            <div class="row-gap">
              <span class="rec-dot on"></span>
              <span class="mono" style="font-weight:600">http://${esc(addr)}</span>
              ${lanOn ? `<span class="mini-badge" style="background:var(--green-bg);color:var(--green)">LAN Ready</span>` : ""}
            </div>
            <button id="btn-welcome-copy" class="btn btn-solid btn-sm">Copy</button>
          </div>
          <div class="welcome-grid">
            <button id="btn-welcome-phone" class="welcome-card">
              <div class="welcome-card-ico">📱</div>
              <div class="welcome-card-t">Connect Phone</div>
              <div class="welcome-card-d">Scan QR or USB ADB</div>
            </button>
            <button id="btn-welcome-sysproxy" class="welcome-card">
              <div class="welcome-card-ico">🌐</div>
              <div class="welcome-card-t">System Proxy</div>
              <div class="welcome-card-d">${state.setup?.sysproxy?.enabled ? "Currently ON" : "Capture browser traffic"}</div>
            </button>
            <button id="btn-welcome-mock" class="welcome-card">
              <div class="welcome-card-ico">⚡</div>
              <div class="welcome-card-t">Mock Rules</div>
              <div class="welcome-card-d">Create or import rules</div>
            </button>
          </div>
        </div>
      </div>`;
  }

  function renderFlowDetail() {
    const el = $("#flow-detail");
    const f = state.selectedFlow;
    if (!f) {
      el.innerHTML = renderWelcomeState();
      $("#btn-welcome-copy")?.addEventListener("click", () => {
        navigator.clipboard.writeText(`http://${$("#proxy-addr").textContent}`);
        toast("Copied proxy URL");
      });
      $("#btn-welcome-phone")?.addEventListener("click", () => {
        loadSetup();
        $("#cert-modal").classList.remove("hidden");
      });
      $("#btn-welcome-sysproxy")?.addEventListener("click", () => $("#btn-sysproxy").click());
      $("#btn-welcome-mock")?.addEventListener("click", () => switchTab("rules"));
      return;
    }

    const stText = f.status != null ? (f.status >= 400 ? `✕ ${f.status}` : `✓ ${f.status}`) : f.error ? "✕ ERR" : "-";
    let canvasHtml = "";

    if (f.mapped_to) {
      if (f.mapped_to.startsWith("file://")) {
        canvasHtml += `<div class="map-banner">↳ Map Local served from <strong>${esc(f.mapped_to.slice(7))}</strong></div>`;
      } else {
        canvasHtml += `<div class="map-banner">↳ Map Remote forwarded to <strong>${esc(f.mapped_to)}</strong></div>`;
      }
    }

    if (state.detailTab === "overview") {
      const rows = [
        ["ID", f.id],
        ["Session", f.session || "default"],
        ["Method", f.method],
        ["URL", f.url],
        ["Status", f.status != null ? String(f.status) : f.error || "-"],
        ["Duration", f.ms != null ? `${f.ms} ms` : "-"],
        ["Request Size", fmtSize(f.req_size)],
        ["Response Size", fmtSize(f.size)],
        ["Content-Type", f.type || "-"],
        ["Mocked By", f.mocked_by || "None (real upstream)"],
      ];
      if (f.mapped_to) {
        if (f.mapped_to.startsWith("file://")) rows.push(["Mapped Local File", f.mapped_to.slice(7)]);
        else rows.push(["Mapped Remote To", f.mapped_to]);
      }
      if (f.is_websocket) rows.push(["WebSocket Frames", String(f.ws_count || state.selectedWsMessages.length)]);
      if (f.redacted) rows.push(["Redaction", "Active"]);
      if (f.error) rows.push(["Error", f.error]);
      canvasHtml += `<div class="card">
        <div class="card-head"><span class="card-title">Overview</span></div>
        <div class="kv-list">${rows
          .map(([k, v]) => `<div class="kv-row"><span class="kv-k">${esc(k)}</span><span class="kv-v">${esc(v)}</span></div>`)
          .join("")}</div>
      </div>`;
    } else if (state.detailTab === "shape") {
      const sh = state.selectedFlowShape;
      canvasHtml += `<div class="card">
        <div class="card-head">
          <span class="card-title">JSON Schema / Shape ${sh?.size ? `(${fmtSize(sh.size)})` : ""}</span>
          <span class="muted mono" style="font-size:11px">spider flows show ${esc(f.id)} --shape</span>
        </div>
        ${
          !sh
            ? `<div style="padding:14px" class="muted">Loading shape...</div>`
            : sh.error
              ? `<div style="padding:14px" class="muted">${esc(sh.error)}</div>`
              : `<pre class="code-block">${esc(JSON.stringify(sh.shape, null, 2))}</pre>`
        }
      </div>`;
    } else if (state.detailTab === "ws") {
      canvasHtml += `<div class="card">
        <div class="card-head"><span class="card-title">WebSocket Frames (${state.selectedWsMessages.length})</span></div>
        ${
          !state.selectedWsMessages.length
            ? `<div style="padding:14px" class="muted">No WebSocket frames recorded yet.</div>`
            : state.selectedWsMessages
                .map(
                  (m) => `<div class="ws-row">
                    <span class="muted">#${m.seq}</span>
                    <span class="${m.direction === "client" ? "ws-dir-c" : "ws-dir-s"}">${m.direction === "client" ? "↑ CLIENT" : "↓ SERVER"}</span>
                    ${m.mocked_by ? `<span class="mini-badge b-mock">${esc(m.mocked_by)}</span>` : ""}
                    ${m.dropped ? `<span class="mini-badge" style="background:var(--red-bg);color:var(--red)">DROPPED</span>` : ""}
                    <span class="ws-body">${esc(m.text != null ? m.text : `[binary ${fmtSize(m.size)}]`)}</span>
                  </div>`
                )
                .join("")
        }
      </div>`;
    } else {
      const isReq = state.detailTab === "req";
      const sideObj = isReq ? f.request : f.response;
      const sideName = isReq ? "req" : "resp";
      const b = sideObj?.body;
      const parsed = tryParseJson(b);
      const hasSse = Array.isArray(b?.sse_events) && b.sse_events.length > 0;
      const truncNote = b?.truncated
        ? ` <button class="link-btn" id="btn-load-full">Truncated (${fmtSize(b.full_size)}) — Load Full</button>`
        : "";
      const prettyText = prettyBody(b);
      const hl = highlightText(prettyText, state.bodySearch);

      let bodyViewer = "";
      if (!b || (!b.binary && !prettyText)) {
        bodyViewer = `<div style="padding:14px" class="muted">Empty body</div>`;
      } else if (state.bodyViewMode === "sse" && hasSse) {
        bodyViewer = b.sse_events
          .map(
            (ev, idx) => `<div class="sse-card">
              <div class="muted" style="margin-bottom:3px">#${idx + 1} event=${esc(ev.event)}${ev.id ? ` id=${esc(ev.id)}` : ""}</div>
              <div>${esc(ev.json ? JSON.stringify(ev.json, null, 2) : ev.data)}</div>
            </div>`
          )
          .join("");
      } else if (state.bodyViewMode === "tree" && parsed.ok && !state.bodySearch) {
        bodyViewer = `<div class="json-tree">${renderJsonNode(parsed.value)}</div>`;
      } else {
        bodyViewer = `<pre class="code-block" id="detail-body-pre">${hl.html}</pre>`;
      }

      // HEADERS ABOVE BODY (per user preference); full body expanded by default
      canvasHtml += renderHeadersCard(isReq ? "Request Headers" : "Response Headers", sideObj?.headers);
      canvasHtml += `<div class="card">
        <div class="card-head">
          <div class="row-gap">
            <span class="card-title">${isReq ? "Request Body" : "Response Body"}</span>
            <span class="muted mono" style="font-size:12.5px">${fmtSize(b?.size)}${truncNote}</span>
          </div>
          <div class="row-gap">
            <input id="detail-body-search" class="body-search" type="search" placeholder="Search body..." value="${esc(state.bodySearch)}" />
            ${state.bodySearch ? `<span class="muted" style="font-size:12px">${hl.count} match</span>` : ""}
            ${parsed.ok && state.bodyViewMode === "tree" && !state.bodySearch ? `<button class="btn btn-ghost btn-sm" id="btn-json-collapse">Collapse</button>` : ""}
            ${parsed.ok ? `<button class="btn btn-ghost btn-sm" id="btn-toggle-json-view">${state.bodyViewMode === "tree" ? "Raw" : "Tree"}</button>` : ""}
            ${hasSse ? `<button class="btn btn-ghost btn-sm" id="btn-toggle-sse-view">${state.bodyViewMode === "sse" ? "Raw" : `SSE (${b.sse_events.length})`}</button>` : ""}
            <button class="btn btn-ghost btn-sm" id="btn-copy-body">Copy</button>
            <a class="btn btn-ghost btn-sm" href="/api/v1/flows/${esc(f.id)}/body?side=${sideName}&download=1">Download</a>
          </div>
        </div>
        ${bodyViewer}
      </div>`;
    }

    const collapsedCls = state.sidebarCollapsed ? "sidebar-collapsed-pad" : "";
    const pathWithQuery = f.path + (f.url.includes("?") ? "?" + f.url.split("?").slice(1).join("?") : "");

    el.innerHTML = `
      <header class="detail-header ${collapsedCls}">
        <div class="detail-title-group">
          <div class="detail-title-row">
            <span class="mono ${methodClass(f.method)}" style="font-weight:700;font-size:13.5px">${esc(f.method)}</span>
            <span class="detail-path" title="${esc(f.url)}">${esc(pathWithQuery)}</span>
            ${f.mocked_by ? `<span class="mini-badge b-mock">${f.mapped_to ? "MAP" : "MOCK"} ${esc(f.mocked_by)}</span>` : ""}
            ${f.is_websocket ? `<span class="mini-badge b-ws">WS</span>` : ""}
          </div>
          <div class="detail-meta-row mono">
            <span class="${statusClass(f.status, f.error)}" style="font-weight:600">${esc(stText)}</span>
            <span>·</span>
            <span>${esc(f.host)}</span>
            <span>·</span>
            <span>${f.ms != null ? `${f.ms}ms` : "-"}</span>
            <span>·</span>
            <span>${fmtSize(f.size)}</span>
            <span>·</span>
            <span>${esc(f.id)}</span>
          </div>
        </div>
        <div class="detail-actions">
          <button id="btn-mock-this" class="btn btn-solid btn-sm">Mock This</button>
        </div>
      </header>
      <div class="detail-tabs">
        <button class="dtab ${state.detailTab === "resp" ? "active" : ""}" data-dtab="resp">Response</button>
        <button class="dtab ${state.detailTab === "req" ? "active" : ""}" data-dtab="req">Request</button>
        <button class="dtab ${state.detailTab === "shape" ? "active" : ""}" data-dtab="shape">Shape</button>
        ${f.is_websocket ? `<button class="dtab ${state.detailTab === "ws" ? "active" : ""}" data-dtab="ws">WebSocket (${state.selectedWsMessages.length})</button>` : ""}
        <button class="dtab ${state.detailTab === "overview" ? "active" : ""}" data-dtab="overview">Overview</button>
      </div>
      <div class="detail-canvas">${canvasHtml}</div>`;

    el.querySelectorAll(".dtab").forEach((b) =>
      b.addEventListener("click", async () => {
        state.detailTab = b.dataset.dtab;
        if (state.detailTab === "shape" && !state.selectedFlowShape) {
          await loadFlowShape();
        }
        renderFlowDetail();
      })
    );
    $("#btn-mock-this")?.addEventListener("click", () => openRuleModalFromFlow(f));
    $("#btn-copy-body")?.addEventListener("click", () => {
      const sideObj = state.detailTab === "req" ? f.request : f.response;
      navigator.clipboard.writeText(prettyBody(sideObj?.body));
      toast("Body copied");
    });
    $("#btn-load-full")?.addEventListener("click", () => selectFlow(f.id, 0));
    $("#btn-toggle-json-view")?.addEventListener("click", () => {
      state.bodyViewMode = state.bodyViewMode === "tree" ? "raw" : "tree";
      renderFlowDetail();
    });
    $("#btn-json-collapse")?.addEventListener("click", (e) => {
      const nodes = [...el.querySelectorAll(".json-tree details")];
      const anyOpen = nodes.slice(1).some((d) => d.open);
      nodes.forEach((d, idx) => {
        d.open = !anyOpen || idx === 0;
      });
      e.target.textContent = anyOpen ? "Expand" : "Collapse";
    });
    $("#btn-toggle-sse-view")?.addEventListener("click", () => {
      state.bodyViewMode = state.bodyViewMode === "sse" ? "raw" : "sse";
      renderFlowDetail();
    });
    $("#detail-body-search")?.addEventListener("input", (e) => {
      state.bodySearch = e.target.value;
      const pos = e.target.selectionStart;
      renderFlowDetail();
      const inp = $("#detail-body-search");
      if (inp) {
        inp.focus();
        inp.setSelectionRange(pos, pos);
      }
    });
  }

  // -------------------- Mock Rules Table --------------------
  function syncRuleSelectionUI() {
    const visibleIds = new Set(state.rules.map((r) => r.id));
    for (const id of [...state.selectedRuleIds]) {
      if (!visibleIds.has(id)) state.selectedRuleIds.delete(id);
    }
    const n = state.selectedRuleIds.size;
    $("#r-bulk-bar").classList.toggle("hidden", n === 0);
    $("#r-sel-count").textContent = `${n} selected`;
    const allBox = $("#r-select-all");
    allBox.checked = state.rules.length > 0 && n === state.rules.length;
    allBox.indeterminate = n > 0 && n < state.rules.length;
  }

  function renderRules() {
    const tbody = $("#rules-tbody");
    const empty = $("#rules-empty");
    if (!state.rules.length) {
      tbody.innerHTML = "";
      empty.classList.remove("hidden");
      syncRuleSelectionUI();
      return;
    }
    empty.classList.add("hidden");
    const elapsed = Math.floor((Date.now() - state.rulesLoadedAt) / 1000);
    tbody.innerHTML = state.rules
      .map((r) => {
        const hits = r.times ? `${r.hits} / ${r.times}` : `${r.hits} / ∞`;
        const rem = r.ttl_remaining != null ? Math.max(0, r.ttl_remaining - elapsed) : null;
        const checked = state.selectedRuleIds.has(r.id) ? "checked" : "";
        const dim = r.status !== "active" ? "is-dim" : "";
        return `<tr data-rid="${esc(r.id)}" class="${checked ? "selected" : ""} ${dim}">
          <td><input type="checkbox" class="r-check" data-rid="${esc(r.id)}" ${checked} /></td>
          <td class="mono muted">${esc(r.id)}</td>
          <td>
            <div style="display:flex;align-items:center;gap:6px">
              <span class="r-dot r-dot-${esc(r.status)}" title="${esc(r.status)}"></span>
              <strong>${esc(r.name || r.match_spec)}</strong>
              ${r.priority ? `<span class="mini-badge" style="background:var(--seg-bg);color:var(--muted)">P${esc(r.priority)}</span>` : ""}
            </div>
            <div class="mono muted" style="font-size:11.5px;margin-top:2px;word-break:break-all">${esc(r.match_spec)}</div>
          </td>
          <td>
            ${r.group ? `<span class="mini-badge" style="background:var(--seg-bg);color:var(--text-2)">${esc(r.group)}</span>` : ""}
            <span class="muted" style="font-size:10.5px;text-transform:uppercase;margin-left:4px">${esc(r.source || "api")}</span>
          </td>
          <td class="mono" style="font-size:12px">${esc(r.summary)}</td>
          <td class="mono" style="font-size:12px">
            <button class="link-btn" data-act="hits" title="View matched flows">${esc(hits)}</button>
            <div class="muted r-ttl" data-rid="${esc(r.id)}" style="font-size:11px">${esc(fmtTtl(rem))}</div>
          </td>
          <td class="cell-actions">
            <button class="btn btn-ghost btn-sm" data-act="solo">Solo</button>
            <button class="btn btn-ghost btn-sm" data-act="toggle">${r.enabled ? "Disable" : "Enable"}</button>
            <button class="btn btn-ghost btn-sm" data-act="edit">Edit</button>
            <button class="btn btn-ghost btn-sm" style="color:var(--red)" data-act="del">Del</button>
          </td>
        </tr>`;
      })
      .join("");
    syncRuleSelectionUI();
  }

  setInterval(() => {
    if (state.activeTab !== "rules" || !state.rules.length) return;
    const elapsed = Math.floor((Date.now() - state.rulesLoadedAt) / 1000);
    for (const r of state.rules) {
      if (r.ttl_remaining == null) continue;
      const cell = document.querySelector(`.r-ttl[data-rid="${r.id}"]`);
      if (cell) cell.textContent = fmtTtl(Math.max(0, r.ttl_remaining - elapsed));
    }
  }, 1000);

  // -------------------- Modals --------------------
  function syncActionFields() {
    const t = $("#rf-type").value;
    $("#pane-replace").style.display = t === "replace" || t === "error" ? "block" : "none";
    $("#pane-patch").style.display = t === "patch" ? "block" : "none";
    $("#pane-rewrite").style.display = t === "rewrite" ? "block" : "none";
    $("#pane-map").style.display = t === "map_remote" ? "block" : "none";
    $("#pane-map-local").style.display = t === "map_local" ? "block" : "none";
    $("#pane-ws").style.display = t === "ws_mock" ? "block" : "none";
    $("#wrap-status").style.display = ["replace", "error", "patch", "rewrite", "map_local"].includes(t) ? "flex" : "none";
    $("#wrap-fault").style.display = t === "fault" ? "flex" : "none";
    $("#wrap-delay").style.display = t === "ws_mock" ? "none" : "flex";
    if (t === "error" && (!$("#rf-status").value || $("#rf-status").value === "200")) $("#rf-status").value = "500";
    if (t === "replace" && (!$("#rf-status").value || $("#rf-status").value === "500")) $("#rf-status").value = "200";
    if (t === "patch" || t === "rewrite" || t === "map_local") {
      if ($("#rf-status").value === "200" && !$("#rf-id").value) $("#rf-status").value = "";
    }
  }

  function openRuleModal(rule = null) {
    $("#rf-error").classList.add("hidden");
    $("#rf-id").value = rule?.id || "";
    $("#rule-modal-title").textContent = rule?.id ? `Edit Mock Rule ${rule.id}` : "New Mock Rule";
    $("#rf-name").value = rule?.name || "";
    $("#rf-group").value = rule?.group || "";
    $("#rf-session").value = rule?.session || "";
    $("#rf-priority").value = rule?.priority ?? 0;
    $("#rf-times").value = rule?.times ?? "";
    $("#rf-ttl").value = rule?.id ? "" : "30m";
    $("#rf-method").value = rule?.match?.method || "*";
    $("#rf-url").value = rule?.match?.url || "";
    $("#rf-mquery").value = rule?.match?.query ? JSON.stringify(rule.match.query) : "";
    $("#rf-mheader").value = rule?.match?.header ? JSON.stringify(rule.match.header) : "";
    $("#rf-mbody").value = rule?.match?.body_contains || "";
    $("#rf-mbody-json").value = rule?.match?.body_json ? JSON.stringify(rule.match.body_json) : "";

    const act = rule?.action || { type: "replace", status: 200 };
    $("#rf-type").value = act.type || "replace";
    $("#rf-status").value = act.status != null ? String(act.status) : act.type === "error" ? "500" : act.type === "replace" ? "200" : "";
    $("#rf-delay").value = act.delay_ms ?? "";
    $("#rf-fault").value = act.kind || "delay";
    $("#rf-headers").value = act.headers && Object.keys(act.headers).length ? JSON.stringify(act.headers) : "";
    $("#rf-body").value = act.body_json !== undefined ? JSON.stringify(act.body_json, null, 2) : act.body || "";
    $("#rf-ops").value = (act.ops || []).join("\n");
    $("#rf-merge").value = act.merge !== undefined ? JSON.stringify(act.merge, null, 2) : "";

    $("#rf-req-headers").value = act.req_headers ? JSON.stringify(act.req_headers) : "";
    $("#rf-del-req-headers").value = (act.del_req_headers || []).join(", ");
    $("#rf-req-query").value = act.req_query ? JSON.stringify(act.req_query) : "";
    $("#rf-req-ops").value = (act.req_ops || []).join("\n");
    $("#rf-map-target").value = act.target || "";
    $("#rf-map-strip").value = act.type === "map_remote" ? act.strip_prefix || "" : "";
    $("#rf-map-preserve-host").checked = Boolean(act.preserve_host);
    $("#rf-local-path").value = act.type === "map_local" ? act.path || "" : "";
    $("#rf-local-strip").value = act.type === "map_local" ? act.strip_prefix || "" : "";
    $("#rf-local-fallback").checked = Boolean(act.fallback_to_remote);
    $("#rf-local-headers").value =
      act.type === "map_local" && act.headers && Object.keys(act.headers).length ? JSON.stringify(act.headers) : "";
    refreshLocalPathStat($("#rf-local-path").value);
    $("#rf-ws-mode").value = act.mode || "replace";
    $("#rf-ws-dir").value = rule?.match?.ws_direction || "*";
    $("#rf-ws-contains").value = rule?.match?.ws_contains || "";
    $("#rf-ws-payload").value =
      act.type === "ws_mock"
        ? act.mode === "patch"
          ? (act.ops || []).join("\n")
          : act.body_json !== undefined
            ? JSON.stringify(act.body_json, null, 2)
            : act.body || ""
        : "";

    syncActionFields();
    $("#rule-modal").classList.remove("hidden");
  }

  function openRuleModalFromFlow(f) {
    const bodyText = prettyBody(f.response?.body);
    const url = f.url.split("?")[0];
    openRuleModal({
      name: `mock ${f.path}`,
      session: f.session && f.session !== "default" ? f.session : "",
      match: { method: f.method, url },
      action: {
        type: "replace",
        status: f.status || 200,
        headers: f.type ? { "Content-Type": f.type } : {},
        body: bodyText,
      },
    });
  }

  async function saveRuleForm(e) {
    e.preventDefault();
    const errEl = $("#rf-error");
    errEl.classList.add("hidden");
    try {
      const match = { method: $("#rf-method").value, url: $("#rf-url").value.trim() };
      if ($("#rf-mquery").value.trim()) match.query = JSON.parse($("#rf-mquery").value);
      if ($("#rf-mheader").value.trim()) match.header = JSON.parse($("#rf-mheader").value);
      if ($("#rf-mbody").value.trim()) match.body_contains = $("#rf-mbody").value.trim();
      if ($("#rf-mbody-json").value.trim()) match.body_json = JSON.parse($("#rf-mbody-json").value);

      const type = $("#rf-type").value;
      const action = { type };
      const delay = $("#rf-delay").value.trim();
      if (delay && type !== "ws_mock") action.delay_ms = Number(delay);

      if (type === "replace" || type === "error") {
        action.status = Number($("#rf-status").value || (type === "error" ? 500 : 200));
        if ($("#rf-headers").value.trim()) action.headers = JSON.parse($("#rf-headers").value);
        const bodyRaw = $("#rf-body").value;
        if (bodyRaw.trim()) {
          try {
            action.body_json = JSON.parse(bodyRaw);
          } catch {
            action.body = bodyRaw;
          }
        }
      } else if (type === "patch") {
        action.ops = $("#rf-ops").value.split("\n").map((s) => s.trim()).filter(Boolean);
        if ($("#rf-merge").value.trim()) action.merge = JSON.parse($("#rf-merge").value);
        const st = $("#rf-status").value.trim();
        if (st !== "") action.status = Number(st);
      } else if (type === "fault") {
        action.kind = $("#rf-fault").value;
      } else if (type === "rewrite") {
        if ($("#rf-req-headers").value.trim()) action.req_headers = JSON.parse($("#rf-req-headers").value);
        const delH = $("#rf-del-req-headers").value.split(",").map((s) => s.trim()).filter(Boolean);
        if (delH.length) action.del_req_headers = delH;
        if ($("#rf-req-query").value.trim()) action.req_query = JSON.parse($("#rf-req-query").value);
        const rops = $("#rf-req-ops").value.split("\n").map((s) => s.trim()).filter(Boolean);
        if (rops.length) action.req_ops = rops;
        const st = $("#rf-status").value.trim();
        if (st !== "") action.status = Number(st);
      } else if (type === "map_remote") {
        action.target = $("#rf-map-target").value.trim();
        if ($("#rf-map-strip").value.trim()) action.strip_prefix = $("#rf-map-strip").value.trim();
        if ($("#rf-map-preserve-host").checked) action.preserve_host = true;
      } else if (type === "map_local") {
        action.path = $("#rf-local-path").value.trim();
        if ($("#rf-local-strip").value.trim()) action.strip_prefix = $("#rf-local-strip").value.trim();
        if ($("#rf-local-fallback").checked) action.fallback_to_remote = true;
        if ($("#rf-local-headers").value.trim()) action.headers = JSON.parse($("#rf-local-headers").value);
        const st = $("#rf-status").value.trim();
        if (st !== "") action.status = Number(st);
      } else if (type === "ws_mock") {
        match.ws_direction = $("#rf-ws-dir").value;
        if ($("#rf-ws-contains").value.trim()) match.ws_contains = $("#rf-ws-contains").value.trim();
        action.mode = $("#rf-ws-mode").value;
        const rawWs = $("#rf-ws-payload").value;
        if (action.mode === "patch") {
          action.ops = rawWs.split("\n").map((s) => s.trim()).filter(Boolean);
        } else if (action.mode === "replace") {
          try {
            action.body_json = JSON.parse(rawWs);
          } catch {
            action.body = rawWs;
          }
        }
      }

      const payload = {
        name: $("#rf-name").value.trim() || null,
        group: $("#rf-group").value.trim() || null,
        session: $("#rf-session").value.trim() || null,
        priority: Number($("#rf-priority").value || 0),
        times: $("#rf-times").value.trim() ? Number($("#rf-times").value) : null,
        match,
        action,
      };
      const ttl = $("#rf-ttl").value.trim();
      if (ttl !== "") payload.ttl = ttl;

      const id = $("#rf-id").value;
      if (id) {
        await api(`/api/v1/rules/${id}`, { method: "PATCH", body: payload });
        toast(`Updated rule ${id}`);
      } else {
        const created = await api("/api/v1/rules", { method: "POST", body: payload });
        toast(`Created rule ${created.id}`);
      }
      $("#rule-modal").classList.add("hidden");
      await loadRules();
    } catch (err) {
      errEl.textContent = err.message;
      errEl.classList.remove("hidden");
    }
  }

  function openReplayModal(f) {
    $("#rp-error").classList.add("hidden");
    $("#rp-id").value = f.id;
    $("#replay-modal-title").textContent = `Edit & Replay ${f.id}`;
    $("#rp-method").value = f.method || "GET";
    $("#rp-url").value = f.url;
    const hdrObj = {};
    for (const [k, v] of f.request?.headers || []) {
      if (["host", "content-length", "connection"].includes(k.toLowerCase())) continue;
      hdrObj[k] = v;
    }
    $("#rp-headers").value = JSON.stringify(hdrObj, null, 2);
    $("#rp-body").value = f.request?.body?.text || "";
    $("#replay-modal").classList.remove("hidden");
  }

  async function openDiffModal(flowAId) {
    $("#diff-a").value = flowAId;
    const sel = $("#diff-b-select");
    sel.innerHTML = state.flows
      .filter((x) => x.id !== flowAId)
      .slice(0, 60)
      .map((x) => `<option value="${esc(x.id)}">${esc(x.id)} [${esc(x.method)} ${esc(x.status ?? "-")}] ${esc(x.path)}</option>`)
      .join("");
    $("#diff-output").innerHTML = `<div class="muted">Select Flow B and click Compare.</div>`;
    $("#diff-modal").classList.remove("hidden");
    if (sel.value) await runDiff();
  }

  async function runDiff() {
    const a = $("#diff-a").value.trim();
    const b = $("#diff-b-select").value;
    if (!a || !b) return;
    try {
      const d = await api(`/api/v1/flows/diff?a=${encodeURIComponent(a)}&b=${encodeURIComponent(b)}`);
      let html = "";
      const mkeys = Object.keys(d.meta_diff || {});
      html += `<div class="section-label">Metadata (${esc(d.a)} vs ${esc(d.b)})</div>`;
      html += mkeys.length
        ? mkeys
            .map(
              (k) =>
                `<div class="diff-row diff-chg">${esc(k)}: ${esc(JSON.stringify(d.meta_diff[k].a))} → ${esc(JSON.stringify(d.meta_diff[k].b))}</div>`
            )
            .join("")
        : `<div class="muted">Metadata identical</div>`;

      const rb = d.response?.body || {};
      html += `<div class="section-label">Response Body Diff</div>`;
      if (rb.equal) {
        html += `<div class="muted">Response bodies are identical</div>`;
      } else if (rb.format === "json") {
        html += (rb.changes || [])
          .map((c) => {
            if (c.kind === "added") return `<div class="diff-row diff-add">+ ${esc(c.path)} = ${esc(JSON.stringify(c.b))}</div>`;
            if (c.kind === "removed") return `<div class="diff-row diff-rem">- ${esc(c.path)} = ${esc(JSON.stringify(c.a))}</div>`;
            return `<div class="diff-row diff-chg">~ ${esc(c.path)}: ${esc(JSON.stringify(c.a))} → ${esc(JSON.stringify(c.b))}</div>`;
          })
          .join("");
      } else if (rb.unified_diff) {
        html += `<pre class="code-block">${esc(rb.unified_diff)}</pre>`;
      } else {
        html += `<div class="muted">Binary bodies differ (${fmtSize(rb.size_a)} vs ${fmtSize(rb.size_b)})</div>`;
      }
      $("#diff-output").innerHTML = html;
    } catch (err) {
      $("#diff-output").innerHTML = `<div class="form-error">${esc(err.message)}</div>`;
    }
  }

  async function openSettingsModal(focusUpstream = false) {
    await loadSettings();
    const s = state.settings;
    $("#sf-upstream").value = s.upstream_proxy || "";
    $("#sf-upstream-auth").value = s.upstream_auth || "";
    $("#sf-upstream-bypass").value = (s.upstream_bypass || []).join(", ");
    const candBox = $("#sf-upstream-candidates");
    candBox.innerHTML = "";
    candBox.classList.add("hidden");
    $("#sf-ssl").value = (s.ssl_passthrough || []).join("\n");
    $("#sf-inc").value = (s.include_hosts || []).join("\n");
    $("#sf-exch").value = (s.exclude_hosts || []).join("\n");
    $("#sf-excp").value = (s.exclude_paths || []).join("\n");
    $("#sf-max").value = s.max_flows ?? 5000;
    $("#sf-session").value = s.active_session || "default";
    $("#sf-static").checked = Boolean(s.exclude_static);
    $("#sf-redact").checked = Boolean(s.redact);
    $("#settings-modal").classList.remove("hidden");
    if (focusUpstream) setTimeout(() => $("#sf-upstream")?.focus(), 20);
  }

  async function openHitsModal(rid) {
    const data = await api(`/api/v1/rules/${rid}/hits`);
    $("#hits-modal-title").textContent = `Rule ${rid} — ${data.hits} hit(s) (${data.status})`;
    if (!data.flows || !data.flows.length) {
      $("#hits-modal-body").innerHTML = `<div class="muted">No flows matched this rule yet.</div>`;
    } else {
      $("#hits-modal-body").innerHTML = `<div class="row-gap">${data.flows
        .map((fid) => `<button class="btn btn-outline btn-sm mono" data-jump-flow="${esc(fid)}">${esc(fid)}</button>`)
        .join("")}</div>`;
    }
    $("#hits-modal").classList.remove("hidden");
  }

  // -------------------- SSE --------------------
  function connectSSE() {
    if (state.es) state.es.close();
    const es = new EventSource("/api/v1/flows/stream");
    state.es = es;
    const dot = $("#sse-dot");
    es.onopen = () => {
      dot.className = "sse-dot ok";
    };
    es.onerror = () => {
      dot.className = "sse-dot err";
    };
    es.addEventListener("flow", (ev) => {
      const flow = JSON.parse(ev.data);
      const q = $("#f-q").value.trim().toLowerCase();
      if (q && !flow.url.toLowerCase().includes(q)) return;
      state.flows.unshift(flow);
      state.flowsTotal += 1;
      if (state.flows.length > 1000) state.flows.pop();
      markFlowIncoming(flow);
      $("#tab-flows-count").textContent = state.flowsTotal;
      renderFlows();
    });
    es.addEventListener("ws_message", (ev) => {
      const msg = JSON.parse(ev.data);
      const existing = state.flows.find((f) => f.id === msg.flow_id);
      if (existing) {
        existing.is_websocket = true;
        existing.ws_count = (existing.ws_count || 0) + 1;
        renderFlows();
      }
      if (state.selectedFlowId === msg.flow_id) {
        state.selectedWsMessages.push(msg);
        if (state.selectedFlow) {
          state.selectedFlow.is_websocket = true;
          state.selectedFlow.ws_count = state.selectedWsMessages.length;
        }
        renderFlowDetail();
      }
    });
    es.addEventListener("clear", () => {
      state.flows = [];
      state.flowsTotal = 0;
      state.selectedFlowId = null;
      state.selectedFlow = null;
      $("#tab-flows-count").textContent = "0";
      renderFlows();
      renderFlowDetail();
    });
    es.addEventListener("har_import", () => loadFlows());
    es.addEventListener("settings", (ev) => {
      state.settings = JSON.parse(ev.data);
      renderRecordingUI(Boolean(state.settings.recording));
      renderUpstreamUI(state.settings.upstream_proxy);
    });
    es.addEventListener("rule", () => loadRules());
  }

  // -------------------- Navigation & Sidebar --------------------
  function switchTab(tab) {
    state.activeTab = tab;
    $$(".nav-btn").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
    $$(".view").forEach((v) => v.classList.toggle("active", v.id === `view-${tab}`));
    if (tab === "rules") loadRules();
  }

  function setSidebarCollapsed(collapsed) {
    state.sidebarCollapsed = collapsed;
    $("#sidebar").classList.toggle("collapsed", collapsed);
    $("#btn-expand-sidebar").classList.toggle("hidden", !collapsed);
    renderFlowDetail();
  }

  // Resizable sidebar
  (function initSplitter() {
    const resizer = $("#split-resizer");
    const sidebar = $("#sidebar");
    let dragging = false;
    resizer.addEventListener("mousedown", (e) => {
      if (state.sidebarCollapsed) return;
      dragging = true;
      resizer.classList.add("dragging");
      e.preventDefault();
    });
    window.addEventListener("mousemove", (e) => {
      if (!dragging) return;
      const w = Math.max(240, Math.min(520, e.clientX));
      sidebar.style.width = `${w}px`;
    });
    window.addEventListener("mouseup", () => {
      if (!dragging) return;
      dragging = false;
      resizer.classList.remove("dragging");
    });
  })();

  // -------------------- Event Bindings --------------------
  $$(".nav-btn").forEach((btn) => btn.addEventListener("click", () => switchTab(btn.dataset.tab)));
  $("#btn-collapse-sidebar").addEventListener("click", () => setSidebarCollapsed(true));
  $("#btn-expand-sidebar").addEventListener("click", () => setSidebarCollapsed(false));

  $("#btn-theme").addEventListener("click", () => {
    applyTheme(state.theme === "dark" ? "light" : "dark");
    toast(state.theme === "dark" ? "Dark theme" : "Light theme");
  });

  let filterTimer;
  $("#f-q").addEventListener("input", () => {
    clearTimeout(filterTimer);
    filterTimer = setTimeout(() => loadFlows(false), 180);
  });

  $("#btn-mode-tree").addEventListener("click", () => {
    state.viewMode = "tree";
    $("#btn-mode-tree").classList.add("active");
    $("#btn-mode-list").classList.remove("active");
    renderFlows();
  });
  $("#btn-mode-list").addEventListener("click", () => {
    state.viewMode = "list";
    $("#btn-mode-list").classList.add("active");
    $("#btn-mode-tree").classList.remove("active");
    renderFlows();
  });

  $("#btn-spider-menu").addEventListener("click", (e) => {
    e.stopPropagation();
    $("#list-more-menu").classList.add("hidden");
    $("#flow-ctx-menu").classList.add("hidden");
    $("#spider-menu").classList.toggle("hidden");
  });

  $("#btn-list-more").addEventListener("click", (e) => {
    e.stopPropagation();
    $("#spider-menu").classList.add("hidden");
    $("#flow-ctx-menu").classList.add("hidden");
    const menu = $("#list-more-menu");
    const wasHidden = menu.classList.contains("hidden");
    menu.classList.toggle("hidden");
    if (wasHidden) {
      const btnRect = $("#btn-list-more").getBoundingClientRect();
      const mw = menu.offsetWidth || 180;
      if (btnRect.right - mw < 8) {
        menu.style.left = "0";
        menu.style.right = "auto";
      } else {
        menu.style.left = "auto";
        menu.style.right = "0";
      }
    }
  });

  function hideAllPopovers() {
    $("#spider-menu").classList.add("hidden");
    $("#list-more-menu").classList.add("hidden");
    $("#flow-ctx-menu").classList.add("hidden");
  }
  document.addEventListener("click", hideAllPopovers);

  // Right-click context menu on request rows
  function openFlowContextMenu(e, fid) {
    e.preventDefault();
    e.stopPropagation();
    hideAllPopovers();
    state.ctxFlowId = fid;
    const menu = $("#flow-ctx-menu");
    menu.classList.remove("hidden");
    const mw = menu.offsetWidth || 190;
    const mh = menu.offsetHeight || 220;
    const x = Math.min(e.clientX, window.innerWidth - mw - 8);
    const y = Math.min(e.clientY, window.innerHeight - mh - 8);
    menu.style.left = `${Math.max(8, x)}px`;
    menu.style.top = `${Math.max(8, y)}px`;
  }

  for (const containerId of ["#flows-tree", "#flows-seq"]) {
    $(containerId).addEventListener("contextmenu", (e) => {
      const row = e.target.closest("[data-fid]");
      if (!row) return;
      openFlowContextMenu(e, row.dataset.fid);
    });
  }

  $("#flow-ctx-menu").addEventListener("click", async (e) => {
    const btn = e.target.closest("button[data-ctx]");
    if (!btn || !state.ctxFlowId) return;
    const fid = state.ctxFlowId;
    const act = btn.dataset.ctx;
    hideAllPopovers();
    try {
      if (act === "replay") {
        const res = await api(`/api/v1/flows/${fid}/replay`, { method: "POST", body: {} });
        toast(`Replayed → ${res.status}${res.flow ? ` (${res.flow.id})` : ""}`);
        if (res.flow) selectFlow(res.flow.id);
      } else if (act === "edit-replay") {
        const detail = await api(`/api/v1/flows/${fid}?view=full&max_bytes=0`);
        openReplayModal(detail);
      } else if (act === "curl") {
        const res = await api(`/api/v1/flows/${fid}/curl`);
        await navigator.clipboard.writeText(res.curl);
        toast("Copied cURL command");
      } else if (act === "diff") {
        openDiffModal(fid);
      } else if (act === "mock") {
        const detail = await api(`/api/v1/flows/${fid}?view=full&max_bytes=0`);
        openRuleModalFromFlow(detail);
      } else if (act === "map-local") {
        const f = state.flows.find((x) => x.id === fid);
        if (f) {
          openRuleModal({
            name: `map-local ${f.path}`,
            session: f.session && f.session !== "default" ? f.session : "",
            match: { method: f.method, url: f.url.split("?")[0] },
            action: { type: "map_local", path: "" },
          });
          setTimeout(() => $("#rf-local-path")?.focus(), 20);
        }
      } else if (act === "copy-url") {
        const f = state.flows.find((x) => x.id === fid);
        if (f) {
          await navigator.clipboard.writeText(f.url);
          toast("Copied URL");
        }
      }
    } catch (err) {
      toast(err.message);
    }
  });

  // Expose native desktop menu bridge (called by Tauri macOS Menu Bar)
  window.__spiderMenu = {
    openSettings: () => openSettingsModal(),
    openPhone: () => {
      loadSetup();
      $("#cert-modal").classList.remove("hidden");
    },
    toggleTheme: () => {
      applyTheme(state.theme === "dark" ? "light" : "dark");
      toast(state.theme === "dark" ? "Dark theme" : "Light theme");
    },
    toggleSidebar: () => setSidebarCollapsed(!state.sidebarCollapsed),
    toggleRecording: () => $("#btn-recording").click(),
    toggleLan: () => toggleLan(),
    toggleSysproxy: () => $("#btn-sysproxy").click(),
    copyProxy: () => $("#btn-copy-proxy").click(),
    newRule: () => {
      switchTab("rules");
      openRuleModal();
    },
    clearFlows: () => $("#btn-clear-flows").click(),
  };

  $("#btn-expand-all").addEventListener("click", () => {
    const tree = buildFlowTree(state.flows);
    collectAllKeys(tree).forEach((k) => state.expanded.add(k));
    renderFlows();
  });
  $("#btn-collapse-all").addEventListener("click", () => {
    state.expanded.clear();
    renderFlows();
  });

  $("#btn-export-har").addEventListener("click", () => {
    const p = flowQueryParams(0);
    p.set("download", "1");
    window.location.href = `/api/v1/flows/export.har?${p.toString()}`;
  });
  $("#btn-import-har").addEventListener("click", () => $("#file-import-har").click());
  $("#file-import-har").addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    try {
      const text = await file.text();
      const res = await api("/api/v1/flows/import.har", { method: "POST", body: JSON.parse(text) });
      toast(`Imported ${res.imported} flows`);
      await loadFlows(false);
    } catch (err) {
      toast(`HAR import failed: ${err.message}`);
    }
  });

  $("#btn-load-more").addEventListener("click", () => loadFlows(true));

  $("#flows-tree").addEventListener("click", (e) => {
    const leaf = e.target.closest("[data-fid]");
    if (leaf) {
      selectFlow(leaf.dataset.fid);
      return;
    }
    const dir = e.target.closest("[data-node]");
    if (dir) {
      const k = dir.dataset.node;
      if (state.expanded.has(k)) state.expanded.delete(k);
      else state.expanded.add(k);
      renderFlows();
    }
  });
  $("#flows-seq").addEventListener("click", (e) => {
    const row = e.target.closest("[data-fid]");
    if (row) selectFlow(row.dataset.fid);
  });

  // Rules controls
  $("#r-status-pills").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-rstatus]");
    if (!b) return;
    state.rulesStatusFilter = b.dataset.rstatus;
    $$("#r-status-pills .seg-btn").forEach((x) => x.classList.toggle("active", x === b));
    loadRules();
  });
  $("#r-group").addEventListener("input", () => {
    clearTimeout(filterTimer);
    filterTimer = setTimeout(loadRules, 180);
  });

  $("#btn-export-yaml").addEventListener("click", () => {
    const p = new URLSearchParams({ download: "1" });
    if ($("#r-group").value.trim()) p.set("group", $("#r-group").value.trim());
    window.location.href = `/api/v1/rules/export.yaml?${p.toString()}`;
  });
  $("#btn-import-yaml").addEventListener("click", () => $("#file-import-yaml").click());
  $("#file-import-yaml").addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    try {
      const text = await file.text();
      const res = await api("/api/v1/rules/import.yaml", { method: "POST", body: { yaml: text } });
      toast(`Imported ${res.loaded} rules`);
      await loadRules();
    } catch (err) {
      toast(`YAML import failed: ${err.message}`);
    }
  });

  $("#rules-tbody").addEventListener("change", (e) => {
    const cb = e.target.closest("input.r-check");
    if (!cb) return;
    if (cb.checked) state.selectedRuleIds.add(cb.dataset.rid);
    else state.selectedRuleIds.delete(cb.dataset.rid);
    renderRules();
  });
  $("#r-select-all").addEventListener("change", (e) => {
    if (e.target.checked) state.rules.forEach((r) => state.selectedRuleIds.add(r.id));
    else state.selectedRuleIds.clear();
    renderRules();
  });

  async function runBulkRules(op) {
    const ids = [...state.selectedRuleIds];
    if (!ids.length) return;
    try {
      const r = await api("/api/v1/rules/batch", { method: "POST", body: { op, ids } });
      if (op === "delete") {
        state.selectedRuleIds.clear();
        toast(`Deleted ${r.deleted} rules`);
      } else if (op === "enable") toast(`Enabled ${r.enabled} rules`);
      else if (op === "disable") toast(`Disabled ${r.disabled} rules`);
      await loadRules();
    } catch (err) {
      toast(err.message);
    }
  }
  $("#btn-bulk-enable").addEventListener("click", () => runBulkRules("enable"));
  $("#btn-bulk-disable").addEventListener("click", () => runBulkRules("disable"));
  $("#btn-bulk-del").addEventListener("click", () => runBulkRules("delete"));

  $("#rules-tbody").addEventListener("click", async (e) => {
    if (e.target.closest("input.r-check")) return;
    const btn = e.target.closest("button[data-act]");
    const tr = e.target.closest("tr[data-rid]");
    if (!btn || !tr) return;
    const rid = tr.dataset.rid;
    const rule = state.rules.find((r) => r.id === rid);
    const act = btn.dataset.act;
    try {
      if (act === "hits") {
        await openHitsModal(rid);
      } else if (act === "solo") {
        const res = await api(`/api/v1/rules/${rid}/solo`, { method: "POST", body: {} });
        toast(`Solo ${rid} (disabled ${res.disabled.length})`);
        loadRules();
      } else if (act === "toggle") {
        await api(`/api/v1/rules/${rid}`, { method: "PATCH", body: { enabled: !rule.enabled } });
        toast(`${rid} ${rule.enabled ? "disabled" : "enabled"}`);
        loadRules();
      } else if (act === "edit") {
        openRuleModal(rule);
      } else if (act === "del") {
        await api(`/api/v1/rules/${rid}`, { method: "DELETE" });
        state.selectedRuleIds.delete(rid);
        toast(`Deleted ${rid}`);
        loadRules();
      }
    } catch (err) {
      toast(err.message);
    }
  });

  $("#hits-modal-body").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-jump-flow]");
    if (!b) return;
    $("#hits-modal").classList.add("hidden");
    selectFlow(b.dataset.jumpFlow);
  });

  $("#replay-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const errEl = $("#rp-error");
    errEl.classList.add("hidden");
    try {
      const fid = $("#rp-id").value;
      const headers = $("#rp-headers").value.trim() ? JSON.parse($("#rp-headers").value) : {};
      const res = await api(`/api/v1/flows/${fid}/replay`, {
        method: "POST",
        body: {
          method: $("#rp-method").value,
          url: $("#rp-url").value.trim(),
          headers,
          body: $("#rp-body").value,
        },
      });
      $("#replay-modal").classList.add("hidden");
      toast(`Replayed → ${res.status}${res.flow ? ` (${res.flow.id})` : ""}`);
      if (res.flow) selectFlow(res.flow.id);
    } catch (err) {
      errEl.textContent = err.message;
      errEl.classList.remove("hidden");
    }
  });

  $("#btn-run-diff").addEventListener("click", runDiff);

  $("#btn-settings").addEventListener("click", () => openSettingsModal(false));
  $("#btn-upstream-shortcut").addEventListener("click", () => openSettingsModal(true));
  $("#btn-detect-upstream").addEventListener("click", async () => {
    const btn = $("#btn-detect-upstream");
    const box = $("#sf-upstream-candidates");
    btn.disabled = true;
    btn.textContent = "Detecting...";
    try {
      const res = await api("/api/v1/setup/detect-upstream");
      const list = res.candidates || [];
      if (!list.length) {
        box.innerHTML = `<span class="muted" style="font-size:12px">No local proxy detected (enter your proxy's HTTP/mixed port manually, e.g. http://127.0.0.1:7890).</span>`;
        box.classList.remove("hidden");
      } else {
        $("#sf-upstream").value = list[0].url;
        box.innerHTML = list
          .map(
            (c) =>
              `<button type="button" class="btn btn-outline btn-sm mono" data-pick-upstream="${esc(c.url)}">${esc(c.url)} · ${esc(c.source)}</button>`
          )
          .join("");
        box.classList.remove("hidden");
        toast(`Detected ${list[0].source}`);
      }
    } catch (err) {
      toast(err.message);
    } finally {
      btn.disabled = false;
      btn.textContent = "Detect Proxy";
    }
  });
  $("#sf-upstream-candidates").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-pick-upstream]");
    if (b) $("#sf-upstream").value = b.dataset.pickUpstream;
  });

  $("#settings-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const updated = await api("/api/v1/settings", {
        method: "PATCH",
        body: {
          upstream_proxy: $("#sf-upstream").value.trim(),
          upstream_auth: $("#sf-upstream-auth").value.trim(),
          upstream_bypass: $("#sf-upstream-bypass").value,
          ssl_passthrough: $("#sf-ssl").value,
          include_hosts: $("#sf-inc").value,
          exclude_hosts: $("#sf-exch").value,
          exclude_paths: $("#sf-excp").value,
          max_flows: Number($("#sf-max").value || 0),
          active_session: $("#sf-session").value.trim() || "default",
          exclude_static: $("#sf-static").checked,
          redact: $("#sf-redact").checked,
        },
      });
      $("#settings-modal").classList.add("hidden");
      renderUpstreamUI(updated.upstream_proxy);
      toast(updated.upstream_proxy ? `Settings saved (Upstream → ${updated.upstream_proxy})` : "Settings saved");
      await loadSettings();
    } catch (err) {
      toast(err.message);
    }
  });

  $("#btn-recording").addEventListener("click", async () => {
    try {
      const next = !state.settings?.recording;
      state.settings = await api("/api/v1/settings", { method: "PATCH", body: { recording: next } });
      renderRecordingUI(next);
      toast(next ? "Recording ON" : "Recording OFF (mock rules stay active)");
    } catch (err) {
      toast(err.message);
    }
  });

  $("#btn-clear-flows").addEventListener("click", async () => {
    await api("/api/v1/flows", { method: "DELETE" });
    toast("Cleared all flows");
  });

  $("#btn-new-rule").addEventListener("click", () => openRuleModal());
  $("#rf-type").addEventListener("change", syncActionFields);
  $("#rule-form").addEventListener("submit", saveRuleForm);

  // Native local file/folder picker for Map Local + live path status
  function renderLocalPathStat(info) {
    const el = $("#rf-local-stat");
    const dirOpts = $("#rf-local-dir-opts");
    if (!info || !info.path) {
      el.classList.add("hidden");
      el.textContent = "";
      dirOpts?.classList.remove("dir-opts-dim");
      return;
    }
    el.classList.remove("hidden", "ok-file", "ok-dir", "warn");
    if (info.is_file) {
      el.classList.add("ok-file");
      el.textContent = `✓ File · ${fmtSize(info.size ?? 0)} (reads live from disk on each request)`;
      dirOpts?.classList.add("dir-opts-dim");
    } else if (info.is_dir) {
      el.classList.add("ok-dir");
      el.textContent = "✓ Folder (maps URL paths to files inside this directory)";
      dirOpts?.classList.remove("dir-opts-dim");
    } else {
      el.classList.add("warn");
      el.textContent = "⚠ Path does not exist yet (will return 404 unless Fallback is enabled)";
      dirOpts?.classList.remove("dir-opts-dim");
    }
  }

  let localStatTimer;
  async function refreshLocalPathStat(rawPath) {
    const p = (rawPath || "").trim();
    if (!p) {
      renderLocalPathStat(null);
      return;
    }
    try {
      const info = await api("/api/v1/fs/stat", { method: "POST", body: { path: p } });
      if ($("#rf-local-path").value.trim() === p) renderLocalPathStat(info);
    } catch {
      renderLocalPathStat(null);
    }
  }

  $("#rf-local-path").addEventListener("input", () => {
    clearTimeout(localStatTimer);
    localStatTimer = setTimeout(() => refreshLocalPathStat($("#rf-local-path").value), 220);
  });

  async function pickLocalPath(kind) {
    const bFile = $("#btn-pick-local-file");
    const bDir = $("#btn-pick-local-dir");
    const activeBtn = kind === "dir" ? bDir : bFile;
    const origText = activeBtn.textContent;
    bFile.disabled = true;
    bDir.disabled = true;
    activeBtn.textContent = "Opening...";
    try {
      const res = await api("/api/v1/fs/pick", {
        method: "POST",
        body: { kind, initial_path: $("#rf-local-path").value.trim() || null },
      });
      if (!res.canceled && res.path) {
        $("#rf-local-path").value = res.path;
        renderLocalPathStat(res);
      }
    } catch (err) {
      toast(err.message);
    } finally {
      bFile.disabled = false;
      bDir.disabled = false;
      activeBtn.textContent = origText;
    }
  }
  $("#btn-pick-local-file").addEventListener("click", () => pickLocalPath("file"));
  $("#btn-pick-local-dir").addEventListener("click", () => pickLocalPath("dir"));

  // Reusable "Load File..." & "Format JSON" helpers across all body/payload textareas
  let pendingFileTarget = null;
  const EXT_MIME = {
    ".json": "application/json; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".htm": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".xml": "application/xml; charset=utf-8",
    ".svg": "image/svg+xml; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
  };
  $$("[data-load-file]").forEach((btn) => {
    btn.addEventListener("click", () => {
      pendingFileTarget = {
        targetSel: btn.dataset.loadFile,
        autoCtSel: btn.dataset.autoCt || null,
      };
      $("#file-load-text").click();
    });
  });
  $("#file-load-text").addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file || !pendingFileTarget) return;
    const { targetSel, autoCtSel } = pendingFileTarget;
    pendingFileTarget = null;
    try {
      const text = await file.text();
      const ta = $(targetSel);
      if (ta) ta.value = text;
      if (autoCtSel) {
        const hdrEl = $(autoCtSel);
        if (hdrEl && !hdrEl.value.trim()) {
          const m = file.name.toLowerCase().match(/\.[a-z0-9]+$/);
          const ct = m && EXT_MIME[m[0]];
          if (ct) hdrEl.value = JSON.stringify({ "Content-Type": ct });
        }
      }
      toast(`Loaded ${file.name} (${fmtSize(file.size)})`);
    } catch (err) {
      toast(`Failed to read file: ${err.message}`);
    }
  });

  $$("[data-fmt-json]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const ta = $(btn.dataset.fmtJson);
      if (!ta) return;
      try {
        ta.value = JSON.stringify(JSON.parse(ta.value), null, 2);
      } catch {
        toast("Not valid JSON");
      }
    });
  });

  $("#btn-disable-all").addEventListener("click", async () => {
    const r = await api("/api/v1/rules?disable_only=1", { method: "DELETE" });
    toast(`Disabled ${r.disabled} rules`);
    loadRules();
  });

  $("#btn-clear-rules").addEventListener("click", async () => {
    try {
      const grp = $("#r-group").value.trim();
      const r = await api(`/api/v1/rules${grp ? `?group=${encodeURIComponent(grp)}` : ""}`, { method: "DELETE" });
      state.selectedRuleIds.clear();
      toast(`Cleared ${r.deleted} rules`);
      await loadRules();
    } catch (err) {
      toast(err.message);
    }
  });

  async function toggleLan() {
    try {
      const next = !state.setup?.lan_enabled;
      await api("/api/v1/setup/lan", { method: "POST", body: { enabled: next } });
      toast(next ? "LAN ON (0.0.0.0)" : "LAN OFF (127.0.0.1)");
      await loadSetup();
    } catch (err) {
      toast(err.message);
    }
  }

  $("#btn-sysproxy").addEventListener("click", async () => {
    try {
      const next = !state.setup?.sysproxy?.enabled;
      await api("/api/v1/setup/sysproxy", { method: "POST", body: { enabled: next } });
      toast(next ? "System Proxy ON" : "System Proxy OFF");
      await loadSetup();
    } catch (err) {
      toast(err.message);
    }
  });
  $("#btn-lan").addEventListener("click", toggleLan);
  $("#btn-setup-lan-toggle").addEventListener("click", toggleLan);

  $("#btn-install-macos-cert").addEventListener("click", async () => {
    try {
      await api("/api/v1/setup/cert-install", { method: "POST", body: {} });
      toast("CA 证书已安装并信任");
    } catch (err) {
      toast(err.message);
    }
  });

  $("#btn-refresh-adb").addEventListener("click", () => loadSetup().then(() => toast("已刷新 ADB 设备")));
  $("#adb-list").addEventListener("click", async (e) => {
    const btn = e.target.closest("button[data-adb]");
    const item = e.target.closest("[data-serial]");
    if (!btn || !item) return;
    const serial = item.dataset.serial;
    const act = btn.dataset.adb;
    try {
      if (act === "push") {
        const r = await api("/api/v1/setup/adb/push-cert", { method: "POST", body: { serial } });
        toast(`已推送到 ${r.remote_path}`);
      } else if (act === "rev-on") {
        await api("/api/v1/setup/adb/reverse", { method: "POST", body: { serial, enabled: true } });
        toast("Android USB 反向代理已开启");
      } else if (act === "rev-off") {
        await api("/api/v1/setup/adb/reverse", { method: "POST", body: { serial, enabled: false } });
        toast("Android USB 反向代理已关闭");
      }
    } catch (err) {
      toast(err.message);
    }
  });

  $("#btn-copy-proxy").addEventListener("click", () => {
    navigator.clipboard.writeText(`http://${$("#proxy-addr").textContent}`);
    toast("Copied proxy URL");
  });
  $("#btn-cert-guide").addEventListener("click", () => {
    loadSetup();
    $("#cert-modal").classList.remove("hidden");
  });
  $$("[data-close]").forEach((el) =>
    el.addEventListener("click", () => $(`#${el.dataset.close}`).classList.add("hidden"))
  );

  window.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      hideAllPopovers();
      return;
    }
    if (((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "r") || e.key === "F5") {
      e.preventDefault();
      location.reload();
    }
  });

  // -------------------- Init --------------------
  renderFlowDetail();
  Promise.all([loadStatus(), loadSettings(), loadSetup(), loadFlows(), loadRules()])
    .then(connectSSE)
    .catch((err) => toast(err.message));
})();
