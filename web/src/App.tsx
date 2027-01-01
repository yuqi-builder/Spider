import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { OctagonPause, X } from "lucide-react";
import { api } from "./api";
import type {
  ActiveTab,
  BreakpointRule,
  FlowDetail,
  FlowSummary,
  InspectorLayout,
  MarkItem,
  PendingBreakpoint,
  RuleItem,
  ScriptItem,
  ScriptLogEntry,
  SetupInfo,
  SpiderSettings,
  SpiderStatus,
  WSMessage,
} from "./types";
import { Sidebar } from "./components/Sidebar";
import { FlowFilters, TrafficTable } from "./components/TrafficTable";
import { FlowInspector } from "./components/FlowInspector";
import { RulesView } from "./components/RulesView";
import { RuleModal, RuleModalDraft, ruleToDraft } from "./components/RuleModal";
import { BreakpointsView } from "./components/BreakpointsView";
import { ScriptsView } from "./components/ScriptsView";
import { ComposeInitial, ComposeModal } from "./components/ComposeModal";
import { CodegenModal } from "./components/CodegenModal";
import { DiffModal } from "./components/DiffModal";
import { SettingsModal } from "./components/SettingsModal";
import { PhoneSetupModal } from "./components/PhoneSetupModal";
import { CommandPalette, PaletteAction } from "./components/CommandPalette";
import { QuickPreview } from "./components/QuickPreview";
import { isTauriMac } from "./utils/format";

