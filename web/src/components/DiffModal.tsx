import React, { useEffect, useState } from "react";
import { GitCompareArrows, X } from "lucide-react";
import { api } from "../api";
import type { FlowSummary } from "../types";

interface DiffModalProps {
  open: boolean;
  flowA: string;
  flows: FlowSummary[];
  onClose: () => void;
}

export const DiffModal: React.FC<DiffModalProps> = ({ open, flowA, flows, onClose }) => {
  const [aId, setAId] = useState(flowA);
  const [bId, setBId] = useState("");
  const [result, setResult] = useState<any>(null);
  const [err, setErr] = useState("");
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (open) {
      setAId(flowA);
      const other = flows.find((f) => f.id !== flowA);
      setBId(other?.id || flowA);
      setResult(null);
      setErr("");
    }
  }, [open, flowA, flows]);

  const runDiff = async () => {
    if (!aId || !bId) return;
    setLoading(true);
    setErr("");
    try {
      const data = await api.get("/api/v1/flows/diff", { a: aId, b: bId });
      setResult(data);
    } catch (e: any) {
      setErr(e?.message || "Diff failed");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (open && aId && bId && aId !== bId) {
      runDiff();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, aId, bId]);

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-[2px] p-4">
      <div className="w-full max-w-4xl max-h-[88vh] flex flex-col rounded-2xl border border-[var(--border-strong)] bg-[var(--bg-elevated)] shadow-2xl overflow-hidden">
        <div className="flex items-center justify-between px-5 py-3.5 border-b border-[var(--border-subtle)]">
          <h3 className="text-sm font-semibold flex items-center gap-2">
            <GitCompareArrows className="w-4 h-4 text-indigo-500" />
            Flow Diff
          </h3>
          <button type="button" onClick={onClose} className="p-1 rounded hover:bg-[var(--bg-hover)] text-[var(--text-muted)]">
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="flex items-center gap-2 px-5 py-3 border-b border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs">
          <span className="text-[var(--text-muted)]">Flow A:</span>
          <input
            value={aId}
            onChange={(e) => setAId(e.target.value)}
            className="w-24 px-2 py-1 font-mono rounded border border-[var(--border-subtle)] bg-[var(--bg-canvas)]"
          />
          <span className="text-[var(--text-muted)]">vs Flow B:</span>
          <select
            value={bId}
            onChange={(e) => setBId(e.target.value)}
            className="flex-1 px-2 py-1 font-mono rounded border border-[var(--border-subtle)] bg-[var(--bg-canvas)]"
          >
            {flows.map((f) => (
              <option key={f.id} value={f.id}>
                {f.id} · {f.method} {f.host}{f.path} ({f.status ?? "ERR"})
              </option>
            ))}
          </select>
          <button
            type="button"
            onClick={runDiff}
            disabled={loading}
            className="px-3 py-1 rounded-md bg-indigo-600 hover:bg-indigo-700 text-white font-medium"
          >
            Compare
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-5 space-y-4 text-xs">
          {err && <div className="p-3 rounded-lg bg-rose-500/10 text-rose-600">{err}</div>}
          {result && (
            <>
              {Object.keys(result.meta_diff || {}).length > 0 && (
                <DiffSection title="Metadata Changes">
                  <div className="divide-y divide-[var(--border-subtle)] font-mono">
                    {Object.entries(result.meta_diff).map(([k, v]: [string, any]) => (
                      <div key={k} className="grid grid-cols-[120px_1fr_1fr] gap-2 px-3 py-1.5">
                        <span className="font-semibold">{k}</span>
                        <span className="text-rose-600 dark:text-rose-400 bg-rose-500/8 px-1.5 rounded">- {String(v.a)}</span>
                        <span className="text-emerald-600 dark:text-emerald-400 bg-emerald-500/8 px-1.5 rounded">+ {String(v.b)}</span>
                      </div>
                    ))}
                  </div>
                </DiffSection>
              )}

              <BodyDiffBlock title="Response Body Diff" bodyDiff={result.response?.body} />
              <HeaderDiffBlock title="Response Headers Diff" hDiff={result.response?.headers} />
              <BodyDiffBlock title="Request Body Diff" bodyDiff={result.request?.body} />
              <HeaderDiffBlock title="Request Headers Diff" hDiff={result.request?.headers} />
            </>
          )}
        </div>
      </div>
    </div>
  );
};

