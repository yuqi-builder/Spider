import React, { useEffect, useState } from "react";
import { FolderOpen, FileText, X } from "lucide-react";
import { api } from "../api";
import type { RuleItem } from "../types";
import { CodeEditor } from "./CodeEditor";

export interface RuleModalDraft {
  id?: string;
  name?: string;
  group?: string;
  session?: string;
  priority?: number;
  times?: number | null;
  ttl?: string;
  method?: string;
  url?: string;
  matchQuery?: string;
  matchHeader?: string;
  matchBody?: string;
  matchBodyJson?: string;
  actionType?: string;
  status?: string;
  delayMs?: string;
  faultKind?: string;
  headers?: string;
  body?: string;
  ops?: string;
  merge?: string;
  reqHeaders?: string;
  delReqHeaders?: string;
  reqQuery?: string;
  reqOps?: string;
  mapTarget?: string;
  mapStrip?: string;
  mapPreserveHost?: boolean;
  localPath?: string;
  localStrip?: string;
  localFallback?: boolean;
  localHeaders?: string;
  wsMode?: string;
  wsDir?: string;
  wsContains?: string;
  wsPayload?: string;
}

export function ruleToDraft(r: RuleItem): RuleModalDraft {
  const m = r.match || {};
  const a = r.action || {};
  return {
    id: r.id,
    name: r.name || "",
    group: r.group || "",
    session: r.session || "",
    priority: r.priority || 0,
    times: r.times,
    ttl: r.ttl_remaining ? `${r.ttl_remaining}s` : "0",
    method: m.method || "*",
    url: m.url || "*",
    matchQuery: m.query ? JSON.stringify(m.query) : "",
    matchHeader: m.header ? JSON.stringify(m.header) : "",
    matchBody: m.body_contains || "",
    matchBodyJson: m.body_json ? JSON.stringify(m.body_json) : "",
    actionType: a.type || "replace",
    status: a.status != null ? String(a.status) : "",
    delayMs: a.delay_ms != null ? String(a.delay_ms) : "",
    faultKind: a.kind || "delay",
    headers: a.headers ? JSON.stringify(a.headers) : "",
    body: a.body_json !== undefined ? JSON.stringify(a.body_json, null, 2) : a.body || "",
    ops: (a.ops || []).join("\n"),
    merge: a.merge !== undefined ? JSON.stringify(a.merge, null, 2) : "",
    reqHeaders: a.req_headers ? JSON.stringify(a.req_headers) : "",
    delReqHeaders: (a.del_req_headers || []).join(", "),
    reqQuery: a.req_query ? JSON.stringify(a.req_query) : "",
    reqOps: (a.req_ops || []).join("\n"),
    mapTarget: a.target || "",
    mapStrip: a.strip_prefix || "",
    mapPreserveHost: Boolean(a.preserve_host),
    localPath: a.path || "",
    localStrip: a.strip_prefix || "",
    localFallback: Boolean(a.fallback_to_remote),
    localHeaders: a.headers ? JSON.stringify(a.headers) : "",
    wsMode: a.mode || "replace",
    wsDir: m.ws_direction || "*",
    wsContains: m.ws_contains || "",
    wsPayload:
      a.mode === "patch"
        ? (a.ops || []).join("\n")
        : a.body_json !== undefined
          ? JSON.stringify(a.body_json, null, 2)
          : a.body || "",
  };
}

interface RuleModalProps {
  open: boolean;
  initial: RuleModalDraft | null;
  dark: boolean;
  onClose: () => void;
  onSaved: () => void;
}

