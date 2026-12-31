import React, { useMemo, useRef, useState, useEffect } from "react";
import {
  Activity,
  ChevronDown,
  Code2,
  Globe,
  Layers,
  Moon,
  OctagonPause,
  PanelLeftClose,
  Radio,
  Search,
  Settings,
  Shield,
  Smartphone,
  Sun,
  BookmarkPlus,
  Filter,
  Trash2,
  Wifi,
  Zap,
} from "lucide-react";
import type { ActiveTab, FlowSummary, SetupInfo, SpiderSettings, SpiderStatus } from "../types";

interface SidebarProps {
  width: number;
  activeTab: ActiveTab;
  onTabChange: (tab: ActiveTab) => void;
  flows: FlowSummary[];
  selectedHost: string;
  onSelectHost: (host: string) => void;
  status: SpiderStatus | null;
  settings: SpiderSettings | null;
  setup: SetupInfo | null;
  sseConnected: boolean;
  pendingBpCount: number;
  dark: boolean;
  onToggleTheme: () => void;
  onCollapse: () => void;
  onToggleRecording: () => void;
  onToggleNoCache: () => void;
  onToggleLan: () => void;
  onToggleSysproxy: () => void;
  onToggleLocalCapture: () => void;
  onCopyProxy: () => void;
  onOpenSettings: (tab?: string) => void;
  onOpenPhone: () => void;
  onClearFlows: () => void;
  onSessionChange: (session: string) => void;
  onCreateMark: () => void;
  onRecordBaseline: () => void;
}

