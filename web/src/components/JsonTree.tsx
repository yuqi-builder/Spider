import React, { useState } from "react";
import { ChevronRight, ChevronDown, Copy } from "lucide-react";

interface JsonNodeProps {
  name?: string;
  value: unknown;
  path: string;
  depth?: number;
  defaultOpenDepth?: number;
  onCopy?: (text: string, label: string) => void;
}

const JsonNode: React.FC<JsonNodeProps> = ({
  name,
  value,
  path,
  depth = 0,
  defaultOpenDepth = 3,
  onCopy,
}) => {
  const [open, setOpen] = useState(depth < defaultOpenDepth);
  const isArr = Array.isArray(value);
  const isObj = value !== null && typeof value === "object";

  if (!isObj) {
    let valEl: React.ReactNode;
    if (value === null) {
      valEl = <span className="text-slate-400 italic">null</span>;
    } else if (typeof value === "boolean") {
      valEl = <span className="text-violet-600 dark:text-violet-400 font-medium">{String(value)}</span>;
    } else if (typeof value === "number") {
      valEl = <span className="text-amber-600 dark:text-amber-400">{String(value)}</span>;
    } else {
      valEl = <span className="text-emerald-700 dark:text-emerald-400 break-all">"{String(value)}"</span>;
    }

    return (
      <div className="group flex items-start gap-1 py-0.5 px-1 rounded hover:bg-[var(--bg-hover)] leading-5">
        <span className="w-3.5 shrink-0" />
        {name !== undefined && (
          <span className="text-sky-700 dark:text-sky-300 shrink-0">
            {name}
            <span className="text-[var(--text-muted)]">: </span>
          </span>
        )}
        <span className="flex-1 min-w-0">{valEl}</span>
        {onCopy && (
          <button
            type="button"
            title={`Copy path: ${path}`}
            onClick={() => onCopy(path, `Copied ${path}`)}
            className="opacity-0 group-hover:opacity-100 px-1 py-0.5 text-[10px] rounded text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-surface)] transition"
          >
            <Copy className="w-3 h-3" />
          </button>
        )}
      </div>
    );
  }

  const entries = isArr
    ? (value as unknown[]).map((v, i) => [String(i), v] as const)
    : Object.entries(value as Record<string, unknown>);
  const count = entries.length;
  const openChar = isArr ? "[" : "{";
  const closeChar = isArr ? "]" : "}";

  return (
    <div>
      <div
        onClick={() => setOpen((o) => !o)}
        className="group flex items-center gap-1 py-0.5 px-1 rounded hover:bg-[var(--bg-hover)] cursor-pointer select-none leading-5"
      >
        <span className="w-3.5 h-3.5 flex items-center justify-center text-[var(--text-muted)] shrink-0">
          {open ? <ChevronDown className="w-3 h-3" /> : <ChevronRight className="w-3 h-3" />}
        </span>
        {name !== undefined && (
          <span className="text-sky-700 dark:text-sky-300">
            {name}
            <span className="text-[var(--text-muted)]">: </span>
          </span>
        )}
        <span className="text-[var(--text-muted)]">
          {openChar}
          {!open && <span className="mx-1 text-[11px]">{count} {count === 1 ? "item" : "items"}</span>}
          {!open && closeChar}
        </span>
        {open && <span className="text-[11px] text-[var(--text-muted)] ml-1">{count}</span>}
        {onCopy && (
          <button
            type="button"
            title={`Copy JSONPath: ${path}`}
            onClick={(e) => {
              e.stopPropagation();
              onCopy(path, `Copied ${path}`);
            }}
            className="ml-auto opacity-0 group-hover:opacity-100 px-1 py-0.5 text-[10px] rounded text-[var(--text-muted)] hover:text-[var(--text-primary)]"
          >
            <Copy className="w-3 h-3" />
          </button>
        )}
      </div>
      {open && (
        <div className="pl-4 border-l border-[var(--border-subtle)] ml-2">
          {entries.map(([k, v]) => {
            const childPath = isArr ? `${path}[${k}]` : `${path}.${k}`;
            return (
              <JsonNode
                key={k}
                name={isArr ? `[${k}]` : k}
                value={v}
                path={childPath}
                depth={depth + 1}
                defaultOpenDepth={defaultOpenDepth}
                onCopy={onCopy}
              />
            );
          })}
          <div className="text-[var(--text-muted)] pl-1">{closeChar}</div>
        </div>
      )}
    </div>
  );
};

export const JsonTree: React.FC<{
  data: unknown;
  onCopy?: (text: string, label: string) => void;
}> = ({ data, onCopy }) => {
  return (
    <div className="font-mono text-[12px] p-2 overflow-auto">
      <JsonNode value={data} path="$" depth={0} defaultOpenDepth={3} onCopy={onCopy} />
    </div>
  );
};
