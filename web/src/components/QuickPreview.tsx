import React, { useEffect, useState } from "react";
import { Sparkles, Copy, X } from "lucide-react";
import { detectQuickPreview, QuickPreviewResult } from "../utils/format";

interface QuickPreviewProps {
  onCopy: (text: string, label: string) => void;
}

export const QuickPreview: React.FC<QuickPreviewProps> = ({ onCopy }) => {
  const [preview, setPreview] = useState<{ res: QuickPreviewResult; x: number; y: number } | null>(null);

  useEffect(() => {
    const handleMouseUp = (e: MouseEvent) => {
      const target = e.target as HTMLElement | null;
      if (target?.closest("[data-quick-preview]")) return;
      const sel = window.getSelection();
      const text = sel?.toString() || "";
      const res = detectQuickPreview(text);
      if (!res) {
        setPreview(null);
        return;
      }
      const x = Math.min(window.innerWidth - 410, Math.max(12, e.clientX - 40));
      const y = Math.min(window.innerHeight - 240, Math.max(12, e.clientY + 14));
      setPreview({ res, x, y });
    };
    const handleKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setPreview(null);
    };
    document.addEventListener("mouseup", handleMouseUp);
    document.addEventListener("keydown", handleKey);
    return () => {
      document.removeEventListener("mouseup", handleMouseUp);
      document.removeEventListener("keydown", handleKey);
    };
  }, []);

  if (!preview) return null;

  return (
    <div
      data-quick-preview
      style={{ left: preview.x, top: preview.y }}
      className="fixed z-50 w-[390px] max-w-[92vw] rounded-xl border border-[var(--border-strong)] bg-[var(--bg-elevated)] shadow-2xl overflow-hidden backdrop-blur-md"
    >
      <div className="flex items-center justify-between px-3 py-2 border-b border-[var(--border-subtle)] bg-[var(--bg-surface)]">
        <div className="flex items-center gap-1.5 min-w-0">
          <Sparkles className="w-3.5 h-3.5 text-indigo-500 shrink-0" />
          <span className="text-[11px] font-semibold uppercase tracking-wide text-indigo-600 dark:text-indigo-400">
            {preview.res.kind}
          </span>
          <span className="text-xs font-medium truncate text-[var(--text-secondary)]">
            {preview.res.title}
          </span>
        </div>
        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={() => onCopy(preview.res.content, `Copied ${preview.res.kind}`)}
            className="p-1 rounded hover:bg-[var(--bg-hover)] text-[var(--text-muted)] hover:text-[var(--text-primary)]"
            title="Copy decoded value"
          >
            <Copy className="w-3.5 h-3.5" />
          </button>
          <button
            type="button"
            onClick={() => setPreview(null)}
            className="p-1 rounded hover:bg-[var(--bg-hover)] text-[var(--text-muted)] hover:text-[var(--text-primary)]"
          >
            <X className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>
      {preview.res.meta && (
        <div className="px-3 py-1 text-[11px] bg-indigo-500/5 border-b border-[var(--border-subtle)] text-[var(--text-secondary)]">
          {preview.res.meta}
        </div>
      )}
      <pre className="p-3 m-0 text-[11.5px] font-mono max-h-[220px] overflow-auto whitespace-pre-wrap break-all text-[var(--text-primary)]">
        {preview.res.content}
      </pre>
    </div>
  );
};
