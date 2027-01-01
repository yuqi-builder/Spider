import React, { useEffect, useRef, useState } from "react";
import { useVirtualizer } from "@tanstack/react-virtual";
import {
  Command,
  Columns2,
  Disc,
  Download,
  FileCode2,
  FileUp,
  OctagonPause,
  PanelLeftOpen,
  Play,
  Plus,
  Rows2,
  Search,
  Send,
  Trash2,
  X,
} from "lucide-react";
import type { FlowSummary, InspectorLayout, MarkItem } from "../types";
import { fmtMs, fmtSize, fmtTime, methodBadgeClass, shortContentType, statusBadgeClass } from "../utils/format";

export interface FlowFilters {
  q: string;
  searchScope: "url" | "body" | "headers";
  method: string;
  status: string;
  mocked: boolean;
  wsOnly: boolean;
  llmOnly: boolean;
  excludeBaseline: boolean;
  sinceMark: string;
}

interface TrafficTableProps {
  flows: FlowSummary[];
  selectedFlowId: string | null;
  onSelectFlow: (id: string) => void;
  flashIds: Set<string>;
  filters: FlowFilters;
  onFiltersChange: (next: FlowFilters) => void;
  marks: MarkItem[];
  sidebarCollapsed: boolean;
  onExpandSidebar: () => void;
  layout: InspectorLayout;
  onCycleLayout: () => void;
  onOpenCompose: () => void;
  onOpenCmdPalette: () => void;
  onClearFlows: () => void;
  onExportHar: () => void;
  onExportOpenApi: () => void;
  onImportHarFile: (file: File) => void;
  onContextAction: (action: string, flow: FlowSummary) => void;
  searchInputRef: React.RefObject<HTMLInputElement | null>;
}

const METHODS = ["", "GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"];
const STATUSES = ["", "2xx", "3xx", "4xx", "5xx", "error"];