const DiffSection: React.FC<{ title: string; children: React.ReactNode }> = ({ title, children }) => (
  <div className="rounded-xl border border-[var(--border-subtle)] overflow-hidden">
    <div className="px-3 py-1.5 bg-[var(--bg-surface)] border-b border-[var(--border-subtle)] font-semibold text-[11px] uppercase tracking-wider text-[var(--text-muted)]">
      {title}
    </div>
    {children}
  </div>
);

const HeaderDiffBlock: React.FC<{ title: string; hDiff: any }> = ({ title, hDiff }) => {
  if (!hDiff) return null;
  const added = Object.entries(hDiff.added || {});
  const removed = Object.entries(hDiff.removed || {});
  const changed = Object.entries(hDiff.changed || {});
  if (!added.length && !removed.length && !changed.length) return null;
  return (
    <DiffSection title={title}>
      <div className="p-2.5 space-y-1 font-mono text-[11.5px]">
        {removed.map(([k, v]) => (
          <div key={`r-${k}`} className="px-2 py-0.5 rounded bg-rose-500/10 text-rose-600 dark:text-rose-400">
            - {k}: {String(v)}
          </div>
        ))}
        {added.map(([k, v]) => (
          <div key={`a-${k}`} className="px-2 py-0.5 rounded bg-emerald-500/10 text-emerald-600 dark:text-emerald-400">
            + {k}: {String(v)}
          </div>
        ))}
        {changed.map(([k, v]: [string, any]) => (
          <div key={`c-${k}`} className="grid grid-cols-2 gap-2">
            <div className="px-2 py-0.5 rounded bg-rose-500/10 text-rose-600 dark:text-rose-400 break-all">- {k}: {String(v.a)}</div>
            <div className="px-2 py-0.5 rounded bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 break-all">+ {k}: {String(v.b)}</div>
          </div>
        ))}
      </div>
    </DiffSection>
  );
};

const BodyDiffBlock: React.FC<{ title: string; bodyDiff: any }> = ({ title, bodyDiff }) => {
  if (!bodyDiff) return null;
  if (bodyDiff.equal) {
    return (
      <DiffSection title={title}>
        <div className="p-3 text-[var(--text-muted)]">Identical</div>
      </DiffSection>
    );
  }
  if (bodyDiff.format === "json") {
    return (
      <DiffSection title={`${title} (JSON · ${(bodyDiff.changes || []).length} changes)`}>
        <div className="divide-y divide-[var(--border-subtle)] font-mono text-[11.5px]">
          {(bodyDiff.changes || []).map((c: any, idx: number) => (
            <div key={idx} className="grid grid-cols-[minmax(140px,28%)_1fr_1fr] gap-2 px-3 py-1.5 items-start">
              <span className="font-semibold text-indigo-600 dark:text-indigo-400 break-all">{c.path}</span>
              <span className="px-1.5 py-0.5 rounded bg-rose-500/10 text-rose-600 dark:text-rose-400 break-all">
                {c.kind === "added" ? "—" : JSON.stringify(c.a)}
              </span>
              <span className="px-1.5 py-0.5 rounded bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 break-all">
                {c.kind === "removed" ? "—" : JSON.stringify(c.b)}
              </span>
            </div>
          ))}
        </div>
      </DiffSection>
    );
  }
  return (
    <DiffSection title={title}>
      <pre className="p-3 m-0 font-mono text-[11.5px] overflow-x-auto whitespace-pre-wrap">
        {bodyDiff.unified_diff || `Binary diff (${bodyDiff.size_a} B vs ${bodyDiff.size_b} B)`}
      </pre>
    </DiffSection>
  );
};