export const RuleModal: React.FC<RuleModalProps> = ({ open, initial, dark, onClose, onSaved }) => {
  const [d, setD] = useState<RuleModalDraft>({});
  const [localStat, setLocalStat] = useState<any>(null);
  const [err, setErr] = useState("");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (open) {
      setD({
        method: "*",
        url: "",
        actionType: "replace",
        ttl: "30m",
        priority: 0,
        faultKind: "delay",
        wsMode: "replace",
        wsDir: "*",
        ...(initial || {}),
      });
      setErr("");
      setLocalStat(null);
    }
  }, [open, initial]);

  useEffect(() => {
    if (!open || d.actionType !== "map_local" || !d.localPath?.trim()) {
      setLocalStat(null);
      return;
    }
    const t = setTimeout(() => {
      api.post("/api/v1/fs/stat", { path: d.localPath }).then(setLocalStat).catch(() => setLocalStat(null));
    }, 250);
    return () => clearTimeout(t);
  }, [open, d.actionType, d.localPath]);

  if (!open) return null;

  const set = (patch: Partial<RuleModalDraft>) => setD((prev) => ({ ...prev, ...patch }));

  const pickLocal = async (kind: "file" | "dir") => {
    try {
      const res = await api.post("/api/v1/fs/pick", { kind, initial_path: d.localPath || undefined });
      if (!res.canceled && res.path) {
        set({ localPath: res.path });
        setLocalStat(res);
      }
    } catch (e: any) {
      setErr(e?.message || "Native picker failed");
    }
  };

  const parseJsonOpt = (raw: string | undefined, field: string) => {
    const s = (raw || "").trim();
    if (!s) return undefined;
    try {
      return JSON.parse(s);
    } catch (e: any) {
      throw new Error(`${field} must be valid JSON: ${e.message}`);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErr("");
    setSaving(true);
    try {
      const match: Record<string, any> = {
        method: d.method || "*",
        url: (d.url || "*").trim(),
      };
      const mq = parseJsonOpt(d.matchQuery, "Match Query");
      if (mq) match.query = mq;
      const mh = parseJsonOpt(d.matchHeader, "Match Headers");
      if (mh) match.header = mh;
      if (d.matchBody?.trim()) match.body_contains = d.matchBody.trim();
      const mbj = parseJsonOpt(d.matchBodyJson, "Match Body JSON");
      if (mbj) match.body_json = mbj;

      const t = d.actionType || "replace";
      const action: Record<string, any> = { type: t };
      if (d.delayMs?.trim()) action.delay_ms = Number(d.delayMs);

      if (t === "replace" || t === "error") {
        action.status = d.status?.trim() ? Number(d.status) : t === "error" ? 500 : 200;
        const h = parseJsonOpt(d.headers, "Response Headers");
        if (h) action.headers = h;
        const bodyText = d.body || "";
        if (bodyText.trim()) {
          try {
            action.body_json = JSON.parse(bodyText);
          } catch {
            action.body = bodyText;
          }
        }
      } else if (t === "patch") {
        action.ops = (d.ops || "")
          .split("\n")
          .map((x) => x.trim())
          .filter(Boolean);
        const mg = parseJsonOpt(d.merge, "Merge Patch");
        if (mg !== undefined) action.merge = mg;
        if (d.status?.trim()) action.status = Number(d.status);
      } else if (t === "fault") {
        action.kind = d.faultKind || "delay";
        if (action.kind === "delay" && !action.delay_ms) action.delay_ms = 2000;
      } else if (t === "rewrite") {
        const rh = parseJsonOpt(d.reqHeaders, "Request Headers");
        if (rh) action.req_headers = rh;
        if (d.delReqHeaders?.trim()) {
          action.del_req_headers = d.delReqHeaders
            .split(",")
            .map((x) => x.trim())
            .filter(Boolean);
        }
        const rq = parseJsonOpt(d.reqQuery, "Request Query");
        if (rq) action.req_query = rq;
        const ro = (d.reqOps || "")
          .split("\n")
          .map((x) => x.trim())
          .filter(Boolean);
        if (ro.length) action.req_ops = ro;
        if (d.status?.trim()) action.status = Number(d.status);
      } else if (t === "map_remote") {
        action.target = (d.mapTarget || "").trim();
        if (d.mapStrip?.trim()) action.strip_prefix = d.mapStrip.trim();
        if (d.mapPreserveHost) action.preserve_host = true;
      } else if (t === "map_local") {
        action.path = (d.localPath || "").trim();
        if (d.localStrip?.trim()) action.strip_prefix = d.localStrip.trim();
        if (d.localFallback) action.fallback_to_remote = true;
        if (d.status?.trim()) action.status = Number(d.status);
        const lh = parseJsonOpt(d.localHeaders, "Response Headers");
        if (lh) action.headers = lh;
      } else if (t === "ws_mock") {
        if (d.wsDir && d.wsDir !== "*") match.ws_direction = d.wsDir;
        if (d.wsContains?.trim()) match.ws_contains = d.wsContains.trim();
        action.mode = d.wsMode || "replace";
        if (action.mode === "patch") {
          action.ops = (d.wsPayload || "")
            .split("\n")
            .map((x) => x.trim())
            .filter(Boolean);
        } else if (action.mode === "replace") {
          action.body = d.wsPayload || "";
        }
      }

      const payload: Record<string, any> = {
        name: d.name?.trim() || null,
        group: d.group?.trim() || null,
        session: d.session?.trim() || null,
        priority: Number(d.priority || 0),
        times: d.times || null,
        ttl: d.ttl?.trim() ?? "30m",
        match,
        action,
      };

      if (d.id) {
        await api.patch(`/api/v1/rules/${d.id}`, payload);
      } else {
        await api.post("/api/v1/rules", payload);
      }
      onSaved();
      onClose();
    } catch (e: any) {
      setErr(e?.message || "Failed to save rule");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-[2px] p-4">
      <div className="w-full max-w-2xl max-h-[90vh] flex flex-col rounded-2xl border border-[var(--border-strong)] bg-[var(--bg-elevated)] shadow-2xl overflow-hidden">
        <div className="flex items-center justify-between px-5 py-3.5 border-b border-[var(--border-subtle)]">
          <h3 className="text-sm font-semibold">{d.id ? `Edit Rule ${d.id}` : "New Mock Rule"}</h3>
          <button type="button" onClick={onClose} className="p-1 rounded hover:bg-[var(--bg-hover)] text-[var(--text-muted)]">
            <X className="w-4 h-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="flex-1 overflow-y-auto p-5 space-y-4 text-xs">
          <div className="grid grid-cols-3 gap-2.5">
            <Field label="Name">
              <input className="input-base" value={d.name || ""} onChange={(e) => set({ name: e.target.value })} placeholder="e.g. vip-user" />
            </Field>
            <Field label="Group">
              <input className="input-base" value={d.group || ""} onChange={(e) => set({ group: e.target.value })} placeholder="e.g. checkout" />
            </Field>
            <Field label="Session (blank=global)">
              <input className="input-base font-mono" value={d.session || ""} onChange={(e) => set({ session: e.target.value })} placeholder="agent-a" />
            </Field>
          </div>

          <div className="grid grid-cols-3 gap-2.5">
            <Field label="Priority">
              <input type="number" className="input-base" value={d.priority ?? 0} onChange={(e) => set({ priority: Number(e.target.value) })} />
            </Field>
            <Field label="Max Hits (blank=∞)">
              <input type="number" min={1} className="input-base" value={d.times ?? ""} onChange={(e) => set({ times: e.target.value ? Number(e.target.value) : null })} placeholder="∞" />
            </Field>
            <Field label="TTL (0=forever)">
              <input className="input-base font-mono" value={d.ttl ?? "30m"} onChange={(e) => set({ ttl: e.target.value })} placeholder="30m / 0" />
            </Field>
          </div>

          {/* Match */}
          <div className="rounded-xl border border-[var(--border-subtle)] p-3.5 space-y-2.5 bg-[var(--bg-surface)]/40">
            <div className="text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">Match Condition</div>
            <div className="flex gap-2">
              <select className="input-base w-28 font-mono" value={d.method || "*"} onChange={(e) => set({ method: e.target.value })}>
                {["*", "GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"].map((m) => (
                  <option key={m} value={m}>{m}</option>
                ))}
              </select>
              <input
                required
                className="input-base flex-1 font-mono"
                value={d.url || ""}
                onChange={(e) => set({ url: e.target.value })}
                placeholder="*://api.example.com/v1/user/* or re:^https://.*/users/\\d+$"
              />
            </div>
            <div className="grid grid-cols-2 gap-2.5">
              <Field label="Match Body JSON (optional)">
                <input className="input-base font-mono" value={d.matchBodyJson || ""} onChange={(e) => set({ matchBodyJson: e.target.value })} placeholder='{".operationName": "GetUser"}' />
              </Field>
              <Field label="Match Body Contains / re:">
                <input className="input-base font-mono" value={d.matchBody || ""} onChange={(e) => set({ matchBody: e.target.value })} placeholder="GetUser" />
              </Field>
            </div>
          </div>

          {/* Action */}
          <div className="rounded-xl border border-[var(--border-subtle)] p-3.5 space-y-3 bg-[var(--bg-surface)]/40">
            <div className="text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">Action</div>
            <div className="flex flex-wrap gap-2">
              <select className="input-base w-48" value={d.actionType || "replace"} onChange={(e) => set({ actionType: e.target.value })}>
                <option value="replace">Replace Response</option>
                <option value="patch">Patch Real JSON</option>
                <option value="error">Return Error</option>
                <option value="fault">Network Fault</option>
                <option value="rewrite">Rewrite Request</option>
                <option value="map_remote">Map Remote (Forward)</option>
                <option value="map_local">Map Local (File / Dir)</option>
                <option value="ws_mock">WebSocket Frame Mock</option>
              </select>
              {["replace", "error", "patch", "rewrite", "map_local"].includes(d.actionType || "") && (
                <input type="number" className="input-base w-24 font-mono" value={d.status || ""} onChange={(e) => set({ status: e.target.value })} placeholder="Status" />
              )}
              {d.actionType === "fault" && (
                <select className="input-base w-28 font-mono" value={d.faultKind || "delay"} onChange={(e) => set({ faultKind: e.target.value })}>
                  <option value="delay">delay</option>
                  <option value="timeout">timeout</option>
                  <option value="reset">reset</option>
                </select>
              )}
              <input type="number" min={0} className="input-base w-28 font-mono" value={d.delayMs || ""} onChange={(e) => set({ delayMs: e.target.value })} placeholder="Delay ms" />
            </div>

            {(d.actionType === "replace" || d.actionType === "error") && (
              <div className="space-y-2">
                <Field label="Response Headers (JSON)">
                  <input className="input-base font-mono" value={d.headers || ""} onChange={(e) => set({ headers: e.target.value })} placeholder='{"Content-Type": "application/json"}' />
                </Field>
                <Field label="Response Body">
                  <CodeEditor value={d.body || ""} onChange={(v) => set({ body: v })} language="json" dark={dark} height="170px" />
                </Field>
              </div>
            )}

            {d.actionType === "patch" && (
              <div className="space-y-2">
                <Field label="Patch Operations (one per line)">
                  <textarea rows={3} className="input-base font-mono" value={d.ops || ""} onChange={(e) => set({ ops: e.target.value })} placeholder={".data.vip = true\ndel(.data.ads)"} />
                </Field>
                <Field label="RFC 7386 JSON Merge Patch (optional)">
                  <CodeEditor value={d.merge || ""} onChange={(v) => set({ merge: v })} language="json" dark={dark} height="100px" />
                </Field>
              </div>
            )}

            {d.actionType === "rewrite" && (
              <div className="grid grid-cols-2 gap-2.5">
                <Field label="Set Request Headers (JSON)">
                  <input className="input-base font-mono" value={d.reqHeaders || ""} onChange={(e) => set({ reqHeaders: e.target.value })} placeholder='{"X-Canary": "1"}' />
                </Field>
                <Field label="Delete Request Headers (comma-sep)">
                  <input className="input-base font-mono" value={d.delReqHeaders || ""} onChange={(e) => set({ delReqHeaders: e.target.value })} placeholder="X-Old" />
                </Field>
                <Field label="Set Query Params (JSON)">
                  <input className="input-base font-mono" value={d.reqQuery || ""} onChange={(e) => set({ reqQuery: e.target.value })} placeholder='{"debug": "1"}' />
                </Field>
                <Field label="Request JSON Patch Ops">
                  <textarea rows={2} className="input-base font-mono" value={d.reqOps || ""} onChange={(e) => set({ reqOps: e.target.value })} placeholder=".variables.debug = true" />
                </Field>
              </div>
            )}

            {d.actionType === "map_remote" && (
              <div className="space-y-2">
                <Field label="Target Upstream URL">
                  <input className="input-base font-mono" value={d.mapTarget || ""} onChange={(e) => set({ mapTarget: e.target.value })} placeholder="http://127.0.0.1:3000" />
                </Field>
                <div className="flex items-center gap-4">
                  <Field label="Strip Path Prefix" className="flex-1">
                    <input className="input-base font-mono" value={d.mapStrip || ""} onChange={(e) => set({ mapStrip: e.target.value })} placeholder="/v1" />
                  </Field>
                  <label className="flex items-center gap-2 pt-4 cursor-pointer">
                    <input type="checkbox" checked={Boolean(d.mapPreserveHost)} onChange={(e) => set({ mapPreserveHost: e.target.checked })} />
                    <span>Preserve Host header</span>
                  </label>
                </div>
              </div>
            )}

            {d.actionType === "map_local" && (
              <div className="space-y-2.5">
                <Field label="Local File or Directory">
                  <div className="flex gap-1.5">
                    <input className="input-base flex-1 font-mono" value={d.localPath || ""} onChange={(e) => set({ localPath: e.target.value })} placeholder="/path/to/mock.json or /path/to/dist" />
                    <button type="button" onClick={() => pickLocal("file")} className="px-2.5 py-1 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] hover:bg-[var(--bg-hover)] flex items-center gap-1 shrink-0">
                      <FileText className="w-3.5 h-3.5" /> File
                    </button>
                    <button type="button" onClick={() => pickLocal("dir")} className="px-2.5 py-1 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] hover:bg-[var(--bg-hover)] flex items-center gap-1 shrink-0">
                      <FolderOpen className="w-3.5 h-3.5" /> Folder
                    </button>
                  </div>
                  {localStat && (
                    <div className={`text-[11px] mt-1 font-mono ${localStat.exists ? "text-emerald-600 dark:text-emerald-400" : "text-rose-600"}`}>
                      {localStat.exists
                        ? localStat.is_dir
                          ? "✓ Directory ready (live hot-served)"
                          : `✓ File ready (${localStat.size} B)`
                        : "✕ Path not found"}
                    </div>
                  )}
                </Field>
                <div className="flex items-center gap-4">
                  <Field label="Strip Prefix (dir)" className="flex-1">
                    <input className="input-base font-mono" value={d.localStrip || ""} onChange={(e) => set({ localStrip: e.target.value })} placeholder="/static" />
                  </Field>
                  <label className="flex items-center gap-2 pt-4 cursor-pointer">
                    <input type="checkbox" checked={Boolean(d.localFallback)} onChange={(e) => set({ localFallback: e.target.checked })} />
                    <span>Fallback to remote if missing</span>
                  </label>
                </div>
                <Field label="Custom Response Headers (JSON)">
                  <input className="input-base font-mono" value={d.localHeaders || ""} onChange={(e) => set({ localHeaders: e.target.value })} placeholder='{"Access-Control-Allow-Origin": "*"}' />
                </Field>
              </div>
            )}

            {d.actionType === "ws_mock" && (
              <div className="space-y-2">
                <div className="grid grid-cols-3 gap-2">
                  <Field label="Mode">
                    <select className="input-base" value={d.wsMode || "replace"} onChange={(e) => set({ wsMode: e.target.value })}>
                      <option value="replace">replace</option>
                      <option value="patch">patch</option>
                      <option value="drop">drop</option>
                    </select>
                  </Field>
                  <Field label="Direction">
                    <select className="input-base" value={d.wsDir || "*"} onChange={(e) => set({ wsDir: e.target.value })}>
                      <option value="*">Both</option>
                      <option value="server">Server</option>
                      <option value="client">Client</option>
                    </select>
                  </Field>
                  <Field label="Contains">
                    <input className="input-base font-mono" value={d.wsContains || ""} onChange={(e) => set({ wsContains: e.target.value })} placeholder="ping" />
                  </Field>
                </div>
                <Field label="Replacement Body or Patch Ops">
                  <CodeEditor value={d.wsPayload || ""} onChange={(v) => set({ wsPayload: v })} language="json" dark={dark} height="120px" />
                </Field>
              </div>
            )}
          </div>

          {err && <div className="p-2.5 rounded-lg bg-rose-500/10 border border-rose-500/30 text-rose-600 dark:text-rose-400">{err}</div>}

          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={onClose} className="px-3.5 py-1.5 rounded-md border border-[var(--border-subtle)] hover:bg-[var(--bg-hover)]">
              Cancel
            </button>
            <button type="submit" disabled={saving} className="px-4 py-1.5 rounded-md bg-indigo-600 hover:bg-indigo-700 text-white font-medium disabled:opacity-50">
              {saving ? "Saving..." : "Save Rule"}
            </button>
          </div>
        </form>
      </div>
      <style>{`.input-base { width: 100%; padding: 6px 8px; border-radius: 6px; border: 1px solid var(--border-subtle); background: var(--bg-canvas); color: var(--text-primary); font-size: 12px; } .input-base:focus { outline: none; border-color: var(--accent); }`}</style>
    </div>
  );
};

const Field: React.FC<{ label: string; className?: string; children: React.ReactNode }> = ({ label, className = "", children }) => (
  <label className={`block space-y-1 ${className}`}>
    <span className="text-[11px] font-medium text-[var(--text-secondary)]">{label}</span>
    {children}
  </label>
);