export const TrafficTable: React.FC<TrafficTableProps> = ({
  flows,
  selectedFlowId,
  onSelectFlow,
  flashIds,
  filters,
  onFiltersChange,
  marks,
  sidebarCollapsed,
  onExpandSidebar,
  layout,
  onCycleLayout,
  onOpenCompose,
  onOpenCmdPalette,
  onClearFlows,
  onExportHar,
  onExportOpenApi,
  onImportHarFile,
  onContextAction,
  searchInputRef,
}) => {
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const fileRef = useRef<HTMLInputElement | null>(null);
  const [exportOpen, setExportOpen] = useState(false);
  const [ctxMenu, setCtxMenu] = useState<{ flow: FlowSummary; x: number; y: number } | null>(null);

  const rowVirtualizer = useVirtualizer({
    count: flows.length,
    getScrollElement: () => scrollRef.current,
    estimateSize: () => 30,
    overscan: 20,
  });

  useEffect(() => {
    const close = () => {
      setCtxMenu(null);
      setExportOpen(false);
    };
    window.addEventListener("click", close);
    return () => window.removeEventListener("click", close);
  }, []);

  // Up/Down arrow navigation
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || (e.target as HTMLElement)?.isContentEditable) return;
      if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
      if (!flows.length) return;
      e.preventDefault();
      const idx = flows.findIndex((f) => f.id === selectedFlowId);
      const nextIdx = e.key === "ArrowDown" ? Math.min(flows.length - 1, idx + 1) : Math.max(0, idx <= 0 ? 0 : idx - 1);
      onSelectFlow(flows[nextIdx].id);
      rowVirtualizer.scrollToIndex(nextIdx, { align: "auto" });
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [flows, selectedFlowId, onSelectFlow, rowVirtualizer]);

  const hasActiveFilter = Boolean(
    filters.q || filters.method || filters.status || filters.mocked || filters.wsOnly || filters.llmOnly || filters.excludeBaseline || filters.sinceMark
  );

  return (
    <div className="flex flex-col h-full min-h-0 bg-[var(--bg-canvas)]">
      {/* Top Toolbar & Multi-Criteria Filter Bar */}
      <div className="flex flex-wrap items-center gap-1.5 px-2.5 py-2 border-b border-[var(--border-subtle)] bg-[var(--bg-surface)] shrink-0">
        {sidebarCollapsed && (
          <button
            type="button"
            onClick={onExpandSidebar}
            className="p-1.5 rounded-md hover:bg-[var(--bg-hover)] text-[var(--text-secondary)]"
            title="Show sidebar (⌘B)"
          >
            <PanelLeftOpen className="w-3.5 h-3.5" />
          </button>
        )}

        {/* Search Scope + Input */}
        <div className="flex items-center flex-1 min-w-[240px] max-w-[400px] rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] focus-within:border-indigo-500 overflow-hidden">
          <select
            value={filters.searchScope}
            onChange={(e) => onFiltersChange({ ...filters, searchScope: e.target.value as any })}
            className="text-[11px] font-medium px-2 py-1 bg-[var(--bg-surface)] border-r border-[var(--border-subtle)] text-[var(--text-secondary)] focus:outline-none"
            title="Search scope: URL, Request/Response Body, or Headers (supports re: regex)"
          >
            <option value="url">URL</option>
            <option value="body">Body</option>
            <option value="headers">Headers</option>
          </select>
          <div className="relative flex-1">
            <Search className="w-3.5 h-3.5 text-[var(--text-muted)] absolute left-2 top-1/2 -translate-y-1/2" />
            <input
              ref={searchInputRef}
              type="search"
              value={filters.q}
              onChange={(e) => onFiltersChange({ ...filters, q: e.target.value })}
              placeholder={
                filters.searchScope === "body"
                  ? "Search req/resp body (or re:regex)..."
                  : filters.searchScope === "headers"
                    ? "Search headers (e.g. x-trace-id)..."
                    : "Filter URL, host, path... (⌘F)"
              }
              className="w-full pl-7 pr-6 py-1 text-xs bg-transparent focus:outline-none"
            />
            {filters.q && (
              <button
                type="button"
                onClick={() => onFiltersChange({ ...filters, q: "" })}
                className="absolute right-1.5 top-1/2 -translate-y-1/2 text-[var(--text-muted)] hover:text-[var(--text-primary)]"
              >
                <X className="w-3 h-3" />
              </button>
            )}
          </div>
        </div>

        {/* Method Select */}
        <select
          value={filters.method}
          onChange={(e) => onFiltersChange({ ...filters, method: e.target.value })}
          className="text-[11.5px] font-mono bg-[var(--bg-canvas)] border border-[var(--border-subtle)] rounded-md px-2 py-1 focus:outline-none"
          title="Filter HTTP method"
        >
          {METHODS.map((m) => (
            <option key={m || "ALL"} value={m}>
              {m || "Method: All"}
            </option>
          ))}
        </select>

        {/* Status Select */}
        <select
          value={filters.status}
          onChange={(e) => onFiltersChange({ ...filters, status: e.target.value })}
          className="text-[11.5px] font-mono bg-[var(--bg-canvas)] border border-[var(--border-subtle)] rounded-md px-2 py-1 focus:outline-none"
          title="Filter HTTP status"
        >
          {STATUSES.map((s) => (
            <option key={s || "ALL"} value={s}>
              {s ? `Status: ${s}` : "Status: All"}
            </option>
          ))}
        </select>

        {/* Quick Filter Pills */}
        <FilterPill active={filters.llmOnly} onClick={() => onFiltersChange({ ...filters, llmOnly: !filters.llmOnly })} title="Show only AI / LLM API calls (OpenAI, Anthropic, Gemini, DeepSeek)">
          AI / LLM
        </FilterPill>
        <FilterPill active={filters.mocked} onClick={() => onFiltersChange({ ...filters, mocked: !filters.mocked })}>
          Mocked
        </FilterPill>
        <FilterPill active={filters.wsOnly} onClick={() => onFiltersChange({ ...filters, wsOnly: !filters.wsOnly })}>
          WS
        </FilterPill>
        <FilterPill
          active={filters.excludeBaseline}
          onClick={() => onFiltersChange({ ...filters, excludeBaseline: !filters.excludeBaseline })}
          title="Hide endpoints recorded in baseline"
        >
          No Noise
        </FilterPill>

        {marks.length > 0 && (
          <select
            value={filters.sinceMark}
            onChange={(e) => onFiltersChange({ ...filters, sinceMark: e.target.value })}
            className="text-[11.5px] bg-[var(--bg-canvas)] border border-[var(--border-subtle)] rounded-md px-2 py-1 max-w-[140px] focus:outline-none"
            title="Filter flows after Mark"
          >
            <option value="">Mark: All</option>
            {marks.map((m) => (
              <option key={m.id} value={m.id}>
                After {m.name}
              </option>
            ))}
          </select>
        )}

        {hasActiveFilter && (
          <button
            type="button"
            onClick={() =>
              onFiltersChange({ q: "", searchScope: "url", method: "", status: "", mocked: false, wsOnly: false, llmOnly: false, excludeBaseline: false, sinceMark: "" })
            }
            className="text-[11px] text-indigo-600 dark:text-indigo-400 hover:underline px-1"
          >
            Reset
          </button>
        )}

        <div className="flex-1" />

        {/* Right Actions */}
        <button
          type="button"
          onClick={onOpenCompose}
          className="flex items-center gap-1 px-2.5 py-1 rounded-md text-xs font-medium bg-indigo-600 hover:bg-indigo-700 text-white shadow-xs transition"
          title="Compose new HTTP request / Import cURL"
        >
          <Send className="w-3 h-3" />
          <span>Compose</span>
        </button>

        <button
          type="button"
          onClick={onCycleLayout}
          className="p-1.5 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] hover:bg-[var(--bg-hover)] text-[var(--text-secondary)]"
          title={`Inspector layout: ${layout} (click to switch)`}
        >
          {layout === "vertical" ? <Rows2 className="w-3.5 h-3.5" /> : <Columns2 className="w-3.5 h-3.5" />}
        </button>

        <div className="relative" onClick={(e) => e.stopPropagation()}>
          <button
            type="button"
            onClick={() => setExportOpen((o) => !o)}
            className="flex items-center gap-1 px-2 py-1 rounded-md text-xs border border-[var(--border-subtle)] bg-[var(--bg-canvas)] hover:bg-[var(--bg-hover)] text-[var(--text-secondary)]"
            title="Import / Export HAR & OpenAPI 3.0"
          >
            <Download className="w-3.5 h-3.5" />
          </button>
          {exportOpen && (
            <div className="absolute right-0 top-full mt-1 w-44 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-elevated)] shadow-xl p-1 z-40">
              <button
                type="button"
                onClick={() => {
                  setExportOpen(false);
                  onExportHar();
                }}
                className="w-full text-left px-2.5 py-1.5 rounded text-xs hover:bg-[var(--bg-hover)] flex items-center gap-2"
              >
                <Download className="w-3.5 h-3.5 text-[var(--text-muted)]" />
                Export HAR 1.2
              </button>
              <button
                type="button"
                onClick={() => {
                  setExportOpen(false);
                  onExportOpenApi();
                }}
                className="w-full text-left px-2.5 py-1.5 rounded text-xs hover:bg-[var(--bg-hover)] flex items-center gap-2"
              >
                <FileCode2 className="w-3.5 h-3.5 text-[var(--text-muted)]" />
                Export OpenAPI 3.0
              </button>
              <div className="my-1 h-px bg-[var(--border-subtle)]" />
              <button
                type="button"
                onClick={() => {
                  setExportOpen(false);
                  fileRef.current?.click();
                }}
                className="w-full text-left px-2.5 py-1.5 rounded text-xs hover:bg-[var(--bg-hover)] flex items-center gap-2"
              >
                <FileUp className="w-3.5 h-3.5 text-[var(--text-muted)]" />
                Import HAR...
              </button>
            </div>
          )}
          <input
            ref={fileRef}
            type="file"
            accept=".har,.json"
            className="hidden"
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) onImportHarFile(f);
              e.target.value = "";
            }}
          />
        </div>

        <button
          type="button"
          onClick={onOpenCmdPalette}
          className="flex items-center gap-1 px-2 py-1 rounded-md text-[11px] font-mono border border-[var(--border-subtle)] bg-[var(--bg-canvas)] hover:bg-[var(--bg-hover)] text-[var(--text-muted)]"
          title="Command Palette (⌘K)"
        >
          <Command className="w-3 h-3" />
          <span>K</span>
        </button>

        <button
          type="button"
          onClick={onClearFlows}
          className="p-1.5 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] hover:bg-rose-500/10 hover:text-rose-600 text-[var(--text-muted)]"
          title="Clear captured flows"
        >
          <Trash2 className="w-3.5 h-3.5" />
        </button>
      </div>

      {/* Table Column Header */}
      <div className="grid grid-cols-[54px_62px_58px_1fr_54px_64px_68px_68px] items-center px-2.5 py-1.5 text-[10.5px] font-semibold uppercase tracking-wider text-[var(--text-muted)] border-b border-[var(--border-subtle)] bg-[var(--bg-surface)] shrink-0 select-none">
        <span>ID</span>
        <span>Method</span>
        <span>Status</span>
        <span>URL</span>
        <span>Type</span>
        <span className="text-right">Time</span>
        <span className="text-right">Size</span>
        <span className="text-right">Clock</span>
      </div>

      {/* Virtualized Rows */}
      <div ref={scrollRef} className="flex-1 overflow-auto min-h-0">
        {flows.length === 0 ? (
          <div className="h-full flex flex-col items-center justify-center text-center p-8 text-[var(--text-muted)]">
            <p className="text-sm font-medium text-[var(--text-secondary)]">No requests captured yet</p>
            <p className="text-xs mt-1 max-w-sm">
              Route your browser, mobile device, or run <code className="px-1 py-0.5 rounded bg-[var(--bg-surface)] border border-[var(--border-subtle)]">spider exec -- curl https://httpbin.org/get</code>
            </p>
          </div>
        ) : (
          <div style={{ height: rowVirtualizer.getTotalSize(), position: "relative" }}>
            {rowVirtualizer.getVirtualItems().map((vRow) => {
              const f = flows[vRow.index];
              const selected = f.id === selectedFlowId;
              const flashing = flashIds.has(f.id);
              return (
                <div
                  key={f.id}
                  onClick={() => onSelectFlow(f.id)}
                  onContextMenu={(e) => {
                    e.preventDefault();
                    onSelectFlow(f.id);
                    setCtxMenu({
                      flow: f,
                      x: Math.min(window.innerWidth - 210, e.clientX),
                      y: Math.min(window.innerHeight - 310, e.clientY),
                    });
                  }}
                  style={{
                    position: "absolute",
                    top: 0,
                    left: 0,
                    width: "100%",
                    height: `${vRow.size}px`,
                    transform: `translateY(${vRow.start}px)`,
                  }}
                  className={`grid grid-cols-[54px_62px_58px_1fr_54px_64px_68px_68px] items-center px-2.5 text-[12px] border-b border-[var(--border-subtle)]/50 cursor-pointer select-none transition-colors ${
                    selected
                      ? "bg-[var(--bg-selected)] font-medium"
                      : "hover:bg-[var(--bg-hover)]"
                  } ${flashing ? "animate-row-flash" : ""}`}
                >
                  <span className="font-mono text-[11px] text-[var(--text-muted)] tabular-nums truncate">{f.id}</span>
                  <span>
                    <span className={`inline-block px-1.5 py-0.5 rounded text-[10px] font-mono font-semibold leading-none ${methodBadgeClass(f.method)}`}>
                      {f.method}
                    </span>
                  </span>
                  <span>
                    <span className={`inline-block px-1.5 py-0.5 rounded text-[10.5px] font-mono font-semibold tabular-nums leading-none ${statusBadgeClass(f.status, f.error)}`}>
                      {f.status ?? (f.error ? "ERR" : "…")}
                    </span>
                  </span>
                  <div className="flex items-center gap-1.5 min-w-0 pr-2">
                    <span className="text-[var(--text-muted)] font-mono text-[11.5px] shrink-0 max-w-[180px] truncate">
                      {f.host}
                    </span>
                    <span className="font-mono text-[12px] text-[var(--text-primary)] truncate">
                      {f.path}
                    </span>
                    {f.llm && (
                      <span
                        className="px-1.5 py-0.5 rounded text-[9.5px] font-mono font-semibold bg-fuchsia-500/15 text-fuchsia-700 dark:text-fuchsia-300 shrink-0"
                        title={`LLM ${f.llm.provider} · ${f.llm.model}${f.llm.total_tokens ? ` · ${f.llm.total_tokens} tok` : ""}`}
                      >
                        AI · {f.llm.model}
                        {f.llm.total_tokens ? ` · ${f.llm.total_tokens}t` : ""}
                      </span>
                    )}
                    {f.match_context && (
                      <span
                        className="px-1.5 py-0.5 rounded text-[10px] font-mono bg-amber-500/12 text-amber-700 dark:text-amber-300 truncate max-w-[220px]"
                        title={f.match_context}
                      >
                        {f.match_context}
                      </span>
                    )}
                    {f.mocked_by && (
                      <span className="px-1.5 py-0.5 rounded text-[9.5px] font-mono font-semibold bg-violet-500/15 text-violet-600 dark:text-violet-400 shrink-0">
                        {f.mapped_to ? "MAP" : "MOCK"} {f.mocked_by}
                      </span>
                    )}
                    {f.is_websocket && (
                      <span className="px-1.5 py-0.5 rounded text-[9.5px] font-mono font-semibold bg-cyan-500/15 text-cyan-600 dark:text-cyan-400 shrink-0">
                        WS {f.ws_count ? `(${f.ws_count})` : ""}
                      </span>
                    )}
                  </div>
                  <span className="text-[10.5px] font-mono text-[var(--text-muted)] truncate">{shortContentType(f.type)}</span>
                  <span className="text-right font-mono text-[11px] tabular-nums text-[var(--text-secondary)]">{fmtMs(f.ms)}</span>
                  <span className="text-right font-mono text-[11px] tabular-nums text-[var(--text-secondary)]">{fmtSize(f.size)}</span>
                  <span className="text-right font-mono text-[11px] tabular-nums text-[var(--text-muted)]">{fmtTime(f.time)}</span>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* Right-Click Context Menu */}
      {ctxMenu && (
        <div
          style={{ left: ctxMenu.x, top: ctxMenu.y }}
          onClick={(e) => e.stopPropagation()}
          className="fixed z-50 w-48 rounded-xl border border-[var(--border-strong)] bg-[var(--bg-elevated)] shadow-2xl p-1 text-xs"
        >
          <CtxItem icon={<Plus className="w-3.5 h-3.5" />} label="Mock This Request" onClick={() => { onContextAction("mock", ctxMenu.flow); setCtxMenu(null); }} />
          <CtxItem icon={<Disc className="w-3.5 h-3.5" />} label="Save as VCR Mock" onClick={() => { onContextAction("vcr", ctxMenu.flow); setCtxMenu(null); }} />
          <CtxItem icon={<FileCode2 className="w-3.5 h-3.5" />} label="Map Local..." onClick={() => { onContextAction("map-local", ctxMenu.flow); setCtxMenu(null); }} />
          <CtxItem icon={<OctagonPause className="w-3.5 h-3.5" />} label="Add Breakpoint..." onClick={() => { onContextAction("breakpoint", ctxMenu.flow); setCtxMenu(null); }} />
          <CtxItem icon={<FileCode2 className="w-3.5 h-3.5" />} label="Add Python Script..." onClick={() => { onContextAction("script", ctxMenu.flow); setCtxMenu(null); }} />
          <div className="my-1 h-px bg-[var(--border-subtle)]" />
          <CtxItem icon={<Play className="w-3.5 h-3.5" />} label="Replay" onClick={() => { onContextAction("replay", ctxMenu.flow); setCtxMenu(null); }} />
          <CtxItem icon={<Send className="w-3.5 h-3.5" />} label="Edit & Replay..." onClick={() => { onContextAction("edit-replay", ctxMenu.flow); setCtxMenu(null); }} />
          <CtxItem icon={<FileCode2 className="w-3.5 h-3.5" />} label="Generate Code..." onClick={() => { onContextAction("codegen", ctxMenu.flow); setCtxMenu(null); }} />
          <CtxItem icon={<Download className="w-3.5 h-3.5" />} label="Copy as cURL" onClick={() => { onContextAction("curl", ctxMenu.flow); setCtxMenu(null); }} />
          <CtxItem icon={<Columns2 className="w-3.5 h-3.5" />} label="Diff with..." onClick={() => { onContextAction("diff", ctxMenu.flow); setCtxMenu(null); }} />
          <div className="my-1 h-px bg-[var(--border-subtle)]" />
          <CtxItem label="Copy URL" onClick={() => { onContextAction("copy-url", ctxMenu.flow); setCtxMenu(null); }} />
        </div>
      )}
    </div>
  );
};

const FilterPill: React.FC<{ active: boolean; onClick: () => void; title?: string; children: React.ReactNode }> = ({
  active,
  onClick,
  title,
  children,
}) => (
  <button
    type="button"
    onClick={onClick}
    title={title}
    className={`px-2 py-1 rounded-md text-[11px] font-medium border transition ${
      active
        ? "border-indigo-500 bg-indigo-500/12 text-indigo-600 dark:text-indigo-400"
        : "border-[var(--border-subtle)] bg-[var(--bg-canvas)] text-[var(--text-secondary)] hover:bg-[var(--bg-hover)]"
    }`}
  >
    {children}
  </button>
);

const CtxItem: React.FC<{ icon?: React.ReactNode; label: string; onClick: () => void }> = ({ icon, label, onClick }) => (
  <button
    type="button"
    onClick={onClick}
    className="w-full flex items-center gap-2 px-2.5 py-1.5 rounded-lg hover:bg-[var(--bg-hover)] text-left text-[var(--text-primary)]"
  >
    {icon && <span className="text-[var(--text-muted)]">{icon}</span>}
    <span>{label}</span>
  </button>
);
