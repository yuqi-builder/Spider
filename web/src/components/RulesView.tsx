import React, { useRef, useState } from "react";
import { Download, Eye, Pencil, Plus, Power, Sparkles, Trash2, Upload } from "lucide-react";
import type { RuleItem } from "../types";
import { fmtTtl } from "../utils/format";

interface RulesViewProps {
  rules: RuleItem[];
  onNewRule: () => void;
  onEditRule: (rule: RuleItem) => void;
  onToggleRule: (rule: RuleItem) => void;
  onSoloRule: (rule: RuleItem) => void;
  onDeleteRule: (rule: RuleItem) => void;
  onShowHits: (rule: RuleItem) => void;
  onDisableAll: () => void;
  onClearAll: () => void;
  onImportYaml: (file: File) => void;
  onExportYaml: () => void;
  onBulkOp: (op: "enable" | "disable" | "delete", ids: string[]) => void;
}

export const RulesView: React.FC<RulesViewProps> = ({
  rules,
  onNewRule,
  onEditRule,
  onToggleRule,
  onSoloRule,
  onDeleteRule,
  onShowHits,
  onDisableAll,
  onClearAll,
  onImportYaml,
  onExportYaml,
  onBulkOp,
}) => {
  const [statusFilter, setStatusFilter] = useState<string>("");
  const [groupFilter, setGroupFilter] = useState("");
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const fileRef = useRef<HTMLInputElement | null>(null);

  const filtered = rules.filter((r) => {
    if (statusFilter && r.status !== statusFilter) return false;
    if (groupFilter.trim()) {
      const q = groupFilter.trim().toLowerCase();
      if (!(r.group || "").toLowerCase().includes(q) && !(r.name || "").toLowerCase().includes(q) && !r.match_spec.toLowerCase().includes(q)) {
        return false;
      }
    }
    return true;
  });

  const allChecked = filtered.length > 0 && filtered.every((r) => selectedIds.has(r.id));

  const toggleAll = () => {
    if (allChecked) setSelectedIds(new Set());
    else setSelectedIds(new Set(filtered.map((r) => r.id)));
  };

  const toggleOne = (id: string) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const runBulk = (op: "enable" | "disable" | "delete") => {
    const ids = [...selectedIds];
    if (!ids.length) return;
    onBulkOp(op, ids);
    setSelectedIds(new Set());
  };

  return (
    <div className="flex flex-col h-full bg-[var(--bg-canvas)] overflow-hidden">
      <header className="flex items-center justify-between px-5 py-3.5 border-b border-[var(--border-subtle)] bg-[var(--bg-surface)] shrink-0">
        <div>
          <h1 className="text-sm font-semibold">Mock &amp; Rewrite Rules</h1>
          <p className="text-xs text-[var(--text-muted)]">CLI, MCP, YAML, and Web rules stay synced in real time</p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => fileRef.current?.click()}
            className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-md text-xs border border-[var(--border-subtle)] bg-[var(--bg-canvas)] hover:bg-[var(--bg-hover)]"
          >
            <Upload className="w-3.5 h-3.5" />
            Import YAML
          </button>
          <input
            ref={fileRef}
            type="file"
            accept=".yaml,.yml"
            className="hidden"
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) onImportYaml(f);
              e.target.value = "";
            }}
          />
          <button
            type="button"
            onClick={onExportYaml}
            className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-md text-xs border border-[var(--border-subtle)] bg-[var(--bg-canvas)] hover:bg-[var(--bg-hover)]"
          >
            <Download className="w-3.5 h-3.5" />
            Export YAML
          </button>
          <button
            type="button"
            onClick={onNewRule}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-medium bg-indigo-600 hover:bg-indigo-700 text-white"
          >
            <Plus className="w-3.5 h-3.5" />
            New Rule
          </button>
        </div>
      </header>

      {/* Toolbar */}
      <div className="flex flex-wrap items-center gap-2 px-5 py-2.5 border-b border-[var(--border-subtle)] shrink-0">
        <div className="flex rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-0.5 text-xs">
          {["", "active", "disabled", "exhausted", "expired"].map((st) => (
            <button
              key={st || "all"}
              type="button"
              onClick={() => setStatusFilter(st)}
              className={`px-2.5 py-1 rounded-md capitalize transition ${
                statusFilter === st
                  ? "bg-[var(--bg-canvas)] text-[var(--text-primary)] font-medium shadow-xs"
                  : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
              }`}
            >
              {st || "All"}
            </button>
          ))}
        </div>

        {selectedIds.size > 0 && (
          <div className="flex items-center gap-1.5 pl-2 border-l border-[var(--border-subtle)]">
            <span className="text-xs text-[var(--text-muted)]">{selectedIds.size} selected</span>
            <button type="button" onClick={() => runBulk("enable")} className="px-2 py-1 text-xs rounded border border-[var(--border-subtle)] hover:bg-[var(--bg-hover)]">Enable</button>
            <button type="button" onClick={() => runBulk("disable")} className="px-2 py-1 text-xs rounded border border-[var(--border-subtle)] hover:bg-[var(--bg-hover)]">Disable</button>
            <button type="button" onClick={() => runBulk("delete")} className="px-2 py-1 text-xs rounded border border-rose-500/30 text-rose-600 hover:bg-rose-500/10">Delete</button>
          </div>
        )}

        <div className="flex-1" />

        <input
          type="search"
          value={groupFilter}
          onChange={(e) => setGroupFilter(e.target.value)}
          placeholder="Filter group, name, match..."
          className="px-2.5 py-1 text-xs rounded-md bg-[var(--bg-surface)] border border-[var(--border-subtle)] w-52 focus:outline-none focus:border-indigo-500"
        />
        <button
          type="button"
          onClick={onDisableAll}
          className="px-2.5 py-1 text-xs rounded-md border border-[var(--border-subtle)] hover:bg-[var(--bg-hover)]"
        >
          Disable All
        </button>
        <button
          type="button"
          onClick={onClearAll}
          className="px-2.5 py-1 text-xs rounded-md border border-rose-500/30 text-rose-600 hover:bg-rose-500/10"
        >
          Clear
        </button>
      </div>

      {/* Table */}
      <div className="flex-1 overflow-auto px-5 py-3">
        <div className="rounded-xl border border-[var(--border-subtle)] overflow-hidden">
          <table className="w-full text-xs border-collapse">
            <thead>
              <tr className="text-left text-[10.5px] uppercase tracking-wider text-[var(--text-muted)] bg-[var(--bg-surface)] border-b border-[var(--border-subtle)]">
                <th className="py-2 px-3 w-8">
                  <input type="checkbox" checked={allChecked} onChange={toggleAll} />
                </th>
                <th className="py-2 px-2 w-14">ID</th>
                <th className="py-2 px-2">Rule &amp; Match</th>
                <th className="py-2 px-2 w-28">Group / Src</th>
                <th className="py-2 px-2 w-48">Action</th>
                <th className="py-2 px-2 w-24">Hits / TTL</th>
                <th className="py-2 px-3 w-44 text-right">Controls</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--border-subtle)]/70">
              {filtered.length === 0 ? (
                <tr>
                  <td colSpan={7} className="py-12 text-center text-[var(--text-muted)]">
                    No mock rules yet. Click <strong>New Rule</strong>, import YAML, or add via CLI / MCP.
                  </td>
                </tr>
              ) : (
                filtered.map((r) => (
                  <tr key={r.id} className="hover:bg-[var(--bg-hover)]">
                    <td className="py-2 px-3">
                      <input type="checkbox" checked={selectedIds.has(r.id)} onChange={() => toggleOne(r.id)} />
                    </td>
                    <td className="py-2 px-2 font-mono font-semibold text-indigo-600 dark:text-indigo-400">{r.id}</td>
                    <td className="py-2 px-2">
                      <div className="flex items-center gap-1.5">
                        <StatusDot status={r.status} />
                        {r.name && <span className="font-medium text-[var(--text-primary)]">{r.name}</span>}
                        {r.priority !== 0 && (
                          <span className="text-[10px] font-mono px-1 rounded bg-[var(--bg-surface)] text-[var(--text-muted)]">
                            P{r.priority}
                          </span>
                        )}
                      </div>
                      <div className="font-mono text-[11.5px] text-[var(--text-secondary)] truncate max-w-[420px]" title={r.match_spec}>
                        {r.match_spec}
                      </div>
                    </td>
                    <td className="py-2 px-2">
                      {r.group && <div className="font-mono text-[11px] truncate">{r.group}</div>}
                      <div className="text-[10.5px] text-[var(--text-muted)]">
                        {r.source}
                        {r.session ? ` · ${r.session}` : ""}
                      </div>
                    </td>
                    <td className="py-2 px-2 font-mono text-[11px] text-[var(--text-secondary)] truncate max-w-[210px]" title={r.summary}>
                      {r.summary}
                    </td>
                    <td className="py-2 px-2 font-mono text-[11px] tabular-nums text-[var(--text-secondary)]">
                      <div>
                        {r.hits}
                        {r.times ? ` / ${r.times}` : ""}
                      </div>
                      <div className="text-[10.5px] text-[var(--text-muted)]">{fmtTtl(r.ttl_remaining)}</div>
                    </td>
                    <td className="py-2 px-3">
                      <div className="flex items-center justify-end gap-1">
                        <button
                          type="button"
                          onClick={() => onToggleRule(r)}
                          className={`p-1 rounded hover:bg-[var(--bg-surface)] ${r.enabled ? "text-emerald-600" : "text-[var(--text-muted)]"}`}
                          title={r.enabled ? "Disable" : "Enable"}
                        >
                          <Power className="w-3.5 h-3.5" />
                        </button>
                        <button
                          type="button"
                          onClick={() => onSoloRule(r)}
                          className="p-1 rounded hover:bg-[var(--bg-surface)] text-[var(--text-muted)] hover:text-amber-500"
                          title="Solo (enable exclusively)"
                        >
                          <Sparkles className="w-3.5 h-3.5" />
                        </button>
                        <button
                          type="button"
                          onClick={() => onShowHits(r)}
                          className="p-1 rounded hover:bg-[var(--bg-surface)] text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                          title="View hit flows"
                        >
                          <Eye className="w-3.5 h-3.5" />
                        </button>
                        <button
                          type="button"
                          onClick={() => onEditRule(r)}
                          className="p-1 rounded hover:bg-[var(--bg-surface)] text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                          title="Edit rule"
                        >
                          <Pencil className="w-3.5 h-3.5" />
                        </button>
                        <button
                          type="button"
                          onClick={() => onDeleteRule(r)}
                          className="p-1 rounded hover:bg-rose-500/10 text-[var(--text-muted)] hover:text-rose-600"
                          title="Delete"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};

const StatusDot: React.FC<{ status: RuleItem["status"] }> = ({ status }) => {
  const cls =
    status === "active"
      ? "bg-emerald-500"
      : status === "disabled"
        ? "bg-slate-400"
        : "bg-amber-500";
  return <span className={`w-2 h-2 rounded-full inline-block shrink-0 ${cls}`} title={status} />;
};
