import React, { useEffect, useState } from "react";
import { OctagonPause, Play, Plus, Power, ShieldAlert, SkipForward, Trash2, XCircle } from "lucide-react";
import { api } from "../api";
import type { BreakpointRule, PendingBreakpoint } from "../types";
import { CodeEditor } from "./CodeEditor";

interface BreakpointsViewProps {
  rules: BreakpointRule[];
  pending: PendingBreakpoint[];
  dark: boolean;
  prefillMatch?: string;
  onRefresh: () => void;
  onToast: (msg: string) => void;
}

export const BreakpointsView: React.FC<BreakpointsViewProps> = ({
  rules,
  pending,
  dark,
  prefillMatch,
  onRefresh,
  onToast,
}) => {
  const [match, setMatch] = useState(prefillMatch || "");
  const [name, setName] = useState("");
  const [onReq, setOnReq] = useState(true);
  const [onResp, setOnResp] = useState(false);

  const [activePendingId, setActivePendingId] = useState<string | null>(null);
  const [editMethod, setEditMethod] = useState("GET");
  const [editUrl, setEditUrl] = useState("");
  const [editStatus, setEditStatus] = useState("200");
  const [editHeaders, setEditHeaders] = useState("{}");
  const [editBody, setEditBody] = useState("");

  useEffect(() => {
    if (prefillMatch) setMatch(prefillMatch);
  }, [prefillMatch]);

  const activePending = pending.find((p) => p.id === activePendingId) || pending[0] || null;

  useEffect(() => {
    if (!activePending) return;
    setActivePendingId(activePending.id);
    if (activePending.phase === "request") {
      setEditMethod(activePending.request.method);
      setEditUrl(activePending.request.url);
      setEditHeaders(JSON.stringify(Object.fromEntries(activePending.request.headers || []), null, 2));
      setEditBody(activePending.request.body || "");
    } else if (activePending.response) {
      setEditStatus(String(activePending.response.status));
      setEditHeaders(JSON.stringify(Object.fromEntries(activePending.response.headers || []), null, 2));
      setEditBody(activePending.response.body || "");
    }
  }, [activePending?.id]);

  const addRule = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!match.trim()) return;
    try {
      await api.post("/api/v1/breakpoints", { match: match.trim(), name: name.trim() || null, on_request: onReq, on_response: onResp });
      setMatch("");
      setName("");
      onToast("Breakpoint created");
      onRefresh();
    } catch (err: any) {
      onToast(err?.message || "Failed to add breakpoint");
    }
  };

  const resolve = async (action: "continue" | "original" | "drop" | "abort") => {
    if (!activePending) return;
    try {
      const payload: Record<string, any> = { action };
      if (action === "continue") {
        if (activePending.phase === "request") {
          payload.method = editMethod;
          payload.url = editUrl;
        } else {
          payload.status = Number(editStatus);
        }
        try {
          payload.headers = JSON.parse(editHeaders);
        } catch {
          onToast("Headers must be valid JSON");
          return;
        }
        payload.body = editBody;
      } else if (action === "abort") {
        payload.status = 503;
      }
      await api.post(`/api/v1/breakpoints/pending/${activePending.id}/resolve`, payload);
      onToast(`Resolved ${activePending.id} (${action})`);
      onRefresh();
    } catch (err: any) {
      onToast(err?.message || "Resolve failed");
    }
  };

  return (
    <div className="flex flex-col h-full bg-[var(--bg-canvas)] overflow-hidden">
      <header className="flex items-center justify-between px-5 py-3.5 border-b border-[var(--border-subtle)] bg-[var(--bg-surface)] shrink-0">
        <div>
          <h1 className="text-sm font-semibold flex items-center gap-2">
            <OctagonPause className="w-4 h-4 text-amber-500" />
            Interactive Breakpoints
          </h1>
          <p className="text-xs text-[var(--text-muted)]">Pause live HTTP requests or responses, edit headers/body on the fly, or resolve via MCP</p>
        </div>
        {pending.length > 0 && (
          <button
            type="button"
            onClick={async () => {
              await api.post("/api/v1/breakpoints/pending/resolve-all", { action: "original" });
              onToast("Released all paused flows");
              onRefresh();
            }}
            className="px-3 py-1.5 rounded-md text-xs border border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-300 hover:bg-amber-500/20"
          >
            Release All ({pending.length})
          </button>
        )}
      </header>

      <div className="flex-1 min-h-0 grid grid-cols-1 lg:grid-cols-[360px_1fr] divide-y lg:divide-y-0 lg:divide-x divide-[var(--border-subtle)] overflow-hidden">
        {/* Left: Rules */}
        <div className="flex flex-col min-h-0 overflow-hidden">
          <form onSubmit={addRule} className="p-3.5 border-b border-[var(--border-subtle)] space-y-2 bg-[var(--bg-surface)]/40">
            <div className="text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">Add Breakpoint Rule</div>
            <input
              value={match}
              onChange={(e) => setMatch(e.target.value)}
              placeholder="e.g. POST */api/checkout"
              className="w-full px-2.5 py-1.5 text-xs font-mono rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] focus:outline-none focus:border-indigo-500"
            />
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Optional label"
              className="w-full px-2.5 py-1.5 text-xs rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] focus:outline-none focus:border-indigo-500"
            />
            <div className="flex items-center justify-between pt-1">
              <div className="flex items-center gap-3 text-xs">
                <label className="flex items-center gap-1.5 cursor-pointer">
                  <input type="checkbox" checked={onReq} onChange={(e) => setOnReq(e.target.checked)} />
                  Request
                </label>
                <label className="flex items-center gap-1.5 cursor-pointer">
                  <input type="checkbox" checked={onResp} onChange={(e) => setOnResp(e.target.checked)} />
                  Response
                </label>
              </div>
              <button type="submit" className="flex items-center gap-1 px-3 py-1 rounded-md text-xs font-medium bg-indigo-600 hover:bg-indigo-700 text-white">
                <Plus className="w-3.5 h-3.5" /> Add
              </button>
            </div>
          </form>

          <div className="flex-1 overflow-y-auto p-2 space-y-1.5">
            {rules.length === 0 ? (
              <div className="p-6 text-center text-xs text-[var(--text-muted)]">No breakpoint rules configured.</div>
            ) : (
              rules.map((r) => (
                <div key={r.id} className="p-2.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)]/50 flex items-start gap-2">
                  <div className="flex-1 min-w-0">
                    <div className="flex items-center gap-1.5 text-xs">
                      <span className={`w-2 h-2 rounded-full ${r.enabled ? "bg-amber-500" : "bg-slate-400"}`} />
                      <span className="font-mono font-semibold text-indigo-600 dark:text-indigo-400">{r.id}</span>
                      {r.name && <span className="font-medium truncate">{r.name}</span>}
                    </div>
                    <div className="font-mono text-[11.5px] text-[var(--text-secondary)] truncate mt-0.5" title={r.match_spec}>
                      {r.match_spec}
                    </div>
                    <div className="text-[10.5px] text-[var(--text-muted)] mt-1 flex gap-2">
                      {r.on_request && <span className="px-1 rounded bg-blue-500/10 text-blue-600 dark:text-blue-400">REQ</span>}
                      {r.on_response && <span className="px-1 rounded bg-emerald-500/10 text-emerald-600 dark:text-emerald-400">RESP</span>}
                      <span>Hits: {r.hits}</span>
                    </div>
                  </div>
                  <div className="flex items-center gap-1">
                    <button
                      type="button"
                      onClick={async () => {
                        await api.patch(`/api/v1/breakpoints/${r.id}`, { enabled: !r.enabled });
                        onRefresh();
                      }}
                      className={`p-1 rounded hover:bg-[var(--bg-hover)] ${r.enabled ? "text-emerald-600" : "text-[var(--text-muted)]"}`}
                    >
                      <Power className="w-3.5 h-3.5" />
                    </button>
                    <button
                      type="button"
                      onClick={async () => {
                        await api.delete(`/api/v1/breakpoints/${r.id}`);
                        onRefresh();
                      }}
                      className="p-1 rounded hover:bg-rose-500/10 text-[var(--text-muted)] hover:text-rose-600"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                </div>
              ))
            )}
          </div>
        </div>

        {/* Right: Paused Queue & Live Editor */}
        <div className="flex flex-col min-h-0 overflow-hidden">
          {!activePending ? (
            <div className="flex-1 flex flex-col items-center justify-center p-8 text-center text-[var(--text-muted)]">
              <OctagonPause className="w-8 h-8 opacity-30 mb-2" />
              <p className="text-sm font-medium text-[var(--text-secondary)]">No paused flows right now</p>
              <p className="text-xs mt-1">When a request or response matches an active breakpoint, it will appear here for live editing.</p>
            </div>
          ) : (
            <div className="flex-1 min-h-0 flex flex-col overflow-hidden">
              {/* Pending Tabs */}
              {pending.length > 1 && (
                <div className="flex items-center gap-1 px-3 py-1.5 border-b border-[var(--border-subtle)] bg-amber-500/10 overflow-x-auto">
                  {pending.map((p) => (
                    <button
                      key={p.id}
                      type="button"
                      onClick={() => setActivePendingId(p.id)}
                      className={`px-2 py-0.5 rounded text-xs font-mono ${
                        p.id === activePending.id ? "bg-amber-500 text-white font-semibold" : "bg-[var(--bg-canvas)]"
                      }`}
                    >
                      {p.id} [{p.phase}] {p.request.method} {p.request.path}
                    </button>
                  ))}
                </div>
              )}

              {/* Action Bar */}
              <div className="flex flex-wrap items-center gap-2 px-4 py-2.5 border-b border-[var(--border-subtle)] bg-amber-500/10">
                <span className="px-2 py-0.5 rounded text-[11px] font-mono font-bold bg-amber-500 text-white uppercase">
                  PAUSED · {activePending.phase}
                </span>
                <span className="font-mono text-xs truncate flex-1">{activePending.request.url}</span>
                <button
                  type="button"
                  onClick={() => resolve("continue")}
                  className="flex items-center gap-1 px-3 py-1 rounded-md text-xs font-medium bg-emerald-600 hover:bg-emerald-700 text-white"
                >
                  <Play className="w-3.5 h-3.5" /> Apply &amp; Execute
                </button>
                <button
                  type="button"
                  onClick={() => resolve("original")}
                  className="flex items-center gap-1 px-2.5 py-1 rounded-md text-xs border border-[var(--border-subtle)] bg-[var(--bg-canvas)] hover:bg-[var(--bg-hover)]"
                >
                  <SkipForward className="w-3.5 h-3.5" /> Continue Original
                </button>
                <button
                  type="button"
                  onClick={() => resolve("abort")}
                  className="flex items-center gap-1 px-2.5 py-1 rounded-md text-xs border border-amber-500/40 text-amber-700 dark:text-amber-300 hover:bg-amber-500/10"
                >
                  <ShieldAlert className="w-3.5 h-3.5" /> Abort 503
                </button>
                <button
                  type="button"
                  onClick={() => resolve("drop")}
                  className="flex items-center gap-1 px-2.5 py-1 rounded-md text-xs border border-rose-500/40 text-rose-600 hover:bg-rose-500/10"
                >
                  <XCircle className="w-3.5 h-3.5" /> Drop
                </button>
              </div>

              {/* Editor Fields */}
              <div className="flex-1 overflow-y-auto p-4 space-y-3 text-xs">
                {activePending.phase === "request" ? (
                  <div className="flex gap-2">
                    <input
                      value={editMethod}
                      onChange={(e) => setEditMethod(e.target.value)}
                      className="w-24 px-2.5 py-1.5 font-mono rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface)]"
                    />
                    <input
                      value={editUrl}
                      onChange={(e) => setEditUrl(e.target.value)}
                      className="flex-1 px-2.5 py-1.5 font-mono rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface)]"
                    />
                  </div>
                ) : (
                  <div className="flex items-center gap-2">
                    <span className="text-[var(--text-muted)]">HTTP Status:</span>
                    <input
                      type="number"
                      value={editStatus}
                      onChange={(e) => setEditStatus(e.target.value)}
                      className="w-24 px-2.5 py-1.5 font-mono rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface)]"
                    />
                  </div>
                )}

                <div>
                  <div className="text-[11px] font-semibold uppercase text-[var(--text-muted)] mb-1">Headers (JSON)</div>
                  <CodeEditor value={editHeaders} onChange={setEditHeaders} language="json" dark={dark} height="150px" />
                </div>

                <div>
                  <div className="text-[11px] font-semibold uppercase text-[var(--text-muted)] mb-1">Body</div>
                  <CodeEditor value={editBody} onChange={setEditBody} language="json" dark={dark} height="220px" />
                </div>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