export const Sidebar: React.FC<SidebarProps> = ({
  width,
  activeTab,
  onTabChange,
  flows,
  selectedHost,
  onSelectHost,
  status,
  settings,
  setup,
  sseConnected,
  pendingBpCount,
  dark,
  onToggleTheme,
  onCollapse,
  onToggleRecording,
  onToggleNoCache,
  onToggleLan,
  onToggleSysproxy,
  onToggleLocalCapture,
  onCopyProxy,
  onOpenSettings,
  onOpenPhone,
  onClearFlows,
  onSessionChange,
  onCreateMark,
  onRecordBaseline,
}) => {
  const [menuOpen, setMenuOpen] = useState(false);
  const [hostFilter, setHostFilter] = useState("");
  const menuRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const onDown = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) {
        setMenuOpen(false);
      }
    };
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, []);

  const domainGroups = useMemo(() => {
    const map = new Map<string, { host: string; count: number; mocked: number; errors: number; ws: number }>();
    for (const f of flows) {
      const h = f.host || "unknown";
      let g = map.get(h);
      if (!g) {
        g = { host: h, count: 0, mocked: 0, errors: 0, ws: 0 };
        map.set(h, g);
      }
      g.count += 1;
      if (f.mocked_by) g.mocked += 1;
      if ((f.status && f.status >= 400) || f.error) g.errors += 1;
      if (f.is_websocket) g.ws += 1;
    }
    const q = hostFilter.trim().toLowerCase();
    return [...map.values()]
      .filter((g) => !q || g.host.toLowerCase().includes(q))
      .sort((a, b) => b.count - a.count || a.host.localeCompare(b.host));
  }, [flows, hostFilter]);

  const proxyAddr = status?.proxy || "127.0.0.1:8888";
  const recordingOn = settings?.recording ?? true;
  const noCacheOn = settings?.no_caching ?? false;
  const lanOn = setup?.lan_enabled ?? false;
  const sysOn = setup?.sysproxy?.enabled ?? false;
  const localCapOn = settings?.local_capture ?? false;
  const upstreamUrl = settings?.upstream_proxy || "";

  const navItems: Array<{ id: ActiveTab; label: string; icon: React.ReactNode; badge?: number; alert?: boolean }> = [
    { id: "flows", label: "Traffic", icon: <Activity className="w-3.5 h-3.5" />, badge: flows.length },
    { id: "rules", label: "Mock Rules", icon: <Layers className="w-3.5 h-3.5" />, badge: status?.rules?.active || 0 },
    {
      id: "breakpoints",
      label: "Breakpoints",
      icon: <OctagonPause className="w-3.5 h-3.5" />,
      badge: pendingBpCount > 0 ? pendingBpCount : status?.breakpoints?.enabled || 0,
      alert: pendingBpCount > 0,
    },
    { id: "scripts", label: "Scripts", icon: <Code2 className="w-3.5 h-3.5" />, badge: status?.scripts?.enabled || 0 },
  ];

  return (
    <aside
      style={{ width }}
      className="h-full shrink-0 flex flex-col bg-[var(--bg-sidebar)] select-none overflow-hidden"
    >
      {/* Brand & Quick Controls */}
      <div className="flex items-center justify-between px-2.5 py-2 border-b border-[var(--border-subtle)]">
        <div ref={menuRef} className="relative">
          <button
            type="button"
            onClick={() => setMenuOpen((o) => !o)}
            className="flex items-center gap-2 px-2 py-1 rounded-lg hover:bg-[var(--bg-hover)] transition"
          >
            <span className="w-5 h-5 rounded-md bg-gradient-to-br from-indigo-500 to-violet-600 text-white text-[11px] font-bold flex items-center justify-center shadow-sm">
              S
            </span>
            <span className="font-semibold text-[13px] tracking-tight">Spider</span>
            <span
              className={`w-1.5 h-1.5 rounded-full ${
                sseConnected ? "bg-emerald-500" : "bg-amber-400 animate-pulse"
              }`}
              title={sseConnected ? "Connected" : "Reconnecting..."}
            />
            <ChevronDown className="w-3.5 h-3.5 text-[var(--text-muted)]" />
          </button>

          {menuOpen && (
            <div className="absolute left-0 top-full mt-1.5 w-64 rounded-xl border border-[var(--border-strong)] bg-[var(--bg-elevated)] shadow-2xl p-1.5 z-50">
              <div className="flex items-center justify-between px-2.5 py-1.5 text-[11px]">
                <span className="text-[var(--text-muted)]">Proxy</span>
                <button
                  type="button"
                  onClick={() => {
                    onCopyProxy();
                    setMenuOpen(false);
                  }}
                  className="font-mono text-[11.5px] px-1.5 py-0.5 rounded bg-[var(--bg-surface)] hover:bg-[var(--bg-hover)] border border-[var(--border-subtle)]"
                  title="Click to copy"
                >
                  {proxyAddr}
                </button>
              </div>
              <div className="my-1 h-px bg-[var(--border-subtle)]" />

              <MenuToggle icon={<Radio className="w-3.5 h-3.5" />} label="Recording" on={recordingOn} onClick={onToggleRecording} />
              <MenuToggle icon={<Zap className="w-3.5 h-3.5" />} label="No Caching" on={noCacheOn} onClick={onToggleNoCache} />
              <MenuToggle icon={<Globe className="w-3.5 h-3.5" />} label="System Proxy" on={sysOn} onClick={onToggleSysproxy} />
              <MenuToggle icon={<Wifi className="w-3.5 h-3.5" />} label="LAN Access (Phone)" on={lanOn} onClick={onToggleLan} />
              <MenuToggle icon={<Shield className="w-3.5 h-3.5" />} label="Local Capture (Beta)" on={localCapOn} onClick={onToggleLocalCapture} />

              <button
                type="button"
                onClick={() => {
                  setMenuOpen(false);
                  onOpenSettings("upstream");
                }}
                className="w-full flex items-center justify-between px-2.5 py-1.5 rounded-lg hover:bg-[var(--bg-hover)] text-xs"
              >
                <span className="text-[var(--text-secondary)]">Upstream Proxy</span>
                <span className={`text-[11px] font-mono ${upstreamUrl ? "text-emerald-600 dark:text-emerald-400" : "text-[var(--text-muted)]"}`}>
                  {upstreamUrl ? upstreamUrl.replace(/^https?:\/\//, "") : "Direct"}
                </span>
              </button>

              <div className="my-1 h-px bg-[var(--border-subtle)]" />

              <button
                type="button"
                onClick={() => {
                  setMenuOpen(false);
                  onOpenPhone();
                }}
                className="w-full flex items-center gap-2 px-2.5 py-1.5 rounded-lg hover:bg-[var(--bg-hover)] text-xs"
              >
                <Smartphone className="w-3.5 h-3.5 text-[var(--text-muted)]" />
                <span>Connect Phone &amp; Simulators...</span>
              </button>
              <button
                type="button"
                onClick={() => {
                  setMenuOpen(false);
                  onOpenSettings("general");
                }}
                className="w-full flex items-center gap-2 px-2.5 py-1.5 rounded-lg hover:bg-[var(--bg-hover)] text-xs"
              >
                <Settings className="w-3.5 h-3.5 text-[var(--text-muted)]" />
                <span>Settings...</span>
                <kbd className="ml-auto text-[10px] text-[var(--text-muted)] font-mono">⌘,</kbd>
              </button>
              <button
                type="button"
                onClick={onToggleTheme}
                className="w-full flex items-center justify-between px-2.5 py-1.5 rounded-lg hover:bg-[var(--bg-hover)] text-xs"
              >
                <span className="flex items-center gap-2">
                  {dark ? <Moon className="w-3.5 h-3.5 text-[var(--text-muted)]" /> : <Sun className="w-3.5 h-3.5 text-[var(--text-muted)]" />}
                  <span>Appearance</span>
                </span>
                <span className="text-[11px] text-[var(--text-muted)]">{dark ? "Dark" : "Light"}</span>
              </button>
            </div>
          )}
        </div>

        <div className="flex items-center gap-0.5">
          <button
            type="button"
            onClick={onClearFlows}
            className="p-1.5 rounded-md text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-hover)]"
            title="Clear flows"
          >
            <Trash2 className="w-3.5 h-3.5" />
          </button>
          <button
            type="button"
            onClick={onCollapse}
            className="p-1.5 rounded-md text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-hover)]"
            title="Collapse sidebar (⌘B)"
          >
            <PanelLeftClose className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>

      {/* Primary Navigation */}
      <nav className="p-2 space-y-0.5 border-b border-[var(--border-subtle)]">
        {navItems.map((item) => {
          const active = activeTab === item.id;
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => onTabChange(item.id)}
              className={`w-full flex items-center gap-2 px-2.5 py-1.5 rounded-lg text-[12.5px] font-medium transition ${
                active
                  ? "bg-[var(--bg-selected)] text-indigo-600 dark:text-indigo-400"
                  : "text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
              }`}
            >
              {item.icon}
              <span className="truncate">{item.label}</span>
              {(item.badge ?? 0) > 0 && (
                <span
                  className={`ml-auto px-1.5 py-0.5 rounded-full text-[10.5px] font-mono tabular-nums leading-none ${
                    item.alert
                      ? "bg-amber-500 text-white animate-pulse"
                      : active
                        ? "bg-indigo-500/15 text-indigo-600 dark:text-indigo-300"
                        : "bg-[var(--bg-hover)] text-[var(--text-muted)]"
                  }`}
                >
                  {item.badge}
                </span>
              )}
            </button>
          );
        })}
      </nav>

      {/* Active Status Chips */}
      {(noCacheOn || localCapOn || settings?.throttle?.enabled || upstreamUrl) && (
        <div className="px-2.5 py-1.5 flex flex-wrap gap-1 border-b border-[var(--border-subtle)]">
          {noCacheOn && (
            <span className="text-[10px] px-1.5 py-0.5 rounded bg-amber-500/12 text-amber-700 dark:text-amber-400 font-medium">
              No-Cache
            </span>
          )}
          {localCapOn && (
            <span className="text-[10px] px-1.5 py-0.5 rounded bg-indigo-500/12 text-indigo-600 dark:text-indigo-400 font-medium">
              Local Capture
            </span>
          )}
          {settings?.throttle?.enabled && (
            <span className="text-[10px] px-1.5 py-0.5 rounded bg-rose-500/12 text-rose-600 dark:text-rose-400 font-medium">
              Throttle: {settings.throttle.profile}
            </span>
          )}
          {upstreamUrl && (
            <span className="text-[10px] px-1.5 py-0.5 rounded bg-emerald-500/12 text-emerald-700 dark:text-emerald-400 font-mono truncate max-w-full">
              ↗ {upstreamUrl.replace(/^https?:\/\//, "")}
            </span>
          )}
        </div>
      )}

      {/* Domain Filter Tree */}
      <div className="flex-1 min-h-0 flex flex-col">
        <div className="px-2.5 pt-2.5 pb-1.5 flex items-center justify-between">
          <span className="text-[10.5px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
            Domains ({domainGroups.length})
          </span>
          {selectedHost && (
            <button
              type="button"
              onClick={() => onSelectHost("")}
              className="text-[11px] text-indigo-600 dark:text-indigo-400 hover:underline"
            >
              Reset
            </button>
          )}
        </div>
        <div className="px-2 pb-1.5">
          <div className="relative">
            <Search className="w-3 h-3 text-[var(--text-muted)] absolute left-2 top-1/2 -translate-y-1/2" />
            <input
              type="search"
              value={hostFilter}
              onChange={(e) => setHostFilter(e.target.value)}
              placeholder="Filter domains..."
              className="w-full pl-6 pr-2 py-1 text-[11.5px] rounded-md bg-[var(--bg-canvas)] border border-[var(--border-subtle)] focus:outline-none focus:border-indigo-500"
            />
          </div>
        </div>

        <div className="flex-1 overflow-y-auto px-1.5 pb-2 space-y-0.5">
          <button
            type="button"
            onClick={() => {
              onSelectHost("");
              onTabChange("flows");
            }}
            className={`w-full flex items-center gap-2 px-2 py-1 rounded-md text-[12px] transition ${
              !selectedHost && activeTab === "flows"
                ? "bg-[var(--bg-selected)] text-indigo-600 dark:text-indigo-400 font-medium"
                : "text-[var(--text-secondary)] hover:bg-[var(--bg-hover)]"
            }`}
          >
            <Globe className="w-3.5 h-3.5 shrink-0 opacity-70" />
            <span className="truncate">All Domains</span>
            <span className="ml-auto text-[11px] font-mono tabular-nums text-[var(--text-muted)]">{flows.length}</span>
          </button>

          {domainGroups.map((g) => {
            const active = selectedHost === g.host && activeTab === "flows";
            return (
              <button
                key={g.host}
                type="button"
                onClick={() => {
                  onSelectHost(active ? "" : g.host);
                  onTabChange("flows");
                }}
                className={`w-full flex items-center gap-1.5 px-2 py-1 rounded-md text-[12px] transition ${
                  active
                    ? "bg-[var(--bg-selected)] text-indigo-600 dark:text-indigo-400 font-medium"
                    : "text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
                }`}
                title={g.host}
              >
                <span className={`w-1.5 h-1.5 rounded-full shrink-0 ${g.errors > 0 ? "bg-rose-500" : g.mocked > 0 ? "bg-violet-500" : "bg-emerald-500/70"}`} />
                <span className="truncate font-mono text-[11.5px]">{g.host}</span>
                {g.mocked > 0 && (
                  <span className="px-1 rounded text-[9.5px] font-mono bg-violet-500/15 text-violet-600 dark:text-violet-400 shrink-0">
                    M{g.mocked}
                  </span>
                )}
                <span className="ml-auto text-[11px] font-mono tabular-nums text-[var(--text-muted)] shrink-0">
                  {g.count}
                </span>
              </button>
            );
          })}
        </div>
      </div>

      {/* Bottom Agent Session & Mark / Baseline Strip */}
      <div className="p-2 border-t border-[var(--border-subtle)] bg-[var(--bg-surface)] space-y-1.5">
        <div className="flex items-center gap-1.5">
          <span className="text-[10.5px] text-[var(--text-muted)] shrink-0">Session</span>
          <select
            value={settings?.active_session || "default"}
            onChange={(e) => onSessionChange(e.target.value)}
            className="flex-1 min-w-0 text-[11.5px] font-mono bg-[var(--bg-canvas)] border border-[var(--border-subtle)] rounded px-1.5 py-0.5 focus:outline-none"
          >
            {(status?.sessions || ["default"]).map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>
        </div>
        <div className="grid grid-cols-2 gap-1">
          <button
            type="button"
            onClick={onCreateMark}
            className="flex items-center justify-center gap-1 px-2 py-1 rounded-md text-[11px] border border-[var(--border-subtle)] bg-[var(--bg-canvas)] hover:bg-[var(--bg-hover)] text-[var(--text-secondary)]"
            title="Create time-window mark"
          >
            <BookmarkPlus className="w-3 h-3" />
            <span>Mark</span>
          </button>
          <button
            type="button"
            onClick={onRecordBaseline}
            className="flex items-center justify-center gap-1 px-2 py-1 rounded-md text-[11px] border border-[var(--border-subtle)] bg-[var(--bg-canvas)] hover:bg-[var(--bg-hover)] text-[var(--text-secondary)]"
            title="Record current background endpoints as noise baseline"
          >
            <Filter className="w-3 h-3" />
            <span>Baseline</span>
          </button>
        </div>
      </div>
    </aside>
  );
};

const MenuToggle: React.FC<{ icon: React.ReactNode; label: string; on: boolean; onClick: () => void }> = ({
  icon,
  label,
  on,
  onClick,
}) => (
  <button
    type="button"
    onClick={onClick}
    className="w-full flex items-center justify-between px-2.5 py-1.5 rounded-lg hover:bg-[var(--bg-hover)] text-xs"
  >
    <span className="flex items-center gap-2 text-[var(--text-primary)]">
      <span className="text-[var(--text-muted)]">{icon}</span>
      <span>{label}</span>
    </span>
    <span
      className={`text-[10px] font-semibold px-1.5 py-0.5 rounded-full ${
        on
          ? "bg-emerald-500/15 text-emerald-600 dark:text-emerald-400"
          : "bg-[var(--bg-hover)] text-[var(--text-muted)]"
      }`}
    >
      {on ? "ON" : "OFF"}
    </span>
  </button>
);
