import React, { useEffect, useState } from "react";
import { Code2, Plus, Power, Save, Terminal, Trash2 } from "lucide-react";
import { api } from "../api";
import type { ScriptItem, ScriptLogEntry } from "../types";
import { fmtTime } from "../utils/format";
import { CodeEditor } from "./CodeEditor";

interface ScriptsViewProps {
  scripts: ScriptItem[];
  logs: ScriptLogEntry[];
  dark: boolean;
  prefillMatch?: string;
  onRefresh: () => void;
  onClearLogs: () => void;
  onToast: (msg: string) => void;
}

export const ScriptsView: React.FC<ScriptsViewProps> = ({
  scripts,
  logs,
  dark,
  prefillMatch,
  onRefresh,
  onClearLogs,
  onToast,
}) => {
  const [templates, setTemplates] = useState<Record<string, { name: string; description: string; code: string }>>({});
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [isNew, setIsNew] = useState(false);

  const [name, setName] = useState("My Script");
  const [match, setMatch] = useState("*");
  const [code, setCode] = useState(
    "def on_request(flow, ctx):\n    ctx.log('Request:', flow.method, flow.url)\n\ndef on_response(flow, ctx):\n    ctx.log('Response:', flow.response.status, flow.path)\n"
  );
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState("");

  useEffect(() => {
    api.get("/api/v1/scripts/templates").then((d) => setTemplates(d.templates || {})).catch(() => {});
  }, []);

  useEffect(() => {
    if (prefillMatch) {
      setIsNew(true);
      setSelectedId(null);
      setMatch(prefillMatch);
      setName("Hook " + prefillMatch.slice(0, 28));
    }
  }, [prefillMatch]);

  const activeScript = !isNew ? scripts.find((s) => s.id === selectedId) || scripts[0] || null : null;

  useEffect(() => {
    if (activeScript && !isNew) {
      setSelectedId(activeScript.id);
      setName(activeScript.name);
      setMatch(activeScript.match_spec);
      setCode(activeScript.code);
      setErr(activeScript.last_error || "");
    }
  }, [activeScript?.id, isNew]);

  const startNew = (tplKey?: string) => {
    setIsNew(true);
    setSelectedId(null);
    setErr("");
    if (tplKey && templates[tplKey]) {
      setName(templates[tplKey].name);
      setCode(templates[tplKey].code);
    } else {
      setName("New Python Script");
      setCode(
        "def on_request(flow, ctx):\n    flow.headers['X-Spider-Script'] = '1'\n    ctx.log('Intercepted:', flow.method, flow.path)\n"
      );
    }
    setMatch("*://api.example.com/*");
  };

  const handleSave = async () => {
    setSaving(true);
    setErr("");
    try {
      if (isNew || !activeScript) {
        const created = await api.post<ScriptItem>("/api/v1/scripts", {
          name: name.trim() || "Untitled Script",
          lang: "python",
          match: match.trim() || "*",
          code,
          enabled: true,
        });
        setIsNew(false);
        setSelectedId(created.id);
        onToast(`Created & activated ${created.id}`);
      } else {
        await api.patch(`/api/v1/scripts/${activeScript.id}`, {
          name: name.trim(),
          match: match.trim() || "*",
          code,
        });
        onToast(`Hot-reloaded ${activeScript.id}`);
      }
      onRefresh();
    } catch (e: any) {
      setErr(e?.message || "Compile / save error");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="flex flex-col h-full bg-[var(--bg-canvas)] overflow-hidden">
      <header className="flex items-center justify-between px-5 py-3.5 border-b border-[var(--border-subtle)] bg-[var(--bg-surface)] shrink-0">
        <div>
          <h1 className="text-sm font-semibold flex items-center gap-2">
            <Code2 className="w-4 h-4 text-indigo-500" />
            Programmable Scripts (Python)
          </h1>
          <p className="text-xs text-[var(--text-muted)]">
            Write <code className="font-mono">on_request(flow, ctx)</code>, <code className="font-mono">on_response(flow, ctx)</code>, or <code className="font-mono">on_ws(msg, flow, ctx)</code> with async HTTP &amp; shared state
          </p>
        </div>
        <div className="flex items-center gap-2">
          <select
            defaultValue=""
            onChange={(e) => {
              if (e.target.value) startNew(e.target.value);
              e.target.value = "";
            }}
            className="text-xs px-2.5 py-1.5 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)]"
          >
            <option value="">+ From Template...</option>
            {Object.entries(templates).map(([k, t]) => (
              <option key={k} value={k}>
                {t.name}
              </option>
            ))}
          </select>
          <button
            type="button"
            onClick={() => startNew()}
            className="flex items-center gap-1 px-3 py-1.5 rounded-md text-xs font-medium bg-indigo-600 hover:bg-indigo-700 text-white"
          >
            <Plus className="w-3.5 h-3.5" /> New Script
          </button>
        </div>
      </header>

      <div className="flex-1 min-h-0 grid grid-cols-1 lg:grid-cols-[260px_1fr] divide-y lg:divide-y-0 lg:divide-x divide-[var(--border-subtle)] overflow-hidden">
        {/* Script List */}
        <div className="overflow-y-auto p-2 space-y-1 bg-[var(--bg-surface)]/30">
          {scripts.length === 0 && !isNew && (
            <div className="p-6 text-center text-xs text-[var(--text-muted)]">
              No scripts yet. Click <strong>New Script</strong> or pick a template.
            </div>
          )}
          {scripts.map((s) => {
            const active = !isNew && activeScript?.id === s.id;
            return (
              <div
                key={s.id}
                onClick={() => {
                  setIsNew(false);
                  setSelectedId(s.id);
                }}
                className={`p-2.5 rounded-lg border cursor-pointer transition ${
                  active
                    ? "border-indigo-500 bg-[var(--bg-selected)]"
                    : "border-[var(--border-subtle)] bg-[var(--bg-canvas)] hover:bg-[var(--bg-hover)]"
                }`}
              >
                <div className="flex items-center gap-1.5">
                  <span className={`w-2 h-2 rounded-full ${s.last_error ? "bg-rose-500" : s.enabled ? "bg-emerald-500" : "bg-slate-400"}`} />
                  <span className="font-medium text-xs truncate flex-1">{s.name}</span>
                  <button
                    type="button"
                    onClick={async (e) => {
                      e.stopPropagation();
                      await api.patch(`/api/v1/scripts/${s.id}`, { enabled: !s.enabled });
                      onRefresh();
                    }}
                    className={`p-0.5 rounded ${s.enabled ? "text-emerald-600" : "text-[var(--text-muted)]"}`}
                    title="Toggle enabled"
                  >
                    <Power className="w-3.5 h-3.5" />
                  </button>
                  <button
                    type="button"
                    onClick={async (e) => {
                      e.stopPropagation();
                      await api.delete(`/api/v1/scripts/${s.id}`);
                      onRefresh();
                    }}
                    className="p-0.5 rounded text-[var(--text-muted)] hover:text-rose-600"
                    title="Delete"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
                <div className="font-mono text-[11px] text-[var(--text-muted)] truncate mt-1">{s.match_spec}</div>
                <div className="flex items-center gap-1.5 mt-1 text-[10px] font-mono text-[var(--text-muted)]">
                  <span>{s.id}</span>
                  <span>·</span>
                  <span>{s.detected_hooks.join(", ") || "no hooks"}</span>
                  <span className="ml-auto">hits: {s.hits}</span>
                </div>
              </div>
            );
          })}
        </div>

        {/* Editor + Console */}
        <div className="flex flex-col min-h-0 overflow-hidden">
          <div className="flex flex-wrap items-center gap-2 px-3 py-2 border-b border-[var(--border-subtle)] bg-[var(--bg-surface)]">
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Script name"
              className="w-44 px-2 py-1 text-xs rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] focus:outline-none focus:border-indigo-500"
            />
            <input
              value={match}
              onChange={(e) => setMatch(e.target.value)}
              placeholder="Match pattern, e.g. *://api.example.com/*"
              className="flex-1 min-w-[200px] px-2 py-1 text-xs font-mono rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] focus:outline-none focus:border-indigo-500"
            />
            <span className="px-2 py-0.5 rounded text-[10.5px] font-mono bg-indigo-500/10 text-indigo-600 dark:text-indigo-400">
              Python 3
            </span>
            <button
              type="button"
              onClick={handleSave}
              disabled={saving}
              className="flex items-center gap-1 px-3 py-1 rounded-md text-xs font-medium bg-indigo-600 hover:bg-indigo-700 text-white disabled:opacity-50"
            >
              <Save className="w-3.5 h-3.5" />
              {saving ? "Saving..." : isNew || !activeScript ? "Create & Activate" : "Save & Hot-Reload"}
            </button>
          </div>

          {err && (
            <div className="px-3 py-1.5 text-xs font-mono bg-rose-500/10 text-rose-600 dark:text-rose-400 border-b border-rose-500/20">
              {err}
            </div>
          )}

          <div className="flex-1 min-h-0 p-2">
            <CodeEditor value={code} onChange={setCode} language="python" dark={dark} height="100%" className="h-full" />
          </div>

          {/* Live Console Panel */}
          <div className="h-44 shrink-0 border-t border-[var(--border-subtle)] flex flex-col bg-[var(--bg-surface)]">
            <div className="flex items-center justify-between px-3 py-1 border-b border-[var(--border-subtle)]">
              <span className="text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)] flex items-center gap-1.5">
                <Terminal className="w-3 h-3" /> Console Output ({logs.length})
              </span>
              <button type="button" onClick={onClearLogs} className="text-[11px] text-[var(--text-muted)] hover:text-[var(--text-primary)]">
                Clear
              </button>
            </div>
            <div className="flex-1 overflow-y-auto p-2 font-mono text-[11.5px] space-y-0.5">
              {logs.length === 0 ? (
                <div className="text-[var(--text-muted)] text-xs p-1">Use ctx.log(...) or print(...) inside scripts to stream output here.</div>
              ) : (
                logs.map((l) => (
                  <div
                    key={l.seq}
                    className={`whitespace-pre-wrap break-all ${
                      l.level === "error" ? "text-rose-600 dark:text-rose-400" : "text-[var(--text-primary)]"
                    }`}
                  >
                    <span className="text-[var(--text-muted)] mr-2">{fmtTime(l.ts)}</span>
                    <span className="text-indigo-600 dark:text-indigo-400 mr-2">[{l.script_id}]</span>
                    <span>{l.message}</span>
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};