export default function App() {
  const [dark, setDark] = useState<boolean>(() => localStorage.getItem("spider.theme") === "dark");
  const [activeTab, setActiveTab] = useState<ActiveTab>("flows");
  const [sidebarWidth, setSidebarWidth] = useState(236);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [layout, setLayout] = useState<InspectorLayout>("vertical");
  const [tableRatio, setTableRatio] = useState(44); // percentage for top/left traffic table

  const [status, setStatus] = useState<SpiderStatus | null>(null);
  const [settings, setSettings] = useState<SpiderSettings | null>(null);
  const [setup, setSetup] = useState<SetupInfo | null>(null);
  const [sseConnected, setSseConnected] = useState(false);

  const [flows, setFlows] = useState<FlowSummary[]>([]);
  const [selectedHost, setSelectedHost] = useState("");
  const [filters, setFilters] = useState<FlowFilters>({
    q: "",
    searchScope: "url",
    method: "",
    status: "",
    mocked: false,
    wsOnly: false,
    llmOnly: false,
    excludeBaseline: false,
    sinceMark: "",
  });
  const [flashIds, setFlashIds] = useState<Set<string>>(new Set());

  const [selectedFlowId, setSelectedFlowId] = useState<string | null>(null);
  const [selectedFlow, setSelectedFlow] = useState<FlowDetail | null>(null);
  const [selectedShape, setSelectedShape] = useState<any>(null);
  const [selectedWs, setSelectedWs] = useState<WSMessage[]>([]);

  const [rules, setRules] = useState<RuleItem[]>([]);
  const [marks, setMarks] = useState<MarkItem[]>([]);
  const [bpRules, setBpRules] = useState<BreakpointRule[]>([]);
  const [bpPending, setBpPending] = useState<PendingBreakpoint[]>([]);
  const [scripts, setScripts] = useState<ScriptItem[]>([]);
  const [scriptLogs, setScriptLogs] = useState<ScriptLogEntry[]>([]);

  // Modals & prefill state
  const [ruleModal, setRuleModal] = useState<{ open: boolean; draft: RuleModalDraft | null }>({ open: false, draft: null });
  const [composeModal, setComposeModal] = useState<{ open: boolean; initial: ComposeInitial | null }>({ open: false, initial: null });
  const [codegenFlowId, setCodegenFlowId] = useState<string | null>(null);
  const [diffFlowA, setDiffFlowA] = useState<string | null>(null);
  const [settingsModal, setSettingsModal] = useState<{ open: boolean; tab: string }>({ open: false, tab: "general" });
  const [phoneOpen, setPhoneOpen] = useState(false);
  const [cmdOpen, setCmdOpen] = useState(false);
  const [hitsModal, setHitsModal] = useState<{ id: string; hits: number; flows: string[] } | null>(null);
  const [bpPrefill, setBpPrefill] = useState<string | undefined>(undefined);
  const [scriptPrefill, setScriptPrefill] = useState<string | undefined>(undefined);

  const [toast, setToast] = useState<string>("");
  const toastTimer = useRef<number | null>(null);
  const searchInputRef = useRef<HTMLInputElement | null>(null);
  const splitContainerRef = useRef<HTMLDivElement | null>(null);
  const macTitlebar = useMemo(() => isTauriMac(), []);

  const showToast = useCallback((msg: string) => {
    setToast(msg);
    if (toastTimer.current) window.clearTimeout(toastTimer.current);
    toastTimer.current = window.setTimeout(() => setToast(""), 2600);
  }, []);

  const copyText = useCallback(
    (text: string, label = "Copied") => {
      navigator.clipboard?.writeText(text).then(() => showToast(label)).catch(() => showToast("Copy failed"));
    },
    [showToast]
  );

  // Sync theme attribute
  useEffect(() => {
    document.documentElement.setAttribute("data-theme", dark ? "dark" : "light");
    localStorage.setItem("spider.theme", dark ? "dark" : "light");
  }, [dark]);

  // Load core data
  const refreshStatusAndSettings = useCallback(async () => {
    const [st, cfg] = await Promise.all([
      api.get<SpiderStatus>("/api/v1/status"),
      api.get<SpiderSettings>("/api/v1/settings"),
    ]);
    setStatus(st);
    setSettings(cfg);
  }, []);

  const refreshSetup = useCallback(async () => {
    try {
      const s = await api.get<SetupInfo>("/api/v1/setup");
      setSetup(s);
    } catch {
      // ignore
    }
  }, []);

  const refreshFlows = useCallback(async () => {
    try {
      const params: Record<string, any> = { limit: 500 };
      if (selectedHost) params.host = selectedHost;
      const qTrim = filters.q.trim();
      if (qTrim) {
        if (filters.searchScope === "body") params.body_q = qTrim;
        else if (filters.searchScope === "headers") params.header_q = qTrim;
        else params.q = qTrim;
      }
      if (filters.method) params.method = filters.method;
      if (filters.status) params.status = filters.status;
      if (filters.mocked) params.mocked = "1";
      if (filters.wsOnly) params.ws_only = "1";
      if (filters.llmOnly) params.llm_only = "1";
      if (filters.excludeBaseline) params.exclude_baseline = "1";
      if (filters.sinceMark) params.since_mark = filters.sinceMark;
      const data = await api.get<{ items: FlowSummary[] }>("/api/v1/flows", params);
      setFlows(data.items || []);
    } catch {
      // ignore
    }
  }, [selectedHost, filters]);

  const refreshRules = useCallback(async () => {
    try {
      const data = await api.get<{ items: RuleItem[] }>("/api/v1/rules");
      setRules(data.items || []);
    } catch {
      // ignore
    }
  }, []);

  const refreshMarks = useCallback(async () => {
    try {
      const data = await api.get<{ items: MarkItem[] }>("/api/v1/marks");
      setMarks(data.items || []);
    } catch {
      // ignore
    }
  }, []);

  const refreshBreakpoints = useCallback(async () => {
    try {
      const [r, p] = await Promise.all([
        api.get<{ items: BreakpointRule[] }>("/api/v1/breakpoints"),
        api.get<{ items: PendingBreakpoint[] }>("/api/v1/breakpoints/pending"),
      ]);
      setBpRules(r.items || []);
      setBpPending(p.items || []);
    } catch {
      // ignore
    }
  }, []);

  const refreshScripts = useCallback(async () => {
    try {
      const [s, l] = await Promise.all([
        api.get<{ items: ScriptItem[] }>("/api/v1/scripts"),
        api.get<{ items: ScriptLogEntry[] }>("/api/v1/scripts/logs", { limit: 200 }),
      ]);
      setScripts(s.items || []);
      setScriptLogs(l.items || []);
    } catch {
      // ignore
    }
  }, []);

  // Initial bootstrap
  useEffect(() => {
    refreshStatusAndSettings();
    refreshSetup();
    refreshRules();
    refreshMarks();
    refreshBreakpoints();
    refreshScripts();
  }, [refreshStatusAndSettings, refreshSetup, refreshRules, refreshMarks, refreshBreakpoints, refreshScripts]);

  useEffect(() => {
    const t = window.setTimeout(refreshFlows, 80);
    return () => window.clearTimeout(t);
  }, [refreshFlows]);

  // Load selected flow detail
  const loadFlowDetail = useCallback(async (id: string, maxBytes = 65536) => {
    try {
      const detail = await api.get<FlowDetail>(`/api/v1/flows/${id}`, { max_bytes: maxBytes });
      setSelectedFlow(detail);
      setSelectedShape(null);
      if (detail.is_websocket) {
        const ws = await api.get<{ items: WSMessage[] }>(`/api/v1/flows/${id}/ws`);
        setSelectedWs(ws.items || []);
      } else {
        setSelectedWs([]);
      }
    } catch {
      setSelectedFlow(null);
    }
  }, []);

  useEffect(() => {
    if (selectedFlowId) loadFlowDetail(selectedFlowId);
    else {
      setSelectedFlow(null);
      setSelectedShape(null);
      setSelectedWs([]);
    }
  }, [selectedFlowId, loadFlowDetail]);

  // SSE Live Stream
  useEffect(() => {
    const es = new EventSource("/api/v1/flows/stream");
    es.onopen = () => setSseConnected(true);
    es.onerror = () => setSseConnected(false);

    es.addEventListener("flow", (ev) => {
      try {
        const item = JSON.parse((ev as MessageEvent).data) as FlowSummary;
        setFlows((prev) => {
          // If active filters are set, simply check host/method quickly or let refresh handle complex ones
          if (selectedHost && item.host !== selectedHost) return prev;
          if (filters.method && item.method !== filters.method) return prev;
          if (filters.mocked && !item.mocked_by) return prev;
          if (filters.wsOnly && !item.is_websocket) return prev;
          if (filters.llmOnly && !item.llm) return prev;
          if (filters.q && filters.searchScope !== "url") return prev;
          if (filters.q && !`${item.host}${item.path}`.toLowerCase().includes(filters.q.toLowerCase())) return prev;
          const without = prev.filter((x) => x.id !== item.id);
          return [item, ...without].slice(0, 1000);
        });
        setFlashIds((prev) => {
          const next = new Set(prev);
          next.add(item.id);
          return next;
        });
        window.setTimeout(() => {
          setFlashIds((prev) => {
            const next = new Set(prev);
            next.delete(item.id);
            return next;
          });
        }, 1250);
      } catch {
        // ignore
      }
    });

    es.addEventListener("clear", () => {
      setFlows([]);
      setSelectedFlowId(null);
    });

    es.addEventListener("har_import", () => refreshFlows());
    es.addEventListener("rule", () => {
      refreshRules();
      refreshStatusAndSettings();
    });
    es.addEventListener("settings", (ev) => {
      try {
        setSettings(JSON.parse((ev as MessageEvent).data));
      } catch {
        refreshStatusAndSettings();
      }
    });
    es.addEventListener("mark", () => refreshMarks());
    es.addEventListener("ws_message", (ev) => {
      try {
        const msg = JSON.parse((ev as MessageEvent).data) as WSMessage & { flow_id: string };
        setSelectedWs((prev) => (selectedFlowId === msg.flow_id ? [...prev, msg] : prev));
      } catch {
        // ignore
      }
    });
    es.addEventListener("breakpoint_hit", (ev) => {
      try {
        const snap = JSON.parse((ev as MessageEvent).data) as PendingBreakpoint;
        setBpPending((prev) => [...prev.filter((p) => p.id !== snap.id), snap]);
        showToast(`Breakpoint paused: ${snap.request.method} ${snap.request.path}`);
      } catch {
        refreshBreakpoints();
      }
    });
    es.addEventListener("breakpoint_resolved", (ev) => {
      try {
        const data = JSON.parse((ev as MessageEvent).data);
        setBpPending((prev) => prev.filter((p) => p.id !== data.id));
      } catch {
        refreshBreakpoints();
      }
    });
    es.addEventListener("breakpoint_rule", () => refreshBreakpoints());
    es.addEventListener("script", () => refreshScripts());
    es.addEventListener("script_log", (ev) => {
      try {
        const entry = JSON.parse((ev as MessageEvent).data) as ScriptLogEntry;
        setScriptLogs((prev) => [...prev.slice(-199), entry]);
      } catch {
        // ignore
      }
    });

    return () => es.close();
  }, [
    selectedHost,
    filters.method,
    filters.mocked,
    filters.wsOnly,
    filters.llmOnly,
    filters.q,
    filters.searchScope,
    selectedFlowId,
    refreshFlows,
    refreshRules,
    refreshStatusAndSettings,
    refreshMarks,
    refreshBreakpoints,
    refreshScripts,
    showToast,
  ]);

  // Quick toggles
  const toggleRecording = useCallback(async () => {
    const next = !(settings?.recording ?? true);
    const updated = await api.patch<SpiderSettings>("/api/v1/settings", { recording: next });
    setSettings(updated);
    showToast(`Recording ${next ? "ON" : "OFF"}`);
  }, [settings, showToast]);

  const toggleNoCache = useCallback(async () => {
    const next = !(settings?.no_caching ?? false);
    const updated = await api.patch<SpiderSettings>("/api/v1/settings", { no_caching: next });
    setSettings(updated);
    showToast(`No Caching ${next ? "ON" : "OFF"}`);
  }, [settings, showToast]);

  const toggleLocalCapture = useCallback(async () => {
    const next = !(settings?.local_capture ?? false);
    try {
      const updated = await api.patch<SpiderSettings>("/api/v1/settings", { local_capture: next });
      setSettings(updated);
      showToast(`Local Capture ${next ? "ON" : "OFF"}`);
    } catch (e: any) {
      showToast(e?.message || "Local capture toggle failed");
    }
  }, [settings, showToast]);

  const toggleLan = useCallback(async () => {
    const next = !(setup?.lan_enabled ?? false);
    try {
      await api.post("/api/v1/setup/lan", { enabled: next });
      await Promise.all([refreshSetup(), refreshStatusAndSettings()]);
      showToast(`LAN Access ${next ? "ON (0.0.0.0)" : "OFF (127.0.0.1)"}`);
    } catch (e: any) {
      showToast(e?.message || "LAN toggle failed");
    }
  }, [setup, refreshSetup, refreshStatusAndSettings, showToast]);

  const toggleSysproxy = useCallback(async () => {
    const next = !(setup?.sysproxy?.enabled ?? false);
    try {
      await api.post("/api/v1/setup/sysproxy", { enabled: next });
      await refreshSetup();
      showToast(`System Proxy ${next ? "ON" : "OFF"}`);
    } catch (e: any) {
      showToast(e?.message || "System proxy failed");
    }
  }, [setup, refreshSetup, showToast]);

  const clearFlows = useCallback(async () => {
    await api.delete("/api/v1/flows");
    setFlows([]);
    setSelectedFlowId(null);
    showToast("Cleared captured flows");
  }, [showToast]);

  // Flow actions (context menu + inspector buttons)
  const handleFlowAction = useCallback(
    async (action: string, flow: FlowSummary | FlowDetail) => {
      const cleanUrl = (flow.url || "").split("?")[0];
      if (action === "copy-url") {
        copyText(flow.url, "Copied URL");
      } else if (action === "curl") {
        const res = await api.get<{ curl: string }>(`/api/v1/flows/${flow.id}/curl`);
        copyText(res.curl, "Copied cURL command");
      } else if (action === "codegen") {
        setCodegenFlowId(flow.id);
      } else if (action === "diff") {
        setDiffFlowA(flow.id);
      } else if (action === "replay") {
        try {
          const res = await api.post(`/api/v1/flows/${flow.id}/replay`, {});
          showToast(`Replayed -> HTTP ${res.status}${res.flow?.id ? ` (${res.flow.id})` : ""}`);
          if (res.flow?.id) setSelectedFlowId(res.flow.id);
        } catch (e: any) {
          showToast(e?.message || "Replay failed");
        }
      } else if (action === "edit-replay") {
        const detail = await api.get<FlowDetail>(`/api/v1/flows/${flow.id}`, { max_bytes: 0 });
        const hdrs = Object.fromEntries(
          (detail.request?.headers || []).filter(([k]) => !["host", "content-length", "connection"].includes(k.toLowerCase()))
        );
        setComposeModal({
          open: true,
          initial: {
            replayFlowId: flow.id,
            method: detail.method,
            url: detail.url,
            headers: JSON.stringify(hdrs, null, 2),
            body: detail.request?.body?.text || "",
          },
        });
      } else if (action === "vcr") {
        try {
          const rule = await api.post<RuleItem>(`/api/v1/rules/vcr-from-flow/${flow.id}`, {});
          refreshRules();
          showToast(`Saved VCR mock ${rule.id} (${rule.name || flow.id})`);
        } catch (e: any) {
          showToast(e?.message || "Failed to save VCR mock");
        }
      } else if (action === "mock") {
        const detail = await api.get<FlowDetail>(`/api/v1/flows/${flow.id}`, { max_bytes: 65536 });
        setRuleModal({
          open: true,
          draft: {
            name: `Mock ${detail.path.slice(0, 28)}`,
            method: detail.method,
            url: cleanUrl,
            actionType: "replace",
            status: String(detail.status ?? 200),
            body: detail.response?.body?.text || "",
          },
        });
      } else if (action === "map-local") {
        setRuleModal({
          open: true,
          draft: {
            name: `Map Local ${flow.path.slice(0, 28)}`,
            method: flow.method,
            url: cleanUrl,
            actionType: "map_local",
          },
        });
      } else if (action === "breakpoint") {
        setBpPrefill(`${flow.method} ${cleanUrl}`);
        setActiveTab("breakpoints");
      } else if (action === "script") {
        setScriptPrefill(`${flow.method} ${cleanUrl}`);
        setActiveTab("scripts");
      }
    },
    [copyText, showToast]
  );

  // Command palette actions
  const paletteActions = useMemo<PaletteAction[]>(
    () => [
      { id: "compose", label: "Compose New Request / Import cURL", group: "Traffic", shortcut: "⌘⇧N", run: () => setComposeModal({ open: true, initial: null }) },
      { id: "new-rule", label: "Create New Mock Rule", group: "Rules", shortcut: "⌘N", run: () => setRuleModal({ open: true, draft: null }) },
      { id: "tab-flows", label: "Switch to Traffic", group: "Navigation", run: () => setActiveTab("flows") },
      { id: "tab-rules", label: "Switch to Mock Rules", group: "Navigation", run: () => setActiveTab("rules") },
      { id: "tab-bp", label: "Switch to Breakpoints", group: "Navigation", run: () => setActiveTab("breakpoints") },
      { id: "tab-scripts", label: "Switch to Python Scripts", group: "Navigation", run: () => setActiveTab("scripts") },
      { id: "rec", label: `Toggle Recording (currently ${settings?.recording ? "ON" : "OFF"})`, group: "Proxy", run: toggleRecording },
      { id: "nocache", label: `Toggle No Caching (currently ${settings?.no_caching ? "ON" : "OFF"})`, group: "Proxy", run: toggleNoCache },
      { id: "sysproxy", label: `Toggle System Proxy (currently ${setup?.sysproxy?.enabled ? "ON" : "OFF"})`, group: "Proxy", run: toggleSysproxy },
      { id: "lan", label: `Toggle LAN Access (currently ${setup?.lan_enabled ? "ON" : "OFF"})`, group: "Proxy", run: toggleLan },
      { id: "localcap", label: `Toggle Local Capture (currently ${settings?.local_capture ? "ON" : "OFF"})`, group: "Proxy", run: toggleLocalCapture },
      { id: "phone", label: "Open Connect Phone, Simulators & Terminal", group: "Setup", run: () => setPhoneOpen(true) },
      { id: "settings", label: "Open Settings", group: "Setup", shortcut: "⌘,", run: () => setSettingsModal({ open: true, tab: "general" }) },
      { id: "upstream", label: "Configure Upstream Proxy (Clash / V2Ray)", group: "Setup", run: () => setSettingsModal({ open: true, tab: "upstream" }) },
      { id: "throttle", label: "Configure Network Throttling / DNS Spoofing", group: "Setup", run: () => setSettingsModal({ open: true, tab: "network" }) },
      { id: "clear", label: "Clear Captured Flows", group: "Traffic", run: clearFlows },
      { id: "theme", label: `Switch to ${dark ? "Light" : "Dark"} Theme`, group: "View", shortcut: "⌘⇧L", run: () => setDark((d) => !d) },
      { id: "layout", label: "Toggle Vertical / Horizontal Split Layout", group: "View", run: () => setLayout((l) => (l === "vertical" ? "split" : "vertical")) },
      { id: "sidebar", label: "Toggle Sidebar", group: "View", shortcut: "⌘B", run: () => setSidebarCollapsed((c) => !c) },
    ],
    [settings, setup, dark, toggleRecording, toggleNoCache, toggleSysproxy, toggleLan, toggleLocalCapture, clearFlows]
  );

  // Global keyboard shortcuts
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const mod = e.metaKey || e.ctrlKey;
      if (mod && (e.key.toLowerCase() === "k" || e.key.toLowerCase() === "p")) {
        e.preventDefault();
        setCmdOpen((o) => !o);
      } else if (mod && e.key.toLowerCase() === "b") {
        e.preventDefault();
        setSidebarCollapsed((c) => !c);
      } else if (mod && e.key === ",") {
        e.preventDefault();
        setSettingsModal({ open: true, tab: "general" });
      } else if (mod && e.key.toLowerCase() === "f" && activeTab === "flows") {
        e.preventDefault();
        searchInputRef.current?.focus();
      } else if (mod && e.shiftKey && e.key.toLowerCase() === "l") {
        e.preventDefault();
        setDark((d) => !d);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [activeTab]);

  // Tauri native menu bindings
  useEffect(() => {
    (window as any).__spiderMenu = {
      openSettings: () => setSettingsModal({ open: true, tab: "general" }),
      openPhone: () => setPhoneOpen(true),
      openCompose: () => setComposeModal({ open: true, initial: null }),
      openBreakpoints: () => setActiveTab("breakpoints"),
      openScripts: () => setActiveTab("scripts"),
      openCommandPalette: () => setCmdOpen(true),
      toggleRecording,
      toggleNoCache,
      toggleLan,
      toggleSysproxy,
      copyProxy: () => copyText(`http://${status?.proxy || "127.0.0.1:8888"}`, "Copied proxy URL"),
      clearFlows,
      newRule: () => setRuleModal({ open: true, draft: null }),
      toggleSidebar: () => setSidebarCollapsed((c) => !c),
      toggleLayout: () => setLayout((l) => (l === "vertical" ? "split" : "vertical")),
      toggleTheme: () => setDark((d) => !d),
    };
  }, [toggleRecording, toggleNoCache, toggleLan, toggleSysproxy, copyText, status, clearFlows]);

  // Resizers
  const startSidebarResize = (e: React.MouseEvent) => {
    e.preventDefault();
    const startX = e.clientX;
    const startW = sidebarWidth;
    document.body.style.userSelect = "none";
    document.body.style.cursor = "col-resize";
    const onMove = (ev: MouseEvent) => setSidebarWidth(Math.max(185, Math.min(380, startW + ev.clientX - startX)));
    const onUp = () => {
      document.body.style.userSelect = "";
      document.body.style.cursor = "";
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
    };
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
  };

  const startPaneResize = (e: React.MouseEvent) => {
    e.preventDefault();
    const box = splitContainerRef.current?.getBoundingClientRect();
    if (!box) return;
    document.body.style.userSelect = "none";
    document.body.style.cursor = layout === "vertical" ? "row-resize" : "col-resize";
    const onMove = (ev: MouseEvent) => {
      if (layout === "vertical") {
        const pct = ((ev.clientY - box.top) / box.height) * 100;
        setTableRatio(Math.max(22, Math.min(76, pct)));
      } else {
        const pct = ((ev.clientX - box.left) / box.width) * 100;
        setTableRatio(Math.max(25, Math.min(72, pct)));
      }
    };
    const onUp = () => {
      document.body.style.userSelect = "";
      document.body.style.cursor = "";
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
    };
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
  };

  return (
    <div className="h-screen w-screen flex flex-col overflow-hidden bg-[var(--bg-canvas)] text-[var(--text-primary)]">
      {/* Unified macOS Native Overlay Titlebar (full-width draggable) */}
      {macTitlebar && (
        <div
          data-tauri-drag-region
          className="h-8 shrink-0 flex items-center justify-center relative border-b border-[var(--border-subtle)] bg-[var(--bg-sidebar)] select-none"
        >
          <div className="pointer-events-none flex items-center gap-2 text-[11.5px] font-medium text-[var(--text-muted)]">
            <span className="font-semibold text-[var(--text-secondary)]">Spider</span>
            {status?.proxy && (
              <>
                <span>·</span>
                <span className="font-mono text-[11px]">{status.proxy}</span>
              </>
            )}
            {settings?.recording === false && (
              <span className="px-1.5 py-0.2 rounded bg-amber-500/15 text-amber-600 dark:text-amber-400 text-[10px]">
                Paused
              </span>
            )}
          </div>
        </div>
      )}

      {/* Live Breakpoint Pending Alert Banner */}
      {bpPending.length > 0 && activeTab !== "breakpoints" && (
        <div className="flex items-center justify-between px-4 py-1.5 bg-amber-500 text-white text-xs font-medium shrink-0">
          <div className="flex items-center gap-2">
            <OctagonPause className="w-4 h-4 animate-pulse" />
            <span>
              {bpPending.length} request{bpPending.length > 1 ? "s" : ""} paused at breakpoint ({bpPending[0].request.method}{" "}
              {bpPending[0].request.path})
            </span>
          </div>
          <button
            type="button"
            onClick={() => setActiveTab("breakpoints")}
            className="px-2.5 py-0.5 rounded bg-black/20 hover:bg-black/30 font-semibold"
          >
            Inspect &amp; Resume →
          </button>
        </div>
      )}

      {/* Main App Shell */}
      <div className="flex-1 min-h-0 flex overflow-hidden">
        {!sidebarCollapsed && (
          <>
            <Sidebar
              width={sidebarWidth}
              activeTab={activeTab}
              onTabChange={setActiveTab}
              flows={flows}
              selectedHost={selectedHost}
              onSelectHost={setSelectedHost}
              status={status}
              settings={settings}
              setup={setup}
              sseConnected={sseConnected}
              pendingBpCount={bpPending.length}
              dark={dark}
              onToggleTheme={() => setDark((d) => !d)}
              onCollapse={() => setSidebarCollapsed(true)}
              onToggleRecording={toggleRecording}
              onToggleNoCache={toggleNoCache}
              onToggleLan={toggleLan}
              onToggleSysproxy={toggleSysproxy}
              onToggleLocalCapture={toggleLocalCapture}
              onCopyProxy={() => copyText(`http://${status?.proxy || "127.0.0.1:8888"}`, "Copied proxy URL")}
              onOpenSettings={(tab = "general") => setSettingsModal({ open: true, tab })}
              onOpenPhone={() => setPhoneOpen(true)}
              onClearFlows={clearFlows}
              onSessionChange={async (s) => {
                const updated = await api.patch<SpiderSettings>("/api/v1/settings", { active_session: s });
                setSettings(updated);
                showToast(`Active session -> ${s}`);
              }}
              onCreateMark={async () => {
                const label = window.prompt("Mark name (e.g. before-checkout):") ?? "";
                if (label === null) return;
                const mk = await api.post<MarkItem>("/api/v1/marks", { name: label.trim() || undefined });
                refreshMarks();
                showToast(`Created mark "${mk.name}"`);
              }}
              onRecordBaseline={async () => {
                const res = await api.post("/api/v1/baseline", { since: "30s" });
                showToast(`Recorded ${res.recorded} baseline endpoint(s)`);
              }}
            />
            <div onMouseDown={startSidebarResize} className="split-handle-x" />
          </>
        )}

        {/* Right Workspace */}
        <main className="flex-1 min-w-0 min-h-0 flex flex-col overflow-hidden">
          {activeTab === "flows" && (
            <div
              ref={splitContainerRef}
              className={`flex-1 min-h-0 flex overflow-hidden ${layout === "vertical" ? "flex-col" : "flex-row"}`}
            >
              <div
                style={layout === "vertical" ? { height: `${tableRatio}%` } : { width: `${tableRatio}%` }}
                className="min-h-0 min-w-0 shrink-0 overflow-hidden"
              >
                <TrafficTable
                  flows={flows}
                  selectedFlowId={selectedFlowId}
                  onSelectFlow={setSelectedFlowId}
                  flashIds={flashIds}
                  filters={filters}
                  onFiltersChange={setFilters}
                  marks={marks}
                  sidebarCollapsed={sidebarCollapsed}
                  onExpandSidebar={() => setSidebarCollapsed(false)}
                  layout={layout}
                  onCycleLayout={() => setLayout((l) => (l === "vertical" ? "split" : "vertical"))}
                  onOpenCompose={() => setComposeModal({ open: true, initial: null })}
                  onOpenCmdPalette={() => setCmdOpen(true)}
                  onClearFlows={clearFlows}
                  onExportHar={() => window.open("/api/v1/flows/export.har?download=1", "_blank")}
                  onExportOpenApi={() => window.open("/api/v1/flows/export.openapi?download=1", "_blank")}
                  onImportHarFile={async (file) => {
                    try {
                      const json = JSON.parse(await file.text());
                      const res = await api.post("/api/v1/flows/import.har", json);
                      showToast(`Imported ${res.imported} flow(s)`);
                      refreshFlows();
                    } catch (e: any) {
                      showToast(e?.message || "HAR import failed");
                    }
                  }}
                  onContextAction={handleFlowAction}
                  searchInputRef={searchInputRef}
                />
              </div>

              <div
                onMouseDown={startPaneResize}
                className={layout === "vertical" ? "split-handle-y" : "split-handle-x"}
              />

              <div className="flex-1 min-h-0 min-w-0 overflow-hidden">
                <FlowInspector
                  flow={selectedFlow}
                  shape={selectedShape}
                  wsMessages={selectedWs}
                  dark={dark}
                  onLoadFullBody={() => selectedFlowId && loadFlowDetail(selectedFlowId, 0)}
                  onLoadShape={async () => {
                    if (!selectedFlowId || selectedShape) return;
                    const sh = await api.get(`/api/v1/flows/${selectedFlowId}`, { shape: "1" });
                    setSelectedShape(sh);
                  }}
                  onCopy={copyText}
                  onAction={(act) => selectedFlow && handleFlowAction(act, selectedFlow)}
                />
              </div>
            </div>
          )}

          {activeTab === "rules" && (
            <RulesView
              rules={rules}
              onNewRule={() => setRuleModal({ open: true, draft: null })}
              onEditRule={(r) => setRuleModal({ open: true, draft: ruleToDraft(r) })}
              onToggleRule={async (r) => {
                await api.patch(`/api/v1/rules/${r.id}`, { enabled: !r.enabled });
                refreshRules();
              }}
              onSoloRule={async (r) => {
                const res = await api.post(`/api/v1/rules/${r.id}/solo`, {});
                refreshRules();
                showToast(`Solo ${r.id} (disabled ${res.disabled.length})`);
              }}
              onDeleteRule={async (r) => {
                await api.delete(`/api/v1/rules/${r.id}`);
                refreshRules();
              }}
              onShowHits={async (r) => {
                const res = await api.get(`/api/v1/rules/${r.id}/hits`);
                setHitsModal({ id: r.id, hits: res.hits, flows: res.flows || [] });
              }}
              onDisableAll={async () => {
                await api.delete("/api/v1/rules", { disable_only: "1" });
                refreshRules();
                showToast("Disabled all rules");
              }}
              onClearAll={async () => {
                if (!window.confirm("Delete all mock rules?")) return;
                await api.delete("/api/v1/rules");
                refreshRules();
                showToast("Cleared all rules");
              }}
              onImportYaml={async (file) => {
                try {
                  const text = await file.text();
                  const res = await api.post("/api/v1/rules/import.yaml", { yaml: text });
                  refreshRules();
                  showToast(`Imported ${res.loaded} rule(s)`);
                } catch (e: any) {
                  showToast(e?.message || "YAML import failed");
                }
              }}
              onExportYaml={() => window.open("/api/v1/rules/export.yaml?download=1", "_blank")}
              onBulkOp={async (op, ids) => {
                await api.post("/api/v1/rules/batch", { op, ids });
                refreshRules();
              }}
            />
          )}

          {activeTab === "breakpoints" && (
            <BreakpointsView
              rules={bpRules}
              pending={bpPending}
              dark={dark}
              prefillMatch={bpPrefill}
              onRefresh={refreshBreakpoints}
              onToast={showToast}
            />
          )}

          {activeTab === "scripts" && (
            <ScriptsView
              scripts={scripts}
              logs={scriptLogs}
              dark={dark}
              prefillMatch={scriptPrefill}
              onRefresh={refreshScripts}
              onClearLogs={async () => {
                await api.delete("/api/v1/scripts/logs");
                setScriptLogs([]);
              }}
              onToast={showToast}
            />
          )}
        </main>
      </div>

      {/* Modals & Floating Helpers */}
      <RuleModal
        open={ruleModal.open}
        initial={ruleModal.draft}
        dark={dark}
        onClose={() => setRuleModal({ open: false, draft: null })}
        onSaved={() => {
          refreshRules();
          showToast("Rule saved");
        }}
      />

      <ComposeModal
        open={composeModal.open}
        initial={composeModal.initial}
        dark={dark}
        onClose={() => setComposeModal({ open: false, initial: null })}
        onSent={(fid) => {
          if (fid) {
            setActiveTab("flows");
            setSelectedFlowId(fid);
          }
          refreshFlows();
        }}
        onToast={showToast}
      />

      <CodegenModal
        open={Boolean(codegenFlowId)}
        flowId={codegenFlowId}
        dark={dark}
        onClose={() => setCodegenFlowId(null)}
        onCopy={copyText}
      />

      <DiffModal open={Boolean(diffFlowA)} flowA={diffFlowA || ""} flows={flows} onClose={() => setDiffFlowA(null)} />

      <SettingsModal
        open={settingsModal.open}
        initialTab={settingsModal.tab}
        settings={settings}
        onClose={() => setSettingsModal({ open: false, tab: "general" })}
        onSaved={(u) => {
          setSettings(u);
          refreshStatusAndSettings();
        }}
        onToast={showToast}
      />

      <PhoneSetupModal
        open={phoneOpen}
        setup={setup}
        onRefresh={refreshSetup}
        onToggleLan={toggleLan}
        onClose={() => setPhoneOpen(false)}
        onCopy={copyText}
        onToast={showToast}
      />

      <CommandPalette open={cmdOpen} actions={paletteActions} onClose={() => setCmdOpen(false)} />

      {hitsModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4" onClick={() => setHitsModal(null)}>
          <div className="w-full max-w-md rounded-2xl border border-[var(--border-strong)] bg-[var(--bg-elevated)] shadow-2xl p-4 space-y-3" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-semibold">Rule {hitsModal.id} Hits ({hitsModal.hits})</h3>
              <button type="button" onClick={() => setHitsModal(null)} className="p-1 rounded hover:bg-[var(--bg-hover)]">
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="flex flex-wrap gap-1.5 max-h-60 overflow-y-auto">
              {hitsModal.flows.length === 0 ? (
                <span className="text-xs text-[var(--text-muted)]">No matching flows recorded yet.</span>
              ) : (
                hitsModal.flows.map((fid) => (
                  <button
                    key={fid}
                    type="button"
                    onClick={() => {
                      setHitsModal(null);
                      setActiveTab("flows");
                      setSelectedFlowId(fid);
                    }}
                    className="px-2 py-1 rounded font-mono text-xs bg-indigo-500/10 text-indigo-600 dark:text-indigo-400 hover:bg-indigo-500/20"
                  >
                    {fid}
                  </button>
                ))
              )}
            </div>
          </div>
        </div>
      )}

      <QuickPreview onCopy={copyText} />

      {toast && (
        <div className="fixed bottom-4 right-4 z-50 px-3.5 py-2 rounded-xl bg-slate-900 dark:bg-slate-100 text-white dark:text-slate-900 text-xs font-medium shadow-xl">
          {toast}
        </div>
      )}
    </div>
  );
}
